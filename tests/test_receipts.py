"""Approval evidence across the HTTP boundary, restarts and offline CLI."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import copy
import csv
import hashlib
import http.client
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from wax_review import receipts
from wax_review.server import make_server
from wax_review.store import Conflict, Store, _SCHEMA


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "relay.sqlite3"
        self.store = Store(self.path)
        self.keys = {role: self.store.issue(role, role) for role in ("agent", "reviewer", "admin")}
        self.agent = self.store.authenticate(self.keys["agent"])["id"]
        self.reviewer = self.store.authenticate(self.keys["reviewer"])["id"]

    def create(self, command="terraform destroy", detail="private diff"):
        return self.store.create(self.agent, "approval", "Review action", detail, 300,
                                 tool_command=command)["id"]

    def export(self, fmt="json"):
        with receipts.snapshot(self.store, fmt) as (source, size):
            data = source.read()
        self.assertEqual(len(data), size)
        return data

    def cli(self, *args, data=None, ok=True, offline=False):
        directory = self.root / "absent" if offline else self.root
        p = subprocess.run([sys.executable, "-m", "wax_review", "--data", directory, *args],
                           input=data, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0 if ok else 1, p.stderr)
        self.assertNotIn(b"Traceback", p.stderr)
        if offline:
            self.assertFalse(directory.exists())
        return p.stdout

    def start(self):
        self.server = make_server("127.0.0.1", 0, self.store)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01})
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, actor, path, status, body=None, **headers):
        with closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=4)) as conn:
            if actor:
                headers["Authorization"] = "Bearer " + self.keys[actor]
            headers["Content-Type"] = "application/json"
            conn.request("GET" if body is None else "POST", "/api/" + path,
                         None if body is None else json.dumps(body), headers)
            res = conn.getresponse()
            raw = res.read()
            self.assertEqual(res.status, status, raw)
            self.assertEqual(res.getheader("Cache-Control"), "no-store")
            return raw, res.headers

    def test_authenticated_decision_channel_and_download(self):
        self.start()
        for role, code in ((None, 401), ("agent", 403), ("reviewer", 403)):
            self.call(role, "receipts", code)
        for query in ("format=xml", "format=json&format=csv", "format=", "agent=all"):
            self.call("admin", "receipts?" + query, 400)
        body = {"kind": "approval", "title": "Review", "tool_command": "tool --dry-run",
                "detail": "秘密\r\n", "client_nonce": "ab" * 16}
        for key in ("agent_id", "approver_identity", "diff_sha256", "channel", "run_id"):
            self.call("agent", "requests", 400, {**body, key: "forged"})
        for invalid in (None, " ", 3, "x" * 12001):
            self.call("agent", "requests", 400, {**body, "tool_command": invalid})
        req = json.loads(self.call("agent", "requests", 201, body)[0])
        self.assertEqual(req["client_nonce"], body["client_nonce"])
        self.call("agent", "requests", 409, body)
        action = "requests/" + req["id"] + "/decision"
        self.call("reviewer", action, 400, {"decision": "approved", "channel": "slack"})
        self.call("reviewer", action, 401, {"decision": "approved"}, **{"X-Wax-Identity": self.agent})
        _, headers = self.call("reviewer", "session", 200, {})
        self.call(None, action, 200, {"decision": "denied"}, Cookie=headers["Set-Cookie"].split(";")[0],
                  Origin=self.server.origin)
        self.call("reviewer", action, 409, {"decision": "approved"})
        self.call("reviewer", "requests/" + self.create() + "/decision", 200, {"decision": "approved"})
        raw, headers = self.call("admin", "receipts?format=json", 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertEqual(raw, self.export())
        first, second = json.loads(raw)
        self.assertEqual(set(first), set(receipts.FIELDS))
        self.assertEqual(first["agent_id"], self.agent)
        self.assertEqual(first["approver_identity"], self.reviewer)
        self.assertEqual(first["run_id"], req["id"])
        self.assertEqual(first["tool_command"], body["tool_command"])
        self.assertEqual(first["diff_sha256"], hashlib.sha256(body["detail"].encode()).hexdigest())
        self.assertEqual(first["decision"], "denied")
        self.assertEqual((first["channel"], second["channel"]), ("browser", "api"))
        self.assertEqual(first["prev_receipt_sha256"], "0" * 64)
        self.assertEqual(second["prev_receipt_sha256"], first["receipt_sha256"])
        data, headers = self.call("admin", "receipts/export?format=csv", 200)
        self.assertEqual(headers.get_content_type(), "text/csv")
        self.assertEqual(data, self.export("csv"))
        for value in [*self.keys.values(), body["detail"], "private diff", body["client_nonce"]]:
            self.assertNotIn(value.encode(), data + raw)

    def test_only_human_approval_decisions_are_evidence(self):
        self.create()
        self.store.cancel(self.create(), self.agent)
        question = self.store.create(self.agent, "question", "Where?", "", 60)
        self.store.decide(question["id"], self.reviewer, "answered", "secret answer")
        with patch("wax_review.store.time.time", return_value=1000):
            expired = self.create()
        self.assertEqual(self.store.get(expired)["status"], "expired")
        self.assertEqual(json.loads(self.export()), [])
        self.cli("verify-receipts", data=self.export(), ok=False)
        with patch("wax_review.store.time.time", return_value=1000):
            run = self.create(command=None)
            self.store.decide(run, self.reviewer, "denied", "secret reason")
        self.store.revoke(self.reviewer)
        data = self.export()
        row, = json.loads(data)
        self.assertEqual(row["decided_at_utc"], "1970-01-01T00:16:40Z")
        self.assertEqual(row["tool_command"], "Review action")
        self.assertEqual(row["approver_identity"], self.reviewer)
        self.assertNotIn(b"secret", data)

    def test_interoperable_hash_and_signature_and_reversible_csv(self):
        commands = ['=1+1', '  +test', "'quoted", "-x", "@mail", '\tline', 'echo "Δ,😀"\r\nnext']
        for command in commands:
            self.store.decide(self.create(command), self.reviewer, "approved")
        original = json.loads(self.export())
        data = self.cli("export-receipts", "--format", "csv")
        self.assertEqual(data, self.export("csv"))
        rows = list(receipts.read(io.StringIO(data.decode(), newline=""), "csv"))
        self.assertEqual(rows, original)
        self.assertEqual([r["tool_command"] for r in rows], commands)
        self.assertTrue(next(csv.DictReader(io.StringIO(data.decode())))["tool_command"].startswith("'="))
        previous = "0" * 64
        for row in rows:
            unsigned = dict(row)
            signature = unsigned.pop("chain_signature_ed25519")
            digest = unsigned.pop("receipt_sha256")
            self.assertEqual(unsigned["prev_receipt_sha256"], previous)
            encoded = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(digest, hashlib.sha256(encoded).hexdigest())
            previous = digest
        self.store.public_key.verify(bytes.fromhex(signature), b"wax-review/receipts/v1\0" + bytes.fromhex(previous))
        public = self.root / "workspace.pub"
        public.write_bytes(self.cli("receipt-public-key"))
        for fmt in ("csv", "json"):
            path = self.root / ("evidence." + fmt)
            self.cli("export-receipts", "-o", path, "--format", fmt)
            self.assertIn(b"Verified 7", self.cli("verify-receipts", path, "--public-key", public, offline=True))
            self.assertEqual(path.read_bytes(), self.export(fmt))
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.cli("verify-receipts", "--format", "csv", data=data.replace(b"'=1+1", b"=1+1"), ok=False)
        self.cli("verify-receipts", "--format", "csv", data=data + b",extra", ok=False)
        self.cli("verify-receipts", data=self.export().replace(b'"run_id":', b'"run_id":"x","run_id":'), ok=False)

    def test_rewrite_reorder_truncation_wrong_key_and_rollback(self):
        self.store.decide(self.create(), self.reviewer, "denied")
        older = json.loads(self.export())
        self.store.decide(self.create(), self.reviewer, "approved")
        rows = json.loads(self.export())
        key = self.store.public_key
        head = rows[-1]["receipt_sha256"]
        self.assertEqual(receipts.verify(rows, key, head), (2, head))
        for bad in ([], rows[:-1], rows[1:], rows[::-1], rows + rows, [{**rows[0], "extra": "x"}, rows[1]]):
            with self.assertRaises(receipts.ReceiptError):
                receipts.verify(bad, key)
        for field in receipts.FIELDS:
            with self.subTest(field=field), self.assertRaises(receipts.ReceiptError):
                receipts.verify([rows[0], {**rows[1], field: "changed"}], key)
        forged = copy.deepcopy(rows)
        forged[0]["decision"] = "approved"
        forged[0]["receipt_sha256"] = receipts.digest(forged[0])
        forged[1]["prev_receipt_sha256"] = forged[0]["receipt_sha256"]
        forged[1]["receipt_sha256"] = receipts.digest(forged[1])
        with self.assertRaisesRegex(receipts.ReceiptError, "signature"):
            receipts.verify(forged, key)
        with self.assertRaises(receipts.ReceiptError):
            receipts.verify(older, key, expected_head=head)
        other = Store(self.root / "other.db")
        with self.assertRaises(receipts.ReceiptError):
            receipts.verify(rows, other.public_key)

    def test_signing_failure_rolls_back_and_concurrent_winners_chain_once(self):
        run = self.create()
        with patch.object(self.store, "_sign", side_effect=receipts.ReceiptError):
            with self.assertRaises(receipts.ReceiptError):
                self.store.decide(run, self.reviewer, "approved")
        self.assertEqual(self.store.get(run)["status"], "pending")
        self.assertEqual(json.loads(self.export()), [])
        runs = [run] + [self.create() for _ in range(7)]
        barrier = threading.Barrier(16, timeout=10)

        def attempt(pair):
            request, decision = pair
            barrier.wait()
            try:
                self.store.decide(request, self.reviewer, decision)
            except Conflict:
                return None
            return request, decision

        with ThreadPoolExecutor(16) as pool:
            results = list(pool.map(attempt, [(r, d) for r in runs for d in ("approved", "denied")]))
        data = self.export()
        rows = json.loads(data)
        self.assertCountEqual([(r["run_id"], r["decision"]) for r in rows], [r for r in results if r])
        self.assertEqual(receipts.verify(rows, self.store.public_key)[0], len(runs))
        self.store = Store(self.path)
        self.assertEqual(self.export(), data)

    def test_database_edits_block_export_and_head_deletion_blocks_decisions(self):
        run = self.create()
        self.store.decide(run, self.reviewer, "approved")
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute("UPDATE requests SET detail = 'changed'")
            with self.assertRaises(receipts.ReceiptError):
                self.export()
            self.assertEqual(self.cli("export-receipts", ok=False), b"")
            db.execute("DELETE FROM receipts")
        other = self.create()
        with self.assertRaises(receipts.ReceiptError):
            self.store.decide(other, self.reviewer, "approved")
        self.assertEqual(self.store.get(other)["status"], "pending")

    def test_export_exceeds_inbox_and_memory_spool_limits(self):
        for _ in range(101):
            self.store.decide(self.create("Δ" * 6000), self.reviewer, "approved")
        self.assertEqual(len(self.store.inbox()), 100)
        self.start()
        data, headers = self.call("admin", "receipts", 200)
        self.assertGreater(len(data), 1024 * 1024)
        self.assertEqual(len(data), int(headers["Content-Length"]))
        self.assertEqual(receipts.verify(json.loads(data), self.store.public_key)[0], 101)

    def test_private_key_is_never_regenerated_on_reopen(self):
        key = self.root / "relay.sqlite3.receipt-key"
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        key.chmod(0o644)
        with self.assertRaises(receipts.ReceiptError):
            Store(self.path)
        key.unlink()
        with self.assertRaises(receipts.ReceiptError):
            Store(self.path)
        self.assertFalse(key.exists())

    def test_parallel_legacy_upgrade_signs_history_once(self):
        legacy = self.root / "legacy.db"
        with closing(sqlite3.connect(legacy, isolation_level=None)) as db:
            db.executescript(_SCHEMA)
            db.execute("INSERT INTO identities(id,name,role) VALUES ('a','A','agent'),('r','R','reviewer')")
            db.execute("""INSERT INTO requests(id,agent_id,kind,title,detail,status,reviewer_id,
                        created_at,expires_at,decided_at) VALUES
                        ('1','a','approval','first','x','approved','r',1,100,20),
                        ('2','a','approval','second','y','denied','r',1,100,10)""")
        with ThreadPoolExecutor(4) as pool:
            stores = list(pool.map(Store, [legacy] * 4))
        self.store = stores[0]
        rows = json.loads(self.export())
        self.assertEqual([(r["run_id"], r["channel"]) for r in rows], [("2","legacy"), ("1","legacy")])
        for store in stores:
            self.assertEqual(receipts.verify(rows, store.public_key)[0], 2)
