# Put wax-review online for your team

Host one wax-review workspace at an HTTPS address your teammates can open from chat. Everyone with a **Reviewer** key can read and decide every request in that workspace. Use separate workspaces for teams that need different access.

## 1. Start the server

You’ll need a server with Docker BuildKit and Docker Compose v2, a copy of this repository, and a domain name you control. Point the domain at the server and allow incoming traffic on ports **80** and **443**. Run agents on a separate machine or under an account that cannot read the server’s database or receipt signing key.

1. In the folder containing `compose.yaml`, add this line to a file named `.env`. Replace the example domain with yours.

   ```dotenv
   RELAY_DOMAIN=relay.example.com
   ```

2. In that folder, run these commands **once** to build wax-review and create the workspace.

   ```sh
   docker compose build
   docker compose run --rm --no-deps relay init
   ```

3. Save the administrator key printed in the terminal in your password manager. Start the service.

   ```sh
   docker compose up -d --wait
   ```

4. Open `https://relay.example.com` using your own domain. Caddy starts after the relay passes its health check and sets up HTTPS automatically. At **Workspace token**, paste the administrator key and choose **Open workspace**.

Always initialize a fresh volume before starting the service. This keeps the first administrator credential out of service logs. The image expects a private writable `/data` volume and `WAX_REVIEW_PUBLIC_URL` set to the external HTTPS origin when listening on all interfaces. Compose handles both. If your organization uses a private certificate authority for package downloads, pass a combined PEM trust bundle as a BuildKit secret named `pip_ca` during the image build.

## 2. Connect one chat, one agent and one reviewer

1. In **Access**, select **Reviewer**, enter the person’s name and choose **Create credential**. Give them the key privately. Repeat with **Agent** and a name such as “Release agent.” Copy each key before leaving the page.
2. In **Chat routes**, choose a platform and add the webhook URL for the chat. A webhook is the address your chat app gives you for posting messages. [Connect your chat](channels.md)
3. On the agent’s computer, connect it using the team’s HTTPS address and its agent key. [Connect your agent](agents.md)

Try a harmless question. The reviewer should see a link in chat, open the question, sign in with their reviewer key and choose **Send answer**. The answer should appear in the waiting agent. You can now add more chats or reviewers.

## Keep the workspace running

| Task | What to do |
| --- | --- |
| Check startup | Run `docker compose ps`. If HTTPS won’t load, check the domain and firewall, then run `docker compose logs --tail=50 caddy`. |
| Stop and start | Run `docker compose stop` and `docker compose up -d`. Requests and decisions survive. Anyone signed in must sign in again after the server restarts. |
| Recover administrator access | On the server, run `docker compose run --rm --no-deps relay admin-key` to issue a new key for the existing workspace. Every previous administrator key stops working immediately. |
| Remove a credential | In **Access**, choose **Revoke** beside an agent, reviewer, or another administrator. Revoke is hidden for the key you are signed in with. The workspace keeps at least one active administrator. Revoking an agent also cancels its pending requests. |
| Back up data | Stop the service and back up the entire `requests` volume, including `relay.sqlite3` and `relay.sqlite3.receipt-key`. The database retains request history, answers and secret webhook URLs. Protect the host, encrypt the volume and restrict access to backups. `docker compose down -v` deletes the volumes. |
| Export evidence | Open **Requests → Approval receipts**, download JSON or CSV and [verify the signed export](receipts.md). Keep a verified head and the public key outside the broker. |

Before upgrading from a version without receipts, stop the service and back up the volume. Follow the [migration and recovery instructions](receipts.md#upgrade-and-recovery). Never run old and new broker versions against the same database.

The server keeps request details, answers and webhook URLs in its database. Its operating-system account can read them and change the history. Keep keys and other secrets out of request text. Browser sessions last up to eight hours.

A workspace supports 32 chat routes and 100 pending requests per agent. The inbox shows up to 100 requests, with pending items first. For a local trial, follow the [first approval walkthrough](first-approval.md).
