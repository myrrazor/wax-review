# ReviewRelay

Let your coding agent ask for permission in the chats your team already uses. ReviewRelay works with **Codex, Claude Code, and custom agents**. It can send the same request to Slack, Microsoft Teams, Discord, and Google Chat.

Say Codex asks, **“Run the unit tests?”** Your team gets a link in Slack and Teams. One reviewer opens it, reads the command, and chooses **Approve once** or **Deny**. The waiting agent gets their decision. Anyone opening the other link sees the same result. An expired link always belongs to the old request.

[**Try your first approval →**](docs/first-approval.md) · [Set up a team workspace](docs/hosting.md) · [I received a review link](docs/reviewing.md)

<img src="docs/images/approve-once.png" width="555" alt="A reviewer sees the proposed test command and can approve it once or deny it.">

## Try it on your computer

You need Python 3.10 or newer and a copy of this repository. Open a terminal in the folder containing this README and run:

```sh
python3 -m reviewrelay init
python3 -m reviewrelay serve
```

Save the administrator key printed by the first command. Leave the second command running and open [your local workspace](http://127.0.0.1:3000). The [first approval walkthrough](docs/first-approval.md) shows you how to send a harmless request and see the answer in your terminal. You can try it before connecting a chat account or installing a coding agent.

## Connect your team

| I want to… | Start here |
| --- | --- |
| Give teammates a link they can open on their own devices | [Host a shared workspace](docs/hosting.md) |
| Add a chat, send to several chats, or remove one | [Connect a chat](docs/channels.md) |
| Connect Codex, Claude Code, or a script | [Connect an agent](docs/agents.md) |
| Build approval or question prompts into my own app | [Use the HTTP API](docs/api.md) |

Chat messages contain a request type and a link. Only authorized workspace members can read the details, and only reviewers can decide. All reviewers in one workspace can review all its requests.

For the tested behavior when two people respond at once or a request expires, see the [concurrency review](docs/concurrency-review.md).
