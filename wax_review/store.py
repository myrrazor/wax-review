"""Single-workgroup storage. Every mutation checks authority inside its transaction."""

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time


class Conflict(ValueError):
    """Another decision, cancellation or expiration already ended the request."""


class DuplicateRequest(Exception):
    """A logical submission already reserved this key for this agent."""

    def __init__(self, request_id):
        super().__init__("The idempotency key was already used")
        self.request_id = request_id


_SCHEMA = """
CREATE TABLE IF NOT EXISTS identities (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'agent', 'reviewer')),
    digest BLOB UNIQUE,
    revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS routes (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,
    url TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES identities(id),
    kind TEXT NOT NULL CHECK(kind IN ('approval', 'question')),
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    status TEXT NOT NULL,
    answer TEXT NOT NULL DEFAULT '',
    reviewer_id TEXT REFERENCES identities(id),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    decided_at INTEGER
);
CREATE INDEX IF NOT EXISTS requests_agent_status ON requests(agent_id, status);
CREATE INDEX IF NOT EXISTS requests_status_expiry ON requests(status, expires_at);
CREATE TABLE IF NOT EXISTS submission_keys (
    agent_id TEXT NOT NULL REFERENCES identities(id),
    digest BLOB NOT NULL,
    request_id TEXT NOT NULL UNIQUE REFERENCES requests(id),
    PRIMARY KEY (agent_id, digest)
);
CREATE TABLE IF NOT EXISTS deliveries (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES requests(id),
    route_id TEXT REFERENCES routes(id) ON DELETE SET NULL,
    route_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS deliveries_request ON deliveries(request_id);
CREATE INDEX IF NOT EXISTS deliveries_due ON deliveries(status, available_at);
CREATE TRIGGER IF NOT EXISTS finish_pending_deliveries
AFTER UPDATE OF status ON requests
WHEN OLD.status = 'pending' AND NEW.status <> 'pending'
BEGIN
    UPDATE deliveries SET status = 'cancelled'
        WHERE request_id = NEW.id AND status = 'pending';
END;
"""

_SUMMARY_FIELDS = """r.id, r.agent_id, agent.name AS agent_name, r.kind, r.title,
       r.status, r.reviewer_id, reviewer.name AS reviewer_name,
       r.created_at, r.expires_at, r.decided_at"""
_REQUEST_JOINS = """
FROM requests r
JOIN identities agent ON agent.id = r.agent_id
LEFT JOIN identities reviewer ON reviewer.id = r.reviewer_id
"""


def _id():
    return secrets.token_hex(16)


def _text(value, field, limit, allow_empty=False):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{field} must be text of at most {limit} characters")
    if not allow_empty and not value.strip():
        raise ValueError(f"{field} is required")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{field} contains invalid Unicode") from None
    if "\x00" in value:
        raise ValueError(f"{field} cannot contain a null byte")
    return value


def _require(db, identity, role):
    if not db.execute(
        "SELECT 1 FROM identities WHERE id = ? AND role = ? AND revoked = 0",
        (identity, role),
    ).fetchone():
        raise PermissionError(f"An active {role} credential is required")


def _expire(db, now):
    db.execute(
        """UPDATE requests SET status = 'expired', decided_at = expires_at
           WHERE status = 'pending' AND expires_at <= ?""",
        (now,),
    )


def _request(db, request_id):
    row = db.execute(
        "SELECT r.detail, r.answer, " + _SUMMARY_FIELDS + _REQUEST_JOINS + " WHERE r.id = ?",
        (request_id,),
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["deliveries"] = [dict(delivery) for delivery in db.execute(
        "SELECT route_name, status FROM deliveries WHERE request_id = ? ORDER BY rowid",
        (request_id,),
    )]
    return result


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.path, flags, 0o600)
        try:
            metadata = os.fstat(fd)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                raise ValueError("Use a private regular file for the database")
            if hasattr(os, "getuid") and metadata.st_uid != os.getuid():
                raise PermissionError("The database must belong to the server account")
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        with self._transaction() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _transaction(self, *, write=True):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _credential(self, role, name):
        if role not in ("admin", "agent", "reviewer"):
            raise ValueError("Unknown credential role")
        name = _text(name, "name", 80).strip()
        raw = "rr_" + secrets.token_urlsafe(32)
        digest = hashlib.sha256(raw.encode()).digest()
        return name, raw, digest

    def issue(self, role, name, *, admin_id=None):
        name, raw, digest = self._credential(role, name)
        with self._transaction() as db:
            if admin_id is not None:
                _require(db, admin_id, "admin")
            db.execute(
                "INSERT INTO identities(id, name, role, digest) VALUES (?, ?, ?, ?)",
                (_id(), name, role, digest),
            )
        return raw

    def rotate_admin_key(self, name):
        """Issue one administrator key and retire every previous administrator digest."""
        name, raw, digest = self._credential("admin", name)
        with self._transaction() as db:
            new_id = _id()
            db.execute(
                "INSERT INTO identities(id, name, role, digest) VALUES (?, ?, ?, ?)",
                (new_id, name, "admin", digest),
            )
            # The new key is already active, so retiring the others cannot leave zero.
            db.execute(
                """UPDATE identities SET revoked = 1, digest = NULL
                   WHERE role = 'admin' AND revoked = 0 AND id != ?""",
                (new_id,),
            )
        return raw

    def authenticate(self, raw):
        if not isinstance(raw, str) or len(raw) != 46 or not raw.startswith("rr_"):
            return None
        digest = hashlib.sha256(raw.encode()).digest()
        with self._transaction(write=False) as db:
            row = db.execute(
                "SELECT id, role, name FROM identities WHERE digest = ? AND revoked = 0",
                (digest,),
            ).fetchone()
            return dict(row) if row else None

    def active_identity(self, identity_id):
        with self._transaction(write=False) as db:
            row = db.execute(
                "SELECT id, role, name FROM identities WHERE id = ? AND revoked = 0",
                (identity_id,),
            ).fetchone()
            return dict(row) if row else None

    def identities(self):
        with self._transaction(write=False) as db:
            return [dict(row) for row in db.execute(
                "SELECT id, name, role FROM identities WHERE revoked = 0 ORDER BY rowid"
            )]

    def revoke(self, id, *, admin_id=None):
        with self._transaction() as db:
            if admin_id is not None:
                _require(db, admin_id, "admin")
            row = db.execute(
                "SELECT role FROM identities WHERE id = ? AND revoked = 0",
                (id,),
            ).fetchone()
            if row is None:
                raise KeyError("Unknown credential")
            if row["role"] == "admin":
                active = db.execute(
                    "SELECT COUNT(*) FROM identities WHERE role = 'admin' AND revoked = 0"
                ).fetchone()[0]
                if active <= 1:
                    raise ValueError("At least one active administrator must remain.")
            if admin_id is not None and admin_id == id:
                raise ValueError("Use another administrator key to revoke this one.")
            changed = db.execute(
                "UPDATE identities SET revoked = 1, digest = NULL WHERE id = ? AND revoked = 0",
                (id,),
            )
            if not changed.rowcount:
                raise KeyError("Unknown credential")
            now = int(time.time())
            _expire(db, now)
            db.execute(
                """UPDATE requests SET status = 'cancelled', decided_at = ?
                   WHERE agent_id = ? AND status = 'pending'""",
                (now, id),
            )

    def add_route(self, name, provider, url, *, admin_id=None):
        name = _text(name, "name", 80).strip()
        provider = _text(provider, "provider", 32)
        url = _text(url, "url", 8192)
        id = _id()
        with self._transaction() as db:
            if admin_id is not None:
                _require(db, admin_id, "admin")
            if db.execute("SELECT COUNT(*) FROM routes").fetchone()[0] >= 32:
                raise ValueError("The workspace already has 32 destinations")
            db.execute(
                "INSERT INTO routes(id, name, provider, url) VALUES (?, ?, ?, ?)",
                (id, name, provider, url),
            )
        return id

    def routes(self):
        with self._transaction(write=False) as db:
            return [dict(row, enabled=True) for row in db.execute(
                "SELECT id, name, provider FROM routes ORDER BY rowid"
            )]

    def remove_route(self, id, *, admin_id=None):
        with self._transaction() as db:
            if admin_id is not None:
                _require(db, admin_id, "admin")
            db.execute(
                """UPDATE deliveries SET status = 'cancelled'
                   WHERE route_id = ? AND status IN ('pending', 'sending')""",
                (id,),
            )
            if not db.execute("DELETE FROM routes WHERE id = ?", (id,)).rowcount:
                raise KeyError("Unknown route")

    def create(self, agent_id, kind, title, detail, ttl, *, idempotency_key=None):
        digest = None
        if idempotency_key is not None:
            if (not isinstance(idempotency_key, str)
                    or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", idempotency_key)):
                raise ValueError("Invalid Idempotency-Key")
            digest = hashlib.sha256(idempotency_key.encode("ascii")).digest()

        with self._transaction() as db:
            _require(db, agent_id, "agent")
            if digest is not None:
                previous = db.execute(
                    "SELECT request_id FROM submission_keys WHERE agent_id = ? AND digest = ?",
                    (agent_id, digest),
                ).fetchone()
                if previous:
                    raise DuplicateRequest(previous["request_id"])
            if kind not in ("approval", "question"):
                raise ValueError("kind must be approval or question")
            title = _text(title, "title", 180)
            detail = _text(detail, "detail", 12000, allow_empty=True)
            if type(ttl) is not int or not 10 <= ttl <= 3600:
                raise ValueError("ttl must be an integer between 10 and 3600 seconds")
            id = _id()
            now = int(time.time())
            _expire(db, now)
            pending = db.execute(
                "SELECT COUNT(*) FROM requests WHERE agent_id = ? AND status = 'pending'",
                (agent_id,),
            ).fetchone()[0]
            if pending >= 100:
                raise ValueError("This agent already has 100 pending requests")
            db.execute(
                """INSERT INTO requests(id, agent_id, kind, title, detail, status, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)""",
                (id, agent_id, kind, title, detail, now, now + ttl),
            )
            if digest is not None:
                db.execute(
                    "INSERT INTO submission_keys(agent_id, digest, request_id) VALUES (?, ?, ?)",
                    (agent_id, digest, id),
                )
            # Snapshot current routes. Later additions cannot learn about old requests.
            db.execute(
                """INSERT INTO deliveries(id, request_id, route_id, route_name)
                   SELECT lower(hex(randomblob(16))), ?, id, name FROM routes""",
                (id,),
            )
            return _request(db, id)

    def get(self, id):
        with self._transaction() as db:
            _expire(db, int(time.time()))
            return _request(db, id)

    def inbox(self):
        with self._transaction() as db:
            _expire(db, int(time.time()))
            records = [dict(row, deliveries=[]) for row in db.execute(
                "SELECT " + _SUMMARY_FIELDS + _REQUEST_JOINS +
                " ORDER BY (r.status = 'pending') DESC, r.created_at DESC, r.rowid DESC LIMIT 100"
            )]
            if records:
                by_id = {record["id"]: record for record in records}
                marks = ",".join("?" for _ in by_id)
                for delivery in db.execute(
                    "SELECT request_id, route_name, status FROM deliveries "
                    f"WHERE request_id IN ({marks}) ORDER BY rowid", tuple(by_id),
                ):
                    record = by_id[delivery["request_id"]]
                    record["deliveries"].append({
                        "route_name": delivery["route_name"], "status": delivery["status"],
                    })
            return records

    @contextmanager
    def _pending(self, id, actor, role):
        # Sample the deadline after acquiring the writer lock. A waiter can
        # cross its deadline while another reviewer holds that lock.
        with self._transaction() as db:
            _require(db, actor, role)
            now = int(time.time())
            row = db.execute(
                "SELECT kind, agent_id, status, expires_at FROM requests WHERE id = ?",
                (id,),
            ).fetchone()
            if not row or (role == "agent" and actor != row["agent_id"]):
                raise KeyError("Unknown request")
            if row["status"] == "pending":
                if now < row["expires_at"]:
                    yield db, row, now
                    return
                db.execute(
                    "UPDATE requests SET status = 'expired', decided_at = expires_at WHERE id = ?",
                    (id,),
                )
        # Commit observed expiry before reporting the conflict. Otherwise a
        # restart and backwards clock adjustment could reopen the request.
        raise Conflict("This request is no longer pending")

    def decide(self, id, reviewer_id, decision, answer=""):
        answer = _text(answer, "answer", 8192, allow_empty=True)
        with self._pending(id, reviewer_id, "reviewer") as (db, row, now):
            allowed = ("approved", "denied") if row["kind"] == "approval" else ("answered", "denied")
            if decision not in allowed:
                raise ValueError("Invalid decision for this kind of request")
            if decision == "answered" and not answer.strip():
                raise ValueError("An answer is required")
            db.execute(
                """UPDATE requests SET status = ?, answer = ?, reviewer_id = ?, decided_at = ?
                   WHERE id = ?""",
                (decision, answer, reviewer_id, now, id),
            )
            return _request(db, id)

    def cancel(self, id, agent_id):
        with self._pending(id, agent_id, "agent") as (db, _, now):
            db.execute("UPDATE requests SET status = 'cancelled', decided_at = ? WHERE id = ?", (now, id))
            return _request(db, id)

    def claim_delivery(self):
        with self._transaction() as db:
            now = int(time.time())
            _expire(db, now)
            # A crashed worker may have sent the notice. Retry the same review link.
            # The time-limited lease is longer than a normal provider send timeout.
            db.execute(
                """UPDATE deliveries SET status = 'cancelled'
                   WHERE status = 'sending' AND available_at <= ? AND EXISTS (
                       SELECT 1 FROM requests r
                       WHERE r.id = deliveries.request_id AND r.status <> 'pending'
                   )""",
                (now,),
            )
            db.execute(
                """UPDATE deliveries SET status = 'failed'
                   WHERE status = 'sending' AND available_at <= ? AND attempts >= 4""",
                (now,),
            )
            row = db.execute(
                """SELECT d.id, d.attempts + 1 AS attempt, routes.provider, routes.url, r.id AS request_id, r.kind
                   FROM deliveries d
                   JOIN routes ON routes.id = d.route_id
                   JOIN requests r ON r.id = d.request_id
                   WHERE r.status = 'pending' AND d.status IN ('pending', 'sending')
                       AND d.available_at <= ? AND d.attempts < 4
                   ORDER BY d.available_at, d.rowid LIMIT 1""",
                (now,),
            ).fetchone()
            if not row:
                return None
            db.execute(
                """UPDATE deliveries SET status = 'sending', attempts = attempts + 1,
                   available_at = ? WHERE id = ?""",
                (now + 60, row["id"]),
            )
            return dict(row)

    def finish_delivery(self, id, attempt, ok, retry_after=None):
        with self._transaction() as db:
            row = db.execute(
                """SELECT d.attempts, r.status AS request_status
                   FROM deliveries d JOIN requests r ON r.id = d.request_id
                   WHERE d.id = ? AND d.attempts = ? AND d.status = 'sending'""",
                (id, attempt),
            ).fetchone()
            if not row:
                return
            attempts = row["attempts"]
            if ok:
                status = "delivered"
            elif row["request_status"] != "pending":
                status = "cancelled"
            else:
                status = "failed" if attempts >= 4 else "pending"
            delay = 2 ** attempts
            if status == "pending" and type(retry_after) is int and retry_after > 0:
                delay = max(delay, min(retry_after, 3600))
            db.execute(
                "UPDATE deliveries SET status = ?, available_at = ? WHERE id = ?",
                (status, int(time.time()) + delay, id),
            )
