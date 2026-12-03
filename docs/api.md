# Agent HTTP API

Use TLS for all non-loopback connections. Send the agent key as an `Authorization: Bearer …` header. The key's identity determines ownership. All endpoints return JSON, except the browser page at `/r/{id}`.

1. POST `/api/requests` with `Content-Type: application/json` and a body like the one below. The response is **201** and includes the new ID, submitted contents, expiry, delivery records and status. Creating a request does not execute the action.
2. GET `/api/requests/{id}` with the same agent key until the request reaches a final state. Use a deadline. For a command request, proceed only on `approved` for the exact immutable request you submitted. For a question, use `answer` only on `answered`. Treat `denied`, `expired`, `cancelled`, HTTP errors, and unknown outcomes as a stop.
3. POST `/api/requests/{id}/cancel` when abandoning an open request. A resolved request returns **409**. The HTTP client should never automatically repeat an ambiguous create after a network error; a second POST creates a distinct request.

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
