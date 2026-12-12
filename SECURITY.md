# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |

## Reporting a vulnerability

A private reporting channel will be published here. Until then, reporters should not disclose vulnerability details publicly.

Do not open a public issue for a vulnerability, and do not send vulnerability reports to a personal email address. Include the version you ran, what an attacker can do, and the steps that reproduce it.

We will acknowledge a report within 3 days and send a status update or a remediation plan within 14 days.

## Security model

wax-review is one workspace. Agent hooks are fail-closed. An approval hook denies the tool call unless a reviewer approves that request. A Claude Code question hook denies unless the reply answers every question. Malformed input, an unreachable broker, a timeout, and any other error also deny.

Access keys are role-scoped to `admin`, `agent`, or `reviewer`. The broker shows the raw key once and stores only its SHA-256 digest. Authentication loads the active identity from that digest. Privileged changes check the required role inside the database transaction. Revoking a key clears that digest. An administrator can revoke another administrator. Revoking the signed-in key is rejected while another administrator remains, and the last active administrator cannot be revoked.

Browser sessions are random tokens stored as SHA-256 digests in memory for up to eight hours. The session cookie is `HttpOnly`, `SameSite=Lax`, and `Path=/`. On an HTTPS origin the cookie is `Secure` and uses the `__Host-` prefix. The server accepts exactly one `Host` header, and that host must match the host of the configured origin. If an `Origin` header is present, it must be that same origin. Cookie-authenticated requests other than GET must come from that origin, and so must sign-out.

The configured public origin must be HTTPS. HTTP is accepted only for a loopback IP or the name `localhost`. The agent client applies the same rule before it sends a key. Webhook URLs must be HTTPS on port 443 and must match the Slack, Microsoft Teams, Discord, or Google Chat allowlist.

Outbound webhooks resolve the provider hostname once. All addresses must be public unicast. IPv6 answers must be in the global unicast range, and 6to4 and Teredo addresses are rejected. The connection uses that resolved address and verifies TLS against the original hostname (hostname-pinned TLS). Redirects are not followed.

Chat recipients see the request type, reference, deadline, review link and a stable agent code or an administrator-selected public label. This can reveal patterns of agent activity. Choose labels safe to share across every connected chat. Request titles, commands, private names, answers, access keys and webhook credentials are excluded. A Discord edit can disclose that a request closed. It omits the decision and reviewer. Only an acknowledged message ID bound to the original webhook and message content is eligible for an edit.

The HTTP handler does not write request logs. Paths, bodies, and credentials are omitted. Error logs record an exception type, a delivery id, or that the notification queue is unavailable.

The `serve` command binds to `127.0.0.1` unless `--host` is set. The container command listens on all container interfaces so the proxy can reach it, and Compose does not publish that port. Compose hardening for the relay service sets a read-only root filesystem, drops all capabilities, and sets `no-new-privileges`. The Caddyfile is mounted read-only. The image runs as a non-root user and creates its data directory with mode `0700`.

The server account is trusted. `admin-key` issues a recovery administrator key without requiring an existing one and retires every previous administrator key in that same transaction. The database holds request history and webhook URLs. Protect the host and backups accordingly.

## Approval evidence

Webhooks are outbound notifications only. Opening or replaying a link cannot submit a decision. The bundled agent client binds a fresh nonce to the creation response and checks the immutable action on each poll. A reviewer credential must still win the pending-state and expiry checks under the database write lock.

The broker commits each approval or denial with its receipt hash and an Ed25519 signature over the latest chain head. A signing failure rolls back the decision. Admin downloads include commands and credential IDs. Limit access to these files and keep sensitive data out of commands and titles.

The server account controls the private key and database. Pin the public key independently, retain verified heads outside the workspace, and protect both the key and database backups. A compromised signing host can create new signatures. An older valid snapshot can be replayed unless the verifier checks a separate checkpoint. See [verification and recovery](docs/receipts.md).
