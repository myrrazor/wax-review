# Changelog

All notable changes to this project are documented in this file.

The format is based on Keep a Changelog, and this project follows Semantic Versioning.

## [Unreleased]

### Added

- Security policy, contributor guide, this changelog, and a hand-run CI script (`scripts/ci.sh`).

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
