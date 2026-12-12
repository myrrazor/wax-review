# Concurrent approval review

A chat notification points to one request ID. The broker checks that ID, the reviewer identity, the pending state and the expiry under the same SQLite write lock. Approval, denial, an answer, cancellation and expiry are terminal. The first valid transition wins. Other reviewers can read the result, including who decided and when. Each waiting client checks the ID, issuer, content and lifetime against its original creation receipt.

| Case reviewed | Result |
| --- | --- |
| Two chats return different answers | One response succeeds. The other gets HTTP 409 and its browser refreshes the recorded outcome. |
| Two agents or two executions ask the same question | Distinct submissions get distinct IDs. Matching titles and commands never merge them. |
| A click arrives before expiry but waits on the database lock | The broker checks the clock after it obtains the lock. At or after the deadline it persists expiry and rejects the decision. |
| An agent cancels while a reviewer approves | One terminal transition commits. A later cancellation or approval cannot change it. |
| The same keyed submission is retried after a timeout or restart | The original agent's submission key maps to its original ID. The retry receives a conflict and creates no new notices. |
| A delivery worker stalls, is replaced, then acknowledges late | Acknowledgment must match the active delivery attempt. It cannot overwrite a newer attempt or decide a request. |
| A slow chat finishes after a faster chat decides | The late notice still opens the original closed request. A separate new request stays independent. |
| A reviewer signs out during a long poll | The broker checks the session again before returning a snapshot. A signed-out session gets HTTP 401. |
| Discord accepts a notice after the decision commits | The worker records the matching acknowledgment and queues an edit. The edit can survive restart and respects route cooldowns. |

## Verification

- **Hosted cloud container.** Submitted 32 concurrent approve and deny responses. One returned 200 and 31 returned 409. Restarted the container and checked that the winner's entire record persisted. Submitted two identically titled requests with different deadlines, waited for actual expiry, rejected the old link and approved the new one. Also verified a question round trip and revoked the test identities.
- **Fan-out over HTTP.** Four isolated local receivers accepted real serialized POSTs from the Slack, Teams, Discord and Google Chat adapters. All contained the same review link. No request contents or broker keys appeared in the messages. A test-only connection factory connected the receivers to loopback. No live workspaces received messages.
- **Browser.** Two Chromium sessions raced different answers. Both displayed the winner. The checks also covered automatic expiry, drafts during refresh, cross-tab sign-out and an old request's delayed poll arriving after navigation to a new one.
- **Storage and native client.** Eight processes made 400 competing decisions on 50 requests with identical titles. Exactly one decision committed per ID. Two real CLI clients with identical prompts returned separate outcomes. The Codex app server discovered the hook installed into a temporary configuration directory.

Run `./scripts/ci.sh` for the full suite. See [lifecycle tests](../tests/test_lifecycle.py) and [live update tests](../tests/test_live.py) for competing decisions, revoked sessions, delivery leases and deadline ordering.

The running broker signals waiting clients and notification workers after a database commit. A waiter holds no database lock. Signals are process-local. If another process changes the database, the next timed read picks up the change. Keep one serving process per workspace.

The broker records a decision once. External action execution remains the caller's responsibility. A network interruption can produce duplicate chat notices with the same ID. A chat platform may keep displaying its original notification text after closure; the review page always reads the broker's record. Tenant-specific webhook authorization and rendering still need verification in a real workspace.
