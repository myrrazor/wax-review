"""Canonical approval evidence, Ed25519 checkpoints and portable wire formats."""
import codecs
import csv
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import stat
import tempfile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .client import decode_json


GENESIS = "0" * 64
DOMAIN = b"wax-review/receipts/v1\0"
SIGNED_FIELDS = (
    "run_id", "agent_id", "tool_command", "diff_sha256", "approver_identity",
    "channel", "decision", "decided_at_utc", "prev_receipt_sha256",
)
SIGNATURE = "chain_signature_ed25519"
FIELDS = (*SIGNED_FIELDS, "receipt_sha256", SIGNATURE)


class ReceiptError(Exception):
    """The evidence or the workspace's trusted signing material is invalid."""


def load_key(database, *, create=False):
    """Only the initial migration, under the SQLite writer lock, may create a key."""
    path = database.with_name(database.name + ".receipt-key")
    flags = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if create:
        try:
            fd = os.open(path, flags | os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600)
        except FileExistsError:
            pass  # A migration interrupted before COMMIT can reuse its key.
        else:
            with os.fdopen(fd, "wb") as f:
                f.write(Ed25519PrivateKey.generate().private_bytes_raw())
                f.flush()
                os.fsync(f.fileno())
    try:
        with os.fdopen(os.open(path, flags | os.O_RDONLY), "rb") as f:
            info = os.fstat(f.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or (hasattr(os, "getuid") and
                        (info.st_uid != os.getuid() or info.st_mode & 0o077))):
                raise ReceiptError("The receipt signing key must be an owner-only regular file.")
            return Ed25519PrivateKey.from_private_bytes(f.read(33))
    except (OSError, ValueError):
        raise ReceiptError("Missing or invalid receipt signing key. Restore the workspace key.") from None


def public_key(text):
    return Ed25519PublicKey.from_public_bytes(_hex(text.strip(), 32))


def _hex(value, size):
    if not isinstance(value, str) or len(value) != size * 2 or not re.fullmatch("[a-f0-9]+", value):
        raise ReceiptError("Invalid receipt digest, key or signature encoding.")
    return bytes.fromhex(value)


def check_signature(key, head, signature):
    try:
        key.verify(_hex(signature, 64), DOMAIN + _hex(head, 32))
    except InvalidSignature:
        raise ReceiptError("Invalid chain signature. Check the trusted public key and export.") from None


def digest(row):
    data = {k: row[k] for k in SIGNED_FIELDS}
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build(request, channel, previous):
    row = {
        "run_id": request["id"],
        "agent_id": request["agent_id"],
        "tool_command": request["tool_command"] or request["title"],
        "diff_sha256": hashlib.sha256(request["detail"].encode("utf-8")).hexdigest(),
        "approver_identity": request["reviewer_id"],
        "channel": channel,
        "decision": request["status"],
        "decided_at_utc": datetime.fromtimestamp(
            request["decided_at"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prev_receipt_sha256": previous,
    }
    row["receipt_sha256"] = digest(row)
    return row


def verify(rows, key, expected_head=None):
    previous = GENESIS
    seen = set()
    signature = ""
    for number, row in enumerate(rows, 1):
        if (not isinstance(row, dict) or set(row) != set(FIELDS)
                or not all(isinstance(v, str) for v in row.values())):
            raise ReceiptError(f"Invalid fields in receipt {number}.")
        if (signature or row["run_id"] in seen or row["prev_receipt_sha256"] != previous
                or row["receipt_sha256"] != digest(row)):
            raise ReceiptError(f"Broken chain at receipt {number}.")
        seen.add(row["run_id"])
        previous = row["receipt_sha256"]
        signature = row[SIGNATURE]
    if not seen or not signature:
        raise ReceiptError("Missing signed chain head. The export is empty or incomplete.")
    check_signature(key, previous, signature)
    if expected_head is not None and previous != expected_head:
        raise ReceiptError("The signed head does not match the expected checkpoint.")
    return len(seen), previous


def _csv_command(value):
    # Only tool_command is free text. Make spreadsheet formula escaping reversible.
    if value.startswith(("'", "\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@contextmanager
def snapshot(store, fmt, *, admin_id=None):
    # Finish validation and release the SQLite snapshot before sending any bytes
    # to a slow client. Large histories spill to a private temporary file.
    with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as spool:
        # Python 3.10's binary spool lacks the IOBase methods TextIOWrapper needs.
        store.export_receipts(codecs.getwriter("utf-8")(spool), fmt, admin_id=admin_id)
        size = spool.tell()
        spool.seek(0)
        yield spool, size


def write(rows, stream, fmt):
    if fmt == "csv":
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "tool_command": _csv_command(row["tool_command"])})
    else:
        stream.write("[")
        separator = ""
        for row in rows:
            stream.write(separator + json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            separator = ",\n"
        stream.write("]\n")


def read(stream, fmt):
    if fmt == "json":
        rows = decode_json(stream.read())
        if not isinstance(rows, list):
            raise ReceiptError("Expected a JSON array of receipts.")
        yield from rows
    else:
        reader = csv.reader(stream, strict=True)
        if next(reader, []) != list(FIELDS):
            raise ReceiptError("Invalid CSV receipt header.")
        for values in reader:
            if len(values) != len(FIELDS):
                raise ReceiptError("Invalid CSV receipt row.")
            row = dict(zip(FIELDS, values))
            encoded = row["tool_command"]
            command = encoded.removeprefix("'")
            if _csv_command(command) != encoded:
                raise ReceiptError("Invalid CSV command encoding.")
            row["tool_command"] = command
            yield row
