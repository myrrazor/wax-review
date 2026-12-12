"""Reversible, user-scope native permission hooks for Claude Code and Codex."""
import argparse
import getpass
import json
import os
from pathlib import Path
import shlex
import stat
import sys
import tempfile

if __package__:
    from . import client
else:
    # Installed with -I -S. Load only the copy next to this absolute hook path.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import client


def _private_file(path):
    mode = path.lstat()
    if (not stat.S_ISREG(mode.st_mode) or mode.st_uid != os.getuid()
            or mode.st_mode & 0o077):
        raise ValueError("Agent profile must be an owner-only regular file (0600).")
    return client.decode_json(path.read_bytes())


def _process(harness, event, relay):
    if (not isinstance(event, dict) or event.get("hook_event_name") != "PermissionRequest"
            or not isinstance(event.get("cwd"), str) or not event["cwd"].strip()
            or not isinstance(event.get("tool_name"), str) or not event["tool_name"].strip()
            or "tool_input" not in event or not isinstance(event["tool_input"], dict)):
        raise ValueError("Incomplete permission event.")
    tool = event["tool_name"]
    command_tool = tool in ("Bash", "PowerShell") or (harness == "codex" and tool == "apply_patch")
    command = event["tool_input"].get("command") if command_tool else tool
    if not isinstance(command, str) or not command.strip() or "\x00" in command:
        raise ValueError("The host did not supply the command being approved.")
    # Escaping control and bidi characters makes potentially misleading command text visible.
    detail = json.dumps(event, indent=2, ensure_ascii=True, allow_nan=False)
    label = "Claude Code" if harness == "claude" else "Codex"
    decision = {"behavior": "allow"}
    if harness == "claude" and tool == "AskUserQuestion":
        questions = event["tool_input"].get("questions")
        if not isinstance(questions, list) or not 1 <= len(questions) <= 4:
            raise ValueError("Malformed question list.")
        texts = [q["question"] for q in questions]
        if (not all(isinstance(q, str) and q.strip() for q in texts) or len(set(texts)) != len(texts)):
            raise ValueError("Ambiguous question list.")
        if len(texts) > 1:
            detail = ("Answer with a JSON array of strings, one answer per question in order.\n\n" + detail)
        answer = relay.wait("question", "Answer questions from Claude Code", detail)
        answers = [answer] if len(texts) == 1 else client.decode_json(answer)
        if (not isinstance(answers, list) or len(answers) != len(texts)
                or not all(isinstance(a, str) and a.strip() for a in answers)):
            raise ValueError("The reply did not answer every question.")
        decision["updatedInput"] = {**event["tool_input"], "answers": dict(zip(texts, answers))}
    else:
        if relay.wait("approval", f"{label} requests permission for {tool}", detail,
                      tool_command=command) != "approved":
            raise ValueError("No approval.")
        if harness == "claude" and tool == "ExitPlanMode":
            decision["updatedInput"] = event["tool_input"]
    return decision


def run(harness, profile=None):
    try:
        if profile is None:
            relay = client.Relay.from_env()
        else:
            settings = _private_file(profile)
            relay = client.Relay(settings["url"], settings["token"])
        raw = sys.stdin.buffer.read(128 * 1024 + 1)
        if len(raw) > 128 * 1024:
            raise ValueError("Hook input is too large.")
        decision = _process(harness, client.decode_json(raw), relay)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, KeyboardInterrupt, client.RelayError):
        decision = {"behavior": "deny", "message": "wax-review did not receive a valid approval or answer."}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}))
    return 0  # Both hosts use structured JSON on stdout for a denial.


def _write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def _encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=True) + "\n").encode()


def _config_path(harness):
    if harness == "claude":
        directory = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
        filename = "settings.json"
    else:
        directory = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
        filename = "hooks.json"
    path = Path(directory)
    if not path.is_absolute():
        raise ValueError("The agent configuration directory must be absolute.")
    return path / filename


def _agent_profile():
    url = os.environ.get("WAX_REVIEW_URL")
    token = os.environ.get("WAX_REVIEW_AGENT_TOKEN")
    if sys.stdin.isatty():
        if not url:
            url = input("Broker URL [http://127.0.0.1:3000]: ").strip() or "http://127.0.0.1:3000"
        if not token:
            token = getpass.getpass("Agent key: ")
    relay = client.Relay(url, token)
    if relay.call("GET", "/api/me").get("role") != "agent":
        raise ValueError("Use a dedicated agent key. Administrator and reviewer keys cannot be installed.")
    return {"url": url, "token": token}


def _remove_runner(entries, runner, harness):
    """A group may contain user hooks alongside ours, or have an edited matcher."""
    signature = ["-I", "-S", str(runner), "hook", harness, "--profile", str(runner.with_name("agent.json"))]
    retained = []
    for group in entries:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            retained.append(group)
            continue
        remaining = []
        for hook in group["hooks"]:
            command = hook.get("command") if isinstance(hook, dict) else None
            if isinstance(command, str):
                try:
                    args = shlex.split(command)
                except ValueError:
                    args = []
                if args[1:] == signature:
                    continue
            remaining.append(hook)
        if len(remaining) == len(group["hooks"]):
            retained.append(group)
        elif remaining:
            retained.append({**group, "hooks": remaining})
    return retained


def configure(harness, install):
    if os.name != "posix":
        raise ValueError("Automatic hook installation supports macOS and Linux.")
    import fcntl
    config = _config_path(harness)
    private = config.parent / "wax-review-hook"
    profile = private / "agent.json"
    runner = private / "hooks.py"
    credentials = _agent_profile() if install else None
    if not install and not private.exists():
        return
    config.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    parent = config.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o022:
        raise ValueError("Use a trusted, non-shared agent configuration directory.")
    private.mkdir(mode=0o700, exist_ok=True)
    info = private.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("The private hook directory must be owned by you and have mode 0700.")
    with (private / "setup.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if config.is_symlink() or (config.exists() and not config.is_file()):
            raise ValueError("Refusing to replace a non-regular agent settings file.")
        original = config.read_bytes() if config.exists() else None
        settings = {} if original is None else client.decode_json(original)
        if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
            raise ValueError("Invalid hook settings; preserved the original file.")
        existing = settings.get("hooks", {}).get("PermissionRequest", [])
        if not isinstance(existing, list):
            raise ValueError("Expected a list of PermissionRequest hooks.")
        command_args = [sys.executable, "-I", "-S", str(runner), "hook", harness, "--profile", str(profile)]
        if any(("\n" in arg or "\r" in arg or "${" in arg) for arg in command_args):
            raise ValueError("Hook installation path contains unsupported characters.")
        command_hook = {"type": "command", "command": shlex.join(command_args), "timeout": 330}
        if harness == "claude":
            command_hook["onFailure"] = "block"
        entry = {"hooks": [command_hook]}
        entries = _remove_runner(existing, runner, harness)
        if install:
            entries.append(entry)
            for name in ("client.py", "hooks.py"):
                _write(private / name, Path(__file__).with_name(name).read_bytes())
            _write(profile, _encode(credentials))
        if entries != existing:
            if entries:
                settings.setdefault("hooks", {})["PermissionRequest"] = entries
            else:
                del settings["hooks"]["PermissionRequest"]
                if not settings["hooks"]:
                    del settings["hooks"]
            if (config.read_bytes() if config.exists() else None) != original:
                raise ValueError("Settings changed during installation. Please retry.")
            _write(config, _encode(settings))
        if not install:
            for name in ("agent.json", "client.py", "hooks.py"):
                (private / name).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="wax-review")
    parser.add_argument("action", choices=["hook", "install", "uninstall"])
    parser.add_argument("harness", choices=["claude", "codex"])
    parser.add_argument("--profile", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.action == "hook":
        return run(args.harness, args.profile)
    try:
        configure(args.harness, args.action == "install")
    except (EOFError, KeyboardInterrupt):
        print("Setup cancelled.", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, client.RelayError) as exc:
        print(f"wax-review setup: {exc}", file=sys.stderr)
        return 1
    print(f"{args.harness}: wax-review hook {args.action}ed. Restart the agent.")
    if args.action == "install" and args.harness == "codex":
        print("Open /hooks in Codex and trust the wax-review PermissionRequest command.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
