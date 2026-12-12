# wax-review

Let your coding agent ask for permission in the chats your team already uses. wax-review works with **Codex, Claude Code, and custom agents**. It can send the same request to Slack, Microsoft Teams, Discord, and Google Chat.

Say Codex asks, **“Run the unit tests?”** Your team gets a link in Slack and Teams. One reviewer opens it, reads the command, and chooses **Approve once** or **Deny**. The waiting agent gets their decision. Anyone opening the other link sees the same result. An expired link always belongs to the old request.

[**Try your first approval →**](docs/first-approval.md) · [Set up a team workspace](docs/hosting.md) · [I received a review link](docs/reviewing.md)

<img src="docs/images/approve-once.png" width="900" alt="A reviewer sees the proposed test command, agent, time left and delivery status, and can approve it once or deny it.">

## Try it on your computer

Use Python 3.10 or newer. From this checkout on macOS, Linux or WSL, install wax-review and its Ed25519 signing dependency in a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install .
examples/demo_lma5403.sh
```

The [60-second demo](examples/demo_lma5403.sh) starts a disposable local broker, approves a simulated `terraform destroy`, denies a migration, verifies signed JSON and CSV exports, and rejects a changed receipt. It needs no chat account or infrastructure credentials and runs neither proposed command.

To create a persistent workspace, use the same terminal.

```sh
python3 -m wax_review init
python3 -m wax_review serve
```

Save the administrator key printed by the first command. Leave the second command running and open [your local workspace](http://127.0.0.1:3000). The [first approval walkthrough](docs/first-approval.md) shows you how to send a harmless request and see the answer in your terminal. You can try it before connecting a chat account or installing a coding agent.

## Connect your team

| I want to… | Start here |
| --- | --- |
| Give teammates a link they can open on their own devices | [Host a shared workspace](docs/hosting.md) |
| Add a chat, send to several chats, or remove one | [Connect a chat](docs/channels.md) |
| Connect Codex, Claude Code, or a script | [Connect an agent](docs/agents.md) |
| Build approval or question prompts into my own app | [Use the HTTP API](docs/api.md) |
| Hand signed approvals to an auditor or another team | [Export and verify receipts](docs/receipts.md) |

Each notice shows a public agent label or code, request type, short reference, deadline and link. Match the reference in **Requests** or open the link to see the private details. Pending requests appear in deadline order. The page updates when another reviewer responds. All reviewers in a workspace can see and decide all its requests.

For the tested behavior when two people respond at once or a request expires, see the [concurrency review](docs/concurrency-review.md).
