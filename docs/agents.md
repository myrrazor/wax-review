# Connect an agent

Use the **Codex or Claude Code** steps below to forward permission prompts automatically. For another agent, or to send a question yourself, use the [command-line option](#ask-from-a-script-or-terminal).

## Get an agent key

Ask your wax-review administrator for the **workspace URL** and an **agent key**. If you're the administrator, sign in, open **Access**, choose **Agent** under **Role**, enter a **Name** and select **Create credential**. Copy the token before you leave the page. Give each agent a separate key so you can revoke just that agent later.

The person answering needs a **Reviewer** credential. Keep that key separate from the agent. New to wax-review? [Start with the local walkthrough](first-approval.md).

## Connect Codex or Claude Code

On the Mac or Linux machine where your agent runs, open a terminal in the wax-review project folder. These commands also work from anywhere if you've installed the Python package.

| Your agent | Run this command | After restarting the agent |
| --- | --- | --- |
| Codex | `python3 -m wax_review install codex` | Open `/hooks`, find wax-review under **PermissionRequest**, review the command and trust it. |
| Claude Code | `python3 -m wax_review install claude` | Open `/hooks` and confirm the **PermissionRequest** hook is loaded. |

The installer prompts for your workspace URL and agent key. Paste the URL first, then the key. The key stays hidden while you enter it. For a same-computer trial, press Enter at the URL prompt to use `http://127.0.0.1:3000`.

**Try it.** Ask the agent to do something harmless that normally prompts for permission. When it pauses, open **Requests** in wax-review or follow the link in a [connected chat](channels.md). Sign in as a reviewer, inspect the command and choose **Approve once** or **Deny**. The waiting agent receives your decision.

**No request appeared?** Check `/hooks` after restarting. These integrations receive the agent's `PermissionRequest` events. Already allowed tools and ordinary conversation may skip that event entirely. To try a question on demand, use the command below.

## Ask from a script or terminal

Open Bash in the wax-review project folder. Set your workspace URL and enter the **agent** key at the hidden prompt. Replace the example URL with your own.

```bash
export WAX_REVIEW_URL=https://relay.example.com
read -rsp 'Agent key: ' WAX_REVIEW_AGENT_TOKEN && echo && export WAX_REVIEW_AGENT_TOKEN
```

After entering the key, send a question:

```bash
python3 -m wax_review ask 'Which branch should I use?'
```

Open the printed link as a reviewer and enter an answer, such as `main`. When you select **Send answer**, the terminal prints `main`. The default wait is five minutes. Use `--ttl 60` for a one-minute wait.

To require approval before running a command, show the exact command to the reviewer and use `&&` to run it only after approval. For example, from the wax-review project folder:

```bash
python3 -m wax_review approve 'Run the tests?' --tool-command 'python3 -m unittest discover -s tests' \
  && python3 -m unittest discover -s tests
```

Approval prints `approved` and exits with status zero. Denial, cancellation, expiry or a connection error returns a nonzero status, so the shell skips the test command. A program can read the answer from standard output. The review link goes to standard error. [HTTP API for custom integrations](api.md)

Use `--tool-command` for the command that will appear in the [signed receipt](receipts.md). Use `--detail` for the exact diff or plan to hash. Keep credentials out of both. Upgrade the broker before reinstalling hooks. New clients require the broker to echo a unique submission nonce.

## Disconnect an agent

Run `python3 -m wax_review uninstall codex` or `python3 -m wax_review uninstall claude` on the agent machine, then restart the agent. To disable the key everywhere, use **Access → Revoke → Revoke credential** in wax-review. If you exported the key for the command-line example, clear it with `unset WAX_REVIEW_AGENT_TOKEN`.

<details>
<summary>Hook settings, privacy and limits</summary>

- Installation adds one entry to `~/.codex/hooks.json` or `~/.claude/settings.json`. A private `wax-review-hook/` folder alongside it holds the runner and the agent key. If you use a custom `CODEX_HOME` or `CLAUDE_CONFIG_DIR`, use the same absolute directory for installation and removal. Re-run the installer to change the key or URL.
- Chat receives a short notice. The full event, including the command, arguments and working directory, is stored in wax-review and is visible to workspace reviewers. The hook denies requests it cannot fully display, malformed input and unanswered requests after five minutes.
- In Codex, a hook decision resolves the request before the interactive prompt appears. Codex uses its normal approval flow if the hook returns no decision. In Claude Code 2.1.295 or newer, the installed `onFailure: "block"` setting denies permission if the runner fails to launch or times out. Older versions may fall back to their normal permission flow. Claude SDK permission callbacks can also decide independently.
- Claude Code can forward `AskUserQuestion` when it reaches the hook. The browser recognizes standard events and gives each question its own answer field. Suggestions fill the field. Choose **Send answer** when ready. For a custom reviewer API or a raw event with several questions, send a JSON list of strings in order, such as `["main", "staging"]`, as the answer text. A sandboxed command's network prompt does not emit this event. [Claude Code hooks](https://code.claude.com/docs/en/hooks#permissionrequest) · [Codex hooks](https://developers.openai.com/codex/hooks/)
- Someone who controls the agent machine can change its hook settings. For mandatory approvals, protect the host configuration, keep reviewer credentials and the wax-review database off the agent's account, and enforce permission in the system that executes the action.

</details>
