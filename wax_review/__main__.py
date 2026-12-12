"""Console entry point."""
import argparse
from contextlib import nullcontext
import csv
import os
import shutil
import sqlite3
import sys
from pathlib import Path


def _verify(opts, key):
    from . import receipts
    if opts.file == "-":
        stream = nullcontext(sys.stdin)
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", newline="")
    else:
        stream = open(opts.file, encoding="utf-8", newline="")
    fmt = opts.format or ("csv" if opts.file.lower().endswith(".csv") else "json")
    with stream as source:
        count, head = receipts.verify(receipts.read(source, fmt), key, opts.expected_head)
    noun = "receipt" if count == 1 else "receipts"
    print(f"Verified {count} {noun}. Signed head {head}")
    return 0


def _export(opts, store):
    from . import receipts
    with receipts.snapshot(store, opts.format) as (stream, _):
        if opts.output:
            with opts.output.open("xb") as target:
                shutil.copyfileobj(stream, target)
        elif hasattr(sys.stdout, "buffer"):
            shutil.copyfileobj(stream, sys.stdout.buffer)
        else:
            sys.stdout.write(stream.read().decode("utf-8"))
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("ask", "approve"):
        from .client import main as request
        return request(args)
    if args and args[0] in ("hook", "install", "uninstall"):
        from .hooks import main as hook
        return hook(args)

    parser = argparse.ArgumentParser(prog="wax-review", description="Route approval requests to your team's chats.",
        epilog="Agent commands: ask, approve, install, uninstall, hook. Use COMMAND --help for details.")
    parser.add_argument("--data", type=Path, default=Path(os.environ.get("WAX_REVIEW_DATA", "~/.wax-review/server")).expanduser(),
                        help="server data directory (default: ~/.wax-review/server)")
    cmds = parser.add_subparsers(dest="command", required=True)
    cmds.add_parser("init", help="create a workspace and print its initial administrator key")
    cmds.add_parser("admin-key", help="retire previous administrator keys and print a new one")
    cmds.add_parser("receipt-public-key", help="print the workspace's Ed25519 verification key")
    export = cmds.add_parser("export-receipts", help="export signed approval decisions in commit order")
    export.add_argument("--format", choices=("json", "csv"), default="json")
    export.add_argument("-o", "--output", type=Path, help="create a new file (default stdout)")
    verify = cmds.add_parser("verify-receipts", help="check the chain and signature of an export")
    verify.add_argument("file", nargs="?", default="-", help="export file or - for stdin")
    verify.add_argument("--format", choices=("json", "csv"), help="defaults to JSON unless the file ends in .csv")
    verify.add_argument("--public-key", type=Path, help="trusted receipt-public-key file for offline verification")
    verify.add_argument("--expected-head", help="reject older snapshots by requiring this exact receipt SHA-256")
    server = cmds.add_parser("serve", help="start the broker and web inbox")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=3000)
    server.add_argument("--public-url", default=os.environ.get("WAX_REVIEW_PUBLIC_URL"), help="canonical HTTPS origin behind the reverse proxy")
    opts = parser.parse_args(args)
    from . import receipts
    os.umask(0o077)
    try:
        if opts.command == "verify-receipts" and opts.public_key:
            return _verify(opts, receipts.public_key(opts.public_key.read_text(encoding="ascii")))
        return _workspace(opts, parser)
    except (receipts.ReceiptError, OSError, ValueError, csv.Error, RecursionError, sqlite3.Error) as exc:
        print(f"wax-review: {exc}", file=sys.stderr)
        return 1


def _workspace(opts, parser):
    from .store import Store
    opts.data.mkdir(mode=0o700, parents=True, exist_ok=True)
    if opts.data.stat().st_mode & 0o077:
        parser.error("Choose a private data directory or limit its permissions to 0700.")
    path = opts.data / "relay.sqlite3"
    if opts.command != "init" and not path.is_file():
        parser.error("Run init to create this workspace.")
    if opts.command == "init":
        try:
            path.touch(exist_ok=False, mode=0o600)
        except FileExistsError:
            parser.error("Workspace already exists. Use admin-key for recovery.")
    store = Store(str(path))
    if opts.command == "receipt-public-key":
        print(store.public_key.public_bytes_raw().hex())
        return 0
    if opts.command == "export-receipts":
        return _export(opts, store)
    if opts.command == "verify-receipts":
        return _verify(opts, store.public_key)
    if opts.command in ("init", "admin-key"):
        if opts.command == "admin-key":
            key = store.rotate_admin_key("Workspace administrator")
        else:
            key = store.issue("admin", "Workspace administrator")
        print("Administrator access key (store privately):")
        print(key)
        return 0
    from .server import serve
    try:
        serve(store, opts.host, opts.port, opts.public_url)
    except (ValueError, OSError) as e:
        parser.error(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
