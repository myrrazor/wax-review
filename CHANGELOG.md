# Changelog

All notable changes to this project are documented in this file.

The format is based on Keep a Changelog, and this project follows Semantic Versioning.

## [Unreleased]

### Added

- Security policy, contributor guide, this changelog, and a hand-run CI script (`scripts/ci.sh`).

### Changed

The product name is wax-review. The Python package is `wax_review`. The distribution and command are `wax-review`.

Existing installs need these steps, in this order. Do them before running `wax-review` for the first time. Values and files that still use the previous names are not read.

1. Migrate before running `wax-review` for the first time. If `wax-review` already ran and created an empty `~/.wax-review/server`, remove that empty directory first. Leaving it in place makes `mv` nest the data at `~/.wax-review/server/server/relay.sqlite3`.

   ```sh
   if [ -d ~/.wax-review/server ] && [ -z "$(ls -A ~/.wax-review/server)" ]; then
     rmdir ~/.wax-review/server
   fi
   ```

2. Create the new parent directory, then move the old server directory. The database file inside it is still `relay.sqlite3`.

   ```sh
   mkdir -p ~/.wax-review
   mv ~/.reviewrelay/server ~/.wax-review/server
   ```

   Docker Compose does not use this home directory. The image sets `WAX_REVIEW_DATA=/data`, and Compose still stores the workspace in the `requests` volume mounted at `/data`.

3. Leave `WAX_REVIEW_DATA` unset, or set it to `~/.wax-review/server`. Do not copy `REVIEWRELAY_DATA` into `WAX_REVIEW_DATA`. That value points at the directory you just moved.

4. Copy the values of `REVIEWRELAY_PUBLIC_URL`, `REVIEWRELAY_URL`, and `REVIEWRELAY_AGENT_TOKEN` into `WAX_REVIEW_PUBLIC_URL`, `WAX_REVIEW_URL`, and `WAX_REVIEW_AGENT_TOKEN`.

   ```sh
   export WAX_REVIEW_PUBLIC_URL="$REVIEWRELAY_PUBLIC_URL"
   export WAX_REVIEW_URL="$REVIEWRELAY_URL"
   export WAX_REVIEW_AGENT_TOKEN="$REVIEWRELAY_AGENT_TOKEN"
   ```

5. Uninstall the old distribution so the stale `reviewrelay` script is not left on `PATH`.

   ```sh
   pip uninstall -y reviewrelay
   ```

   Then run `wax-review` or `python -m wax_review`.

6. `wax-review uninstall` does not remove old `reviewrelay-hook` entries. Remove the old `reviewrelay-hook` entry from `~/.codex/hooks.json` (the `PermissionRequest` entry) and from `~/.claude/settings.json`. Delete the old `reviewrelay-hook` directories, then run the wax-review hook install again.

   ```sh
   python3 - <<'PY'
   import json
   from pathlib import Path

   for raw in ("~/.codex/hooks.json", "~/.claude/settings.json"):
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
   rm -rf ~/.codex/reviewrelay-hook ~/.claude/reviewrelay-hook
   wax-review install codex
   wax-review install claude
   ```

   From this repository, `python3 -m wax_review install codex` and `python3 -m wax_review install claude` are the same install commands. If `CODEX_HOME` or `CLAUDE_CONFIG_DIR` is set, edit the `hooks.json` or `settings.json` in that directory and delete the `reviewrelay-hook` directory beside it.

7. Sign in again in the browser. The old `reviewrelay_local` and `__Host-reviewrelay` cookies are rejected with 401.

### Fixed

- The store revocation test now closes the sqlite connection it opens directly.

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
