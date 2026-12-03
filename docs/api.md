# Request a decision over HTTP

Use this API when you want a custom agent to pause for a person. If your agent can run shell commands, the [command-line guide](agents.md#ask-from-a-script-or-terminal) offers a shorter setup.

You'll need the workspace URL and an **agent** key. Use HTTPS for a shared workspace. Send the key in the `Authorization: Bearer <agent-key>` header on every call, and use `Content-Type: application/json` when sending JSON.

## 1. Send the request

Send `POST /api/requests` with a title and the exact action you want reviewed.

```json
{
  "kind": "approval",
  "title": "Create release tag v1.2.0?",
  "detail": "Repository: payments\nCommit: 3b7e912\nCommand: git tag v1.2.0 3b7e912",
  "ttl": 300
}
```

A **201 Created** response includes the request's `id`, the submitted fields, `status: "pending"`, and its expiry. Save the ID. Each chat connected at the time of submission gets a link to `/r/{id}`.

For a written answer, use `"kind": "question"` and put your question in the title. The optional `ttl` is the time to wait in seconds. It defaults to 300 and accepts values from 10 to 3,600. Titles can contain up to 180 characters and details up to 12,000.

## 2. Wait for the result

Poll `GET /api/requests/{id}` with the same agent key. Set a deadline on your client. Use the result only if the ID and action match the request you submitted.

| Status | What the agent should do |
| --- | --- |
| `pending` | Wait briefly and check again. |
| `approved` | The reviewer approved this action. The caller may execute it once. |
| `answered` | Read the reviewer's reply from `answer`. |
| `denied`, `expired`, or `cancelled` | Stop. This request is closed. |

If your client abandons a pending request, send `POST /api/requests/{id}/cancel`. A decision or cancellation submitted after the request has closed receives **409 Conflict**. Fetch the same ID to see the recorded outcome. Treat network failures, unknown statuses, and mismatched responses as reasons to stop.

## Retry a submission safely

For clients that retry, generate an `Idempotency-Key` for each new operation. A random UUID works. Send it as a header on the first submission and reuse it only when retrying that same operation.

If the first call succeeded but its response was lost, a retry returns **409** with the original `request_id`. It creates no second request or notification. Check the original request and whether your system has already performed the action before continuing. A conflict response cannot authorize execution.

Keys are scoped to the agent, survive server restarts, and accept 1–128 ASCII letters, digits, periods, underscores, colons or hyphens. Without this header, each submission creates a separate request, even if it has the same title.

## Build your own reviewer screen

ReviewRelay includes a [browser review page](reviewing.md). A custom screen can submit `POST /api/requests/{id}/decision` using a **reviewer** key with one of these bodies:

| Reviewer chooses | JSON body |
| --- | --- |
| Approve the action | `{"decision":"approved"}` |
| Deny the request | `{"decision":"denied"}` |
| Answer a question | `{"decision":"answered","answer":"staging"}` |

Answers accept up to 8,192 characters. Keep reviewer keys private and separate from agents. The first valid decision before expiry closes the request. Later clicks open the recorded outcome in the browser. [How concurrent decisions work](concurrency-review.md)
