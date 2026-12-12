# Export and verify human approval receipts

A receipt records **which reviewer credential approved or denied a proposed action**. This evidence can support an LMA 5403 insurance review or an ISO/IEC 42001 management-system review. Neither a particular policy interpretation nor certification follows from a receipt. Your organization decides which actions need review and how identities, execution logs and retention meet its obligations.

The broker records the decision before returning success. It cannot prove a human held a key, validate that a plan describes the real infrastructure, or prove that a command ran. Give every reviewer a separate credential, keep those keys off agent machines, and enforce one-time execution in your runner.

## Try it locally

Use the [installation steps](../README.md#try-it-on-your-computer) and run `examples/demo_lma5403.sh`. It starts a fresh broker on a loopback port, submits a simulated destructive action, checks the pending request, approves it and denies a second proposal. It compares HTTP and CLI output, verifies both files and checks that editing a decision fails. The demo has a 60-second timeout. It uses real keys, random IDs and the current UTC time. It deletes its temporary workspace on exit.

## Integrate a runner

1. Create an agent credential and a different reviewer credential. Give only the agent key to the runner.
2. Submit an [approval request](api.md) with the exact `tool_command` and the exact UTF-8 diff or plan as `detail`. Save the submitted bytes, request ID, response, and the association with your own job ID. Avoid credentials, sensitive arguments and personal data.
3. Poll that request ID until it closes or your local deadline passes. Compare the agent, kind, command, title, detail and lifetime against the original submission. Require an attributable `approved` result before the deadline. Stop on errors or uncertainty. Record consumption in your own durable execution system. Never use a historical receipt as permission to retry.
4. Archive the signed export and its verified head with an independently protected copy of your execution log. Compare each receipt's `diff_sha256` to your archived plan. The broker has no access to your source tree.

## Export as a workspace operator

Use **Requests → Approval receipts** as an administrator, or run the following on the broker host in the installed environment. The console reads the same workspace as `serve`. Set `WAX_REVIEW_DATA` or put `--data DIR` before the subcommand for a custom workspace. Use new output filenames for each archive.

```sh
umask 077
wax-review receipt-public-key > workspace.pub
wax-review export-receipts --format json --output approvals.json
wax-review export-receipts --format csv --output approvals.csv
wax-review verify-receipts approvals.json
```

Without `--output`, exports go to standard output. With Docker Compose, use `docker compose exec -T relay wax-review receipt-public-key > workspace.pub` and `docker compose exec -T relay wax-review export-receipts --format json > approvals.json` on the host. Run each command separately and check its exit status before distributing files. Separate exports can have different heads if decisions arrive between calls.

For automation over HTTPS, use an administrator bearer key held by the operator. Anyone with that key can administer the workspace. Give external auditors the file and trusted public key only.

```bash
umask 077
read -rsp 'Administrator key: ' WAX_ADMIN && echo
printf 'Authorization: Bearer %s\n' "$WAX_ADMIN" | \
  curl --fail --silent --show-error --header @- \
  'https://relay.example.com/api/receipts?format=json' --output approvals.json
unset WAX_ADMIN
```

The endpoint serves a UTF-8 attachment with `Cache-Control: no-store`. Omit `format` for JSON or use `format=csv`. It exports all approval decisions in the workspace in commit order, independently of inbox filters and the 100-item inbox limit. Questions, pending requests, cancellations and expirations do not create approval receipts. An empty export is `[]` or the CSV header. Verification rejects it because it contains no signed evidence.

| HTTP result | Operator action |
| --- | --- |
| 400 | Supply one supported format. |
| 401 or 403 | Check the administrator credential, host and origin. |
| 500 or incomplete download | Discard the partial file. Check broker logs, disk capacity, and the integrity of the workspace before retrying. Preserve any suspect database and key for investigation. |

## Verify on a separate machine

Install wax-review from the trusted source checkout using `python3 -m pip install .` in a virtual environment. Obtain the workspace's 64-character hexadecimal Ed25519 **public** key through an authenticated channel independent of the file transfer. Pin it before accepting evidence. No broker connection, access token, database or private key is needed.

```sh
wax-review verify-receipts --public-key workspace.pub approvals.json
wax-review verify-receipts --public-key workspace.pub approvals.csv
wax-review verify-receipts --format csv --public-key workspace.pub < approvals.csv
```

Success prints the count and signed head and exits zero. Treat any nonzero exit as a failed check. A prior authentic export remains valid. To require a particular snapshot, obtain its last hash from your separate trusted archive and pass `--expected-head "$EXPECTED_SHA256"`. For an advancing history, verify the new export, require the earlier head at its recorded position, then checkpoint the new count and head outside the broker.

## Receipt format v1

JSON contains an array of objects. CSV has a header and the same fields in the order below. All values are strings.

| Field | Meaning |
| --- | --- |
| `run_id` | Unique broker request ID. Join to `GET /api/requests/{id}` and your runner's job ID. |
| `agent_id` | Authenticated agent credential ID. |
| `tool_command` | Submitted command. The title is the fallback for clients that omit the command. Native hooks use the command for shell tools and the tool name for other actions. |
| `diff_sha256` | Lowercase SHA-256 of the unmodified UTF-8 `detail`, including line endings. Empty detail hashes the empty string. Hooks submit the serialized permission event as detail. |
| `approver_identity` | Reviewer credential ID. Names can repeat. Record the ID-to-person mapping from **Access** when issuing credentials. The request detail API retains the reviewer name after revocation. |
| `channel` | `browser` for a reviewer session, `api` for bearer authentication, `local` for direct store decisions, or `legacy` for imported history. Chat links carry no evidence of which chat the reviewer opened. |
| `decision` | `approved` or `denied`. |
| `decided_at_utc` | Broker UTC time at the decision, e.g. `2026-05-10T14:03:59Z`. |
| `prev_receipt_sha256` | Previous row's receipt hash, starting with 64 zeroes. |
| `receipt_sha256` | SHA-256 of the nine fields above in canonical JSON, as lowercase hex. |
| `chain_signature_ed25519` | Empty except on the last row, which authenticates the entire chain. The signature is 128 lowercase hexadecimal characters. |

For an independent implementation, serialize the nine named fields with Python's `json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")`. Do not normalize Unicode or line endings. Check the previous link, each hash, uniqueness of run IDs and the final signature. The Ed25519 message is the ASCII bytes of `wax-review/receipts/v1`, one zero byte, then the 32 raw bytes of the final receipt hash. Other request fields, reviewer notes and chat deliveries are outside the signed payload.

Parse CSV with a CSV reader that preserves embedded line endings. To reduce spreadsheet formula risk, export prefixes an apostrophe to commands starting with an apostrophe, tab, CR or LF, or with `=`, `+`, `-` or `@` after leading whitespace. Remove one such prefix before hashing. Import all fields as text and verify the original file before opening or re-saving it in a spreadsheet.

## Upgrade and recovery

Stop the old broker and back up the workspace before upgrading. Install the new broker first. Its first open migrates existing approval decisions in decision-time order with row order as a tiebreaker. `legacy` receipts attest to what was in the database at upgrade time. Earlier modifications cannot be detected. Upgrade clients and rerun hook installation after the broker accepts `client_nonce` and `tool_command`.

The private Ed25519 key is generated once in `relay.sqlite3.receipt-key` beside the database, with owner-only permissions. Protect and back up both files together. A missing key or invalid checkpoint blocks reopening the migrated workspace. Restore a matching backup and validate the resulting head against your independent archive. Administrator key rotation leaves the signing key unchanged. If the server account or signing key is compromised, stop trusting new exports, retain existing checkpoints, and establish a new trusted workspace and public key.
