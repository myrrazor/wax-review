# Connect an agent

Create an **agent** key in the broker dashboard. Give each agent its own key so reviewers can identify it and the administrator can revoke it independently. Keep reviewer and administrator keys out of the agent's files and environment. ReviewRelay runs as a separate broker, so an agent should have no access to its database, webhook URLs or reviewers' credentials.

The installer asks for a broker URL and agent key. It hides the key as you enter it and verifies its role with the broker before saving anything. Use the broker's HTTPS origin, or its loopback URL for a local trial. For scripts or a shared shell session with multiple installers, set the variables once. In Bash:

```bash
export REVIEWRELAY_URL=https://relay.example.com
read -rsp 'Agent key: ' REVIEWRELAY_AGENT_TOKEN && echo
export REVIEWRELAY_AGENT_TOKEN
```

## Codex and Claude Code

From the ReviewRelay checkout or an environment with its Python package installed, run either installer, or both.

```bash
python -m reviewrelay install codex
python -m reviewrelay install claude
unset REVIEWRELAY_AGENT_TOKEN
```

Restart the agent. In Codex, open **/hooks**, review the command under **PermissionRequest**, and trust it. In Claude Code, inspect **/hooks** to confirm the command is loaded. Try a harmless action for which your current agent policy already requires a prompt. The reviewer opens a link in chat, signs in with their reviewer key and approves or denies. The hook returns the decision to the waiting process. ReviewRelay does not execute the command or change the agent's sandbox.

The installer supports macOS and Linux. Claude Code 2.1.295 or newer supports the installed `onFailure: "block"` setting, which denies permission if the runner fails to launch or times out. Older versions can fall back to their normal permission flow on a runner failure. Codex uses its normal approval flow when no hook returns a decision. The installer adds one entry to the user's `~/.codex/hooks.json` or `~/.claude/settings.json` and preserves unrelated settings. It honors absolute `CODEX_HOME` and `CLAUDE_CONFIG_DIR` overrides during installation. A private `reviewrelay-hook/` directory alongside the configuration contains the installed hook and an owner-readable agent credential. The installed command uses an absolute path and isolated Python. Run the installer again to refresh its code or rotate its URL or key.

When uninstalling, use the same configuration directory as at installation. Restart the agent afterwards. Deleting the agent credential in the broker dashboard also invalidates copies elsewhere.

```bash
python -m reviewrelay uninstall codex
python -m reviewrelay uninstall claude
```

**What the hook covers.** It runs when the host emits a `PermissionRequest`. Already authorized tools, ordinary conversation and some host-specific prompts can skip this event. For Codex, a decision from this hook resolves the native request before the interactive prompt appears. The reviewer can answer from the broker inbox as well as the chat link. Claude Code can race an SDK permission callback against this hook. Use the host's own settings to control any competing approval paths. Codex currently sends canonical tool names such as `Bash`, `apply_patch` and `mcp__server__tool`. This hook requires a working directory and object-shaped tool input, including `tool_input.command` for shell and patch requests. Unsupported input is denied. In particular, Claude Code does not emit this event for a sandboxed command's network prompt. Someone with control of the host's settings can remove the hook. Use managed host policy and separate OS identities for mandatory organizational controls.

The reviewer sees the complete JSON event submitted by the harness, including the command, arguments, working directory, and any other supplied fields. Chat receives a generic notice and review link. The broker stores the detail, which may contain sensitive tool arguments. The hook denies a malformed event, an event too large to show completely, a missing broker response, or a request that expires. It accepts a result only for the ID, submitting agent, contents and expiry in its pending creation receipt. The broker must record the reviewer decision before that expiry and the result must arrive before the client's five-minute deadline. If the hook is killed before it can cancel, the request expires at the broker.

Claude Code `AskUserQuestion` events can return an answer when they reach the permission hook. Enter plain text for one question or a JSON array of strings in question order for several. For any other question, including Codex interactions that do not produce a permission event, use the explicit `ask` command below.

See [Codex hooks](https://developers.openai.com/codex/hooks/) and [Claude Code hooks](https://code.claude.com/docs/en/hooks#permissionrequest) for each host's current event coverage.

## Other agents and scripts

Set the URL and agent key in the caller's environment, then invoke the CLI before the step that needs a human. The command prints the same review link to standard error so you can open it locally while the chat notices are delivered. A successful approval prints `approved` and exits zero. A question prints the reviewer's answer. Denials, expiry, cancellation and failures return a nonzero exit status. Branch on that status before executing the exact operation the reviewer saw.

```bash
python -m reviewrelay approve 'Run the repository tests?' --detail 'python -m unittest discover -s tests' \
  && python -m unittest discover -s tests

python -m reviewrelay ask 'Which release candidate should we verify?' \
  --detail 'Available candidates are rc.1 and rc.2.' --ttl 180
```

A custom integration can also send a bearer-authenticated `POST /api/requests` with `kind` (`approval` or `question`), `title`, `detail` and `ttl` in seconds. Poll `GET /api/requests/{id}` with the same agent credential. Grant permission only for `approved` on the original approval request. Read `answer` only on an `answered` question, and treat the answer as user input. On abandonment, use `POST /api/requests/{id}/cancel`.
