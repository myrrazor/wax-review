# Changelog

All notable changes to this project are documented in this file.

The format is based on Keep a Changelog, and this project follows Semantic Versioning.

## [Unreleased]

### Added

- Chat notices with a shared reference, deadline and optional agent label. Discord can mark a post closed after a decision.
- Live inbox and decision updates, mobile review controls, readable hook details and separate answer fields for Claude Code questions.
- Signed JSON and CSV exports of human approval decisions, independent Ed25519 verification, and a local [approval demo](examples/demo_lma5403.sh). Review the [upgrade instructions](docs/receipts.md#upgrade-and-recovery) before updating the broker and hooks.
- A Compose health check and a private temporary filesystem for larger downloads.
- Security policy, contributor guide, this changelog, and a hand-run CI script (`scripts/ci.sh`).

### Fixed

- Bind new agent submissions to a nonce and recheck viewer credentials inside protected reads. Reject blank command prompts and decisions that predate request creation.
- Reject malformed webhook URLs, handle DNS timeouts on Python 3.10 and honor provider throttling across a route's pending requests.

### Changed

The product name is wax-review. The Python package is `wax_review`. The distribution and command are `wax-review`.

Existing installs need these steps, in this order. Do steps 1 to 4 before running `wax-review` for the first time. Steps 5 and 6 need the server running. Values and files that still use the previous names are not read.

1. Check whether `~/.wax-review/server` already exists and contains files before moving anything. If `wax-review` has not created that directory, continue to step 2. If the directory exists and is empty, remove it with `rmdir`. If it is not empty, for example because `wax-review init` already ran, this command prints a stop message and does not exit the shell. Do not run step 2 until you have moved that directory aside. `mv` would nest the data at `~/.wax-review/server/server/relay.sqlite3`. Rename it with `mv` to a backup name that does not already exist, run this check again, and then continue with step 2.

```sh
if [ -d ~/.wax-review/server ]; then
  if [ -z "$(ls -A ~/.wax-review/server)" ]; then
    rmdir ~/.wax-review/server
  else
    printf '%s\n' "Stop. ~/.wax-review/server is not empty, so do not run the mv in step 2. It would nest the data at ~/.wax-review/server/server/relay.sqlite3." "Move that directory aside, run this check again, and then run step 2. For example: mv ~/.wax-review/server ~/.wax-review/server.backup"
  fi
fi
```

2. Create the new parent directory, then move the old default server directory. `mv` runs only when `~/.reviewrelay/server` exists as a directory and `~/.wax-review/server` does not already exist. A custom `REVIEWRELAY_DATA` path is not moved. The database file inside the moved directory is still `relay.sqlite3`.

```sh
if [ -d ~/.reviewrelay/server ]; then
  if [ -d ~/.wax-review/server ]; then
    printf '%s\n' "Stop. ~/.wax-review/server already exists, so mv was not run."
  else
    mkdir -p ~/.wax-review
    mv ~/.reviewrelay/server ~/.wax-review/server
  fi
fi
```

Docker Compose does not use this home directory. The image sets `WAX_REVIEW_DATA=/data`, and Compose still stores the workspace in the `requests` volume mounted at `/data`.

3. Set `WAX_REVIEW_DATA` only when the old data directory was a custom path.

If `REVIEWRELAY_DATA` was unset, the workspace was in the default directory that step 2 moved. Leave `WAX_REVIEW_DATA` unset.

If `REVIEWRELAY_DATA` pointed at a custom path that step 2 did not move, set `WAX_REVIEW_DATA` to that same path. If `REVIEWRELAY_DATA` was set to `~/.reviewrelay/server` or `~/.reviewrelay/server/`, the directory step 2 moved, leave `WAX_REVIEW_DATA` unset.

```sh
if [ -z "${REVIEWRELAY_DATA+x}" ] || [ "$REVIEWRELAY_DATA" = "$HOME/.reviewrelay/server" ] || [ "$REVIEWRELAY_DATA" = "$HOME/.reviewrelay/server/" ] || [ "$REVIEWRELAY_DATA" = '~/.reviewrelay/server' ] || [ "$REVIEWRELAY_DATA" = '~/.reviewrelay/server/' ]; then
  unset WAX_REVIEW_DATA
else
  export WAX_REVIEW_DATA="$REVIEWRELAY_DATA"
fi
```

4. Copy the values of `REVIEWRELAY_PUBLIC_URL`, `REVIEWRELAY_URL`, and `REVIEWRELAY_AGENT_TOKEN` into `WAX_REVIEW_PUBLIC_URL`, `WAX_REVIEW_URL`, and `WAX_REVIEW_AGENT_TOKEN`.

```sh
export WAX_REVIEW_PUBLIC_URL="$REVIEWRELAY_PUBLIC_URL"
export WAX_REVIEW_URL="$REVIEWRELAY_URL"
export WAX_REVIEW_AGENT_TOKEN="$REVIEWRELAY_AGENT_TOKEN"
```

5. Uninstall the old distribution so the stale `reviewrelay` script is not left on `PATH`. From the repository checkout, install this package so the `wax-review` command exists. `pip install wax-review` is not published. Use `pip install -e .` or `pip install .`.

```sh
pip uninstall -y reviewrelay
pip install -e .
```

In another terminal, export the `WAX_REVIEW_PUBLIC_URL`, `WAX_REVIEW_URL`, and `WAX_REVIEW_AGENT_TOKEN` values from step 4. Repeat the step 3 decision for `WAX_REVIEW_DATA` in that terminal. Start the server and leave it running. `python -m wax_review serve` is the same server command.

```sh
if [ -z "${REVIEWRELAY_DATA+x}" ] || [ "$REVIEWRELAY_DATA" = "$HOME/.reviewrelay/server" ] || [ "$REVIEWRELAY_DATA" = "$HOME/.reviewrelay/server/" ] || [ "$REVIEWRELAY_DATA" = '~/.reviewrelay/server' ] || [ "$REVIEWRELAY_DATA" = '~/.reviewrelay/server/' ]; then
  unset WAX_REVIEW_DATA
else
  export WAX_REVIEW_DATA="$REVIEWRELAY_DATA"
fi
export WAX_REVIEW_PUBLIC_URL="$REVIEWRELAY_PUBLIC_URL"
export WAX_REVIEW_URL="$REVIEWRELAY_URL"
export WAX_REVIEW_AGENT_TOKEN="$REVIEWRELAY_AGENT_TOKEN"
wax-review serve
```

6. Keep the server from step 5 running, and keep the step 4 exports in this terminal. `wax-review uninstall` does not remove old `reviewrelay-hook` entries. Install the new hooks first. Only after `wax-review install codex` and `wax-review install claude` both succeed, remove the old `reviewrelay-hook` entry from the Codex `hooks.json` `PermissionRequest` list and from the Claude `settings.json`, then delete the old `reviewrelay-hook` directories. A failed install leaves the old hooks in place.

```sh
(
set -e
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}" CLAUDE_CONFIG_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}" wax-review install codex
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}" CLAUDE_CONFIG_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}" wax-review install claude
python3 - "${CODEX_HOME:-$HOME/.codex}/hooks.json" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json" <<'PY'
import json
import sys
from pathlib import Path

for raw in sys.argv[1:]:
    path = Path(raw).expanduser()
    if not path.is_file():
        continue
    settings = json.loads(path.read_text())
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict) or not isinstance(hooks.get("PermissionRequest"), list):
        continue
    kept = []
    for group in hooks["PermissionRequest"]:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            kept.append(group)
            continue
        remaining = []
        for hook in group["hooks"]:
            command = hook.get("command") if isinstance(hook, dict) else None
            if isinstance(command, str) and "reviewrelay-hook" in command:
                continue
            remaining.append(hook)
        if remaining:
            kept.append(group if len(remaining) == len(group["hooks"]) else {**group, "hooks": remaining})
    if kept:
        hooks["PermissionRequest"] = kept
    else:
        del hooks["PermissionRequest"]
        if not hooks:
            del settings["hooks"]
    path.write_text(json.dumps(settings, indent=2) + "\n")
PY
if [ -d "${CODEX_HOME:-$HOME/.codex}/reviewrelay-hook" ]; then
  rm -r "${CODEX_HOME:-$HOME/.codex}/reviewrelay-hook"
fi
if [ -d "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/reviewrelay-hook" ]; then
  rm -r "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/reviewrelay-hook"
fi
)
```

`python3 -m wax_review install codex` and `python3 -m wax_review install claude` are the same install commands from this repository.

7. Sign in again in the browser. The old `reviewrelay_local` and `__Host-reviewrelay` cookies are rejected with 401.

### Fixed

- The store revocation test now closes the sqlite connection it opens directly.

### Security

- An administrator can revoke another administrator. Self-revocation is rejected while another administrator remains, the last active administrator cannot be revoked, and `admin-key` retires every previous administrator key immediately.

## [0.1.0] - 2026-12-03

### Added

- Single-workspace broker for agent approval and question requests, with one terminal reviewer decision, expiry, cancellation, and restart-safe history.
- Browser inbox for administrators and reviewers, including request detail and one-time decisions. Browser sessions last up to eight hours.
- Role-scoped administrator, agent, and reviewer keys. The raw key is shown once and only its SHA-256 digest is stored.
- Fail-closed Codex and Claude Code permission hooks, including replies to Claude Code questions.
- Link-only delivery to Slack, Microsoft Teams, Discord, and Google Chat. Webhook URLs are allowlisted, resolved addresses must be public, and TLS is pinned to the provider hostname.
- Idempotency keys so a retried submission keeps the original request instead of opening a second one.
- Local `init` and `serve` commands. `serve` binds to `127.0.0.1` by default.
- Container image and Compose file that publish HTTPS through a proxy, with the relay service on a read-only filesystem, without Linux capabilities, and with `no-new-privileges`.
