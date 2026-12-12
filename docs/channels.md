# Send requests to a chat

A **route** is a chat that receives review links. You can add several. For example, add a Slack channel and a Teams chat, and reviewers in either place can open the same request. The first valid decision closes it everywhere.

## 1. Get a webhook URL

A webhook URL lets wax-review post to the chat you choose. Follow the steps for **one** platform. Keep the URL private, since anyone holding it can post to that chat.

| Platform | Where to find the URL |
| --- | --- |
| **Slack** | Open [Slack app settings](https://api.slack.com/apps). Create or select an app, enable **Incoming Webhooks**, and choose **Add New Webhook to Workspace**. Select the channel, allow access and copy the URL. For a private channel, you must be a member. [Slack instructions](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) |
| **Microsoft Teams** | In your chat or channel, open **Workflows**. Choose a template that posts a webhook alert, select the destination, and save. For **When a Teams webhook request is received**, choose **Anyone** and copy its HTTP POST URL. This setting lets wax-review post notices. Reviewers still need to sign in to decide. [Teams instructions](https://support.microsoft.com/en-us/office/create-incoming-webhooks-with-workflows-for-microsoft-teams-8ae491c7-0394-4861-ba59-055e33f75498) |
| **Discord** | Open **Server Settings → Integrations → Webhooks → New Webhook**. Select the text channel, save, and choose **Copy Webhook URL**. You need permission to manage webhooks. [Discord instructions](https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks) |
| **Google Chat** | Open your space and click its name. Choose **Apps & integrations → Add webhooks**, give it a name and save. Copy the whole URL, including its key and token. Your Workspace administrator must allow webhooks. [Google Chat instructions](https://developers.google.com/workspace/chat/quickstart/webhooks) |

## 2. Add it to wax-review

1. Sign in as an administrator and open **Chat routes**.
2. Under **Add a route**, choose your platform. Check **Example notice** to see what information appears in chat. This preview sends nothing.
3. Enter a **Route name** you'll recognize, such as `Engineering Slack`. Paste the **Webhook URL** and select **Connect route**.

Your destination appears under **Connected routes**. Repeat for another chat if you like. New requests go to the routes connected when the request is created.

## 3. Know what reviewers see

An approval might read like this.

> **Release bot needs approval** · `#8C42E7B1` · Due 15:05:00 UTC
>
> Review action →

For a question, the link says **Answer question**. The eight-character reference matches the start of the request ID. Search for it in **Requests**. Always check the full action on the review page before deciding. A short reference can repeat.

Under **Access**, you can set an optional **Chat label** while creating an agent credential. Use a name that everyone in all connected chats may see. Otherwise wax-review shows a stable code such as `Agent 7A3C90`, including for existing credentials. The private credential name stays in the workspace.

| Chat | How the deadline appears | After closure |
| --- | --- | --- |
| Slack | Local time where supported, with a UTC fallback | Open the link for the outcome |
| Microsoft Teams | UTC on an Adaptive Card | Open the link for the outcome |
| Google Chat | UTC beneath the request type | Open the link for the outcome |
| Discord | Relative time | wax-review tries to replace the original notice with **Review closed** or **Question closed** and **View outcome** |

The [Discord edit](https://docs.discord.com/developers/resources/webhook#edit-webhook-message) uses the same webhook. It requires a matching acknowledgment from Discord. Removal of a route, a missing acknowledgment or a provider error may leave the old text visible. Decisions and answers stay private. The signed-in review page always has the current record.

## 4. Try it

Send a new question from a [connected agent](agents.md). Each chat should get a short notice with a review link. Open the link, sign in with a **reviewer** key and select **Send answer**. Open the link from the other chat to see the same recorded answer. Command approvals work the same way with **Approve once** or **Deny**.

Before rollout, do this in a test channel on each platform your team uses. Check notification previews on an actual phone, follow the link while signed out, and time a harmless request from submission to phone notification and back to the waiting agent. A provider’s HTTP acknowledgment covers only the first part of that trip.

## If something goes wrong

- **The link only works on my computer.** A link to `127.0.0.1` or `localhost` points to the reader's own computer. Use a shared HTTPS address that both the agent and reviewers can reach. [Host a shared workspace](hosting.md)
- **I saved the route but see no message.** Submit a *new* request, open it in **Requests**, and check **Delivery**. A delivered status means the provider accepted the notice. For Teams, check the workflow's run history to see whether it posted to the intended chat.
- **wax-review rejects the URL.** Copy the full HTTPS webhook URL again. Use a Teams Workflows URL for Power Platform or Azure Logic Apps with **Anyone** authentication. Legacy Teams connectors, tenant sign-in triggers and sovereign-cloud endpoints are unsupported.
- **Two notices arrived for one request.** An interrupted delivery can be retried. Both copies open the same request, even if it has already expired or been decided.

To disconnect a chat, go to **Chat routes → Remove → Remove route**. This stops future requests going there. To invalidate the URL itself, also delete the webhook or disable the workflow in the chat platform.
