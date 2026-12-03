"""Console entry point."""
import argparse
import os
import sys
from pathlib import Path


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
    server = cmds.add_parser("serve", help="start the broker and web inbox")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=3000)
    server.add_argument("--public-url", default=os.environ.get("WAX_REVIEW_PUBLIC_URL"), help="canonical HTTPS origin behind the reverse proxy")
    opts = parser.parse_args(args)
    from .store import Store
    os.umask(0o077)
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
