# Agent HTTP API

Use TLS for all non-loopback connections. Send the agent key as an `Authorization: Bearer …` header. The key's identity determines ownership. All endpoints return JSON, except the browser page at `/r/{id}`.

1. POST `/api/requests` with `Content-Type: application/json` and a body like the one below. The response is **201** and includes the new ID, submitted contents, expiry, delivery records and status. Creating a request does not execute the action.
2. GET `/api/requests/{id}` with the same agent key until the request reaches a final state. Use a deadline. For a command request, proceed only on `approved` for the exact immutable request you submitted. For a question, use `answer` only on `answered`. Treat `denied`, `expired`, `cancelled`, HTTP errors, and unknown outcomes as a stop.
3. POST `/api/requests/{id}/cancel` when abandoning an open request. A resolved request returns **409**. Without an idempotency key, each POST creates a distinct request, even when the title and details are identical.

```json
{
  "kind": "approval",
  "title": "Create release tag?",
  "detail": "Repository: payments\nCommand: git tag v1.2.0\nCommit: 3b7e912",
  "ttl": 300
}
```

Use `kind: "question"` for text replies. Titles accept up to 180 characters, details up to 12,000, and answers up to 8,192. TTL is an integer from 10 to 3,600 seconds, defaulting to 300. The service uses Unix timestamps in seconds. The review URL is the configured public origin followed by `/r/{id}`. Each new request snapshots all current routes.

A reviewer signs in to open the full request in the browser. A trusted custom reviewer UI may instead POST `/api/requests/{id}/decision` with a reviewer bearer key and `{"decision":"approved"}`, `{"decision":"denied"}` or, for a question, `{"decision":"answered","answer":"us-west-2"}`. Do not give this credential to the requesting agent.


## Retries and late decisions

Clients that retry submissions should generate a unique `Idempotency-Key` header for each logical operation and reuse it on retries. Use 1–128 ASCII letters, digits, periods, underscores, colons or hyphens, for example a random UUID. The broker records the key and request in the same transaction, scoped to the agent identity.

The first successful submission returns **201**. Submitting the same key again returns **409** with `request_id` identifying the original request. It creates no new approval or notifications, even if the payload changed, the request expired, or the broker restarted. A duplicate response never grants permission to run anything. An integrator reconciling a lost reply must verify the original request's exact contents and independently ensure its downstream action has not already executed. Use a new key for a new operation.

Every chat copy of a request points to the same ID. The first authorized decision before the deadline or a successful agent cancellation closes that ID. A later decision receives **409**. GET the same request to display the recorded result. A click waiting for a database write lock is checked against the deadline after acquiring the lock. If a chat provider finishes delivering a notice after closure, its link opens the closed record.
