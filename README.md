# ReviewRelay

Route a **single approval or question** from a coding agent to Slack, Microsoft Teams, Discord and Google Chat. Add destinations in a web console. A request goes to every configured destination. A reviewer can open any copy of the link, inspect the full request and decide once. The waiting agent receives the same result.

Chat messages contain only the request type and a review link. A channel member who forwards the link shares neither the command nor the authority to approve it. Reviewers sign in once per browser session. This first release is for one workgroup whose reviewers may see and decide every request.

## Try it locally

Requires Python 3.10 or newer. From the repository root, no dependency installation is needed.

```sh
python -m reviewrelay init
python -m reviewrelay serve
```

1. Open **http://127.0.0.1:3000**. Sign in with the administrator key printed by `init`. Keep that key in your password manager.
2. Under **Access**, issue one **agent** key for the harness and one **reviewer** key for yourself. Deliver each key privately to its owner. Use a different browser profile for the reviewer if you also want to keep the admin view open.
3. On the agent machine, install the library from this checkout with `python -m pip install .`, or run the commands from the repository directory. For a first question, set the origin and enter the **agent** key when prompted by the shell below (Bash).
4. Open the pending request as the reviewer. Enter an answer. It appears in the waiting terminal. This works with an empty destination list, so you can try it before connecting a chat account.

```bash
export REVIEWRELAY_URL=http://127.0.0.1:3000
read -rsp 'Agent key: ' REVIEWRELAY_AGENT_TOKEN
echo
export REVIEWRELAY_AGENT_TOKEN
python -m reviewrelay ask "Which release branch should I use?"
```

## Connect your team

Use an HTTPS address reachable by your agents and reviewers. A link to 127.0.0.1 points to each reader's own computer. The repository includes Docker Compose and Caddy for a shared deployment. Point a DNS name at a host with ports 80 and 443 available. On that host, from this checkout:

```sh
export RELAY_DOMAIN=relay.your-domain.example
docker compose build
docker compose run --rm --no-deps relay init
docker compose up -d
```

Open your domain over HTTPS and use the printed administrator key. Caddy terminates TLS and forwards the original Host header. The database lives in the named `requests` volume. Back up and restrict access to that volume. Keep `RELAY_DOMAIN` set for subsequent Compose commands. For another TLS proxy, start `serve --public-url https://your-domain` on loopback and preserve the original Host. Restrict direct access to the HTTP listener to the proxy.

- **Connect a destination.** Open **Chat routes**, choose the platform, name the route and paste a webhook URL. Add a second destination the same way. The form links to the provider's setup instructions. Each provider still requires an authorized user to create its webhook. [Channel setup](docs/channels.md)
- **Connect a harness.** On the agent machine run `python -m reviewrelay install claude` or `python -m reviewrelay install codex`. Restart the harness and complete its hook trust step where required. The hook relays native permission requests that the harness emits. `uninstall claude` and `uninstall codex` remove the corresponding hook. [Agent setup and limitations](docs/agents.md)
- **Connect another agent.** Run `python -m reviewrelay ask "Which region?"` or `python -m reviewrelay approve "Create release tag?" --detail "git tag v1.2.0"`. Use the process exit status to gate the exact action shown. Custom callers that retry submissions can supply an idempotency key to keep a single request across retries. The CLI only returns a decision. The caller executes its own action. A custom runtime can use the [HTTP API](docs/api.md).
- **Remove access.** Delete a destination to stop future deliveries to it. Revoke an agent or reviewer in **Access** to disable its key. Revoking an agent also cancels its pending requests. To invalidate a webhook outside ReviewRelay, revoke it with its provider.

## Security and operating boundaries

Use a separate trusted broker host or OS user from an agent that can run shell commands. The broker host and its administrators can issue reviewer keys, read stored request details and administer the system. A local hook is a convenience gate for a cooperative harness. For mandatory controls, protect the hook configuration and enforce permission at the system that performs the action.

- SQLite stores credential digests, immutable request contents, reviewer identity and the final decision. A transaction accepts only the first valid decision before expiry. Browser links contain opaque request IDs. Browser sessions last up to eight hours and use HttpOnly cookies, with Secure cookies on HTTPS. Restarting the server invalidates these sessions.
- The database stores webhook URLs, prompts and answers in readable form for the broker account. Use private filesystem permissions, encrypted volumes and protected backups. Avoid submitting credentials in request details. This version retains history until the operator removes the database. Database administrators can modify this history.
- Up to four deliveries run concurrently from a persistent queue. Retries have bounded backoff and honor rate-limit delays. A late delivery acknowledgment applies only to its own attempt. An interrupted send can result in a duplicate notice pointing to the same request. Removing a route cannot retract a message already sent or in flight. The decision screen shows provider acceptance or failure for each destination.
- The workspace supports up to 32 routes and 100 pending requests per agent. The inbox shows the most recent 100 requests, prioritizing pending items. Each reviewer can decide any request in this workspace. Use separate deployments for groups with different access requirements.
- Approval, denial, expiry, and cancellation are distinct outcomes. Missing authorization, a disconnected broker or an invalid response cannot produce an approval in the supplied client. Approval does not elevate OS permissions or override a harness policy that prevents execution.

## Validation

Run `python -m unittest discover -s tests -v` from the checkout. Tests exercise the HTTP server, native hook fixtures, credential roles and revocation, decision races, expiration, multi-route delivery and provider payloads using local test doubles. A live workspace is needed to verify its tenant permissions and actual chat rendering. See [the existing products we compared](docs/alternatives.md) for when an existing integration may suit your team better.
