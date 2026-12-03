# Existing options

We checked whether an existing tool already offered simple setup for native coding sessions, multiple team chat destinations, and a review link that remains safe to forward. These products cover substantial portions of that workflow.

| Product | When to choose it | Setup or coverage relevant to this project |
| --- | --- | --- |
| [Preloop](https://github.com/preloop/preloop) | Teams that want an agent governance platform, native Claude Code and Codex gates, and interactive approvals in Slack. | In [stable v1.0.2](https://github.com/preloop/preloop/blob/v1.0.2/backend/preloop/services/event_webhooks/approval_shim.py), a workflow selects one chat webhook. The [v1.1.0-rc.6 guide](https://github.com/preloop/preloop/blob/v1.1.0-rc.6/docs/chat-connections.md#teams-setup) adds Teams and cross-platform personal notifications. Its identity-linked Teams bot requires tenant setup. Its simpler webhook path posts a bearer review link. |
| [withHuman](https://withhuman.ai/) | Existing coding hooks, reviewer groups and escalation with a hosted approval inbox. | The [notification guide](https://withhuman.ai/docs/web-app/notifications.md) describes Slack and Discord direct messages pointing to a private review page. Teams is absent from the documented channels reviewed. |
| [Contro1](https://contro1.com/docs/connect-an-agent/codex) | Organizations that want governed application actions and designated reviewers in Slack or Teams. | Its optional Codex hook covers selected Bash commands. [Teams onboarding](https://contro1.com/docs/microsoft-teams-approval-connector) uses Microsoft Entra identity and personal app installation. |
| [Switch](https://github.com/sandbox-quantum/switch) | Teams that want their agents working together inside shared chat rooms. | Switch hosts agent sessions. ReviewRelay attaches to the permission hooks of a running local harness after configuration and restart. |

ReviewRelay's narrower purpose is to let a workgroup keep its agent workflows, paste several chat webhooks into one screen and use those destinations for the same human decision. This repository implements browser review through shared links. Workspace OAuth installation, chat-native approval buttons, per-project routing and SSO are outside this release.
