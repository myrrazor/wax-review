# Send requests to a chat

A **route** is a chat that receives review links. You can add several. For example, add a Slack channel and a Teams chat, and reviewers in either place can open the same request. The first valid decision closes it everywhere.

## 1. Get a webhook URL

A webhook URL lets ReviewRelay post to the chat you choose. Follow the steps for **one** platform. Keep the URL private, since anyone holding it can post to that chat.

| Platform | Where to find the URL |
| --- | --- |
| **Slack** | Open [Slack app settings](https://api.slack.com/apps). Create or select an app, enable **Incoming Webhooks**, and choose **Add New Webhook to Workspace**. Select the channel, allow access and copy the URL. For a private channel, you must be a member. [Slack instructions](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) |
| **Microsoft Teams** | In your chat or channel, open **Workflows**. Choose a template that posts a webhook alert, select the destination, and save. For **When a Teams webhook request is received**, choose **Anyone** and copy its HTTP POST URL. This setting lets ReviewRelay post notices. Reviewers still need to sign in to decide. [Teams instructions](https://support.microsoft.com/en-us/office/send-messages-in-teams-using-incoming-webhooks-323660ec-12ca-40b1-a1d3-a3df47e808c4) |
| **Discord** | Open **Server Settings → Integrations → Webhooks → New Webhook**. Select the text channel, save, and choose **Copy Webhook URL**. You need permission to manage webhooks. [Discord instructions](https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks) |
| **Google Chat** | Open your space and click its name. Choose **Apps & integrations → Add webhooks**, give it a name and save. Copy the whole URL, including its key and token. Your Workspace administrator must allow webhooks. [Google Chat instructions](https://developers.google.com/workspace/chat/quickstart/webhooks) |

## 2. Add it to ReviewRelay

1. Sign in as an administrator and open **Chat routes**.
2. Under **Add a route**, choose your platform.
3. Enter a **Route name** you'll recognize, such as `Engineering Slack`. Paste the **Webhook URL** and select **Connect route**.

Your destination appears under **Connected routes**. Repeat for another chat if you like. New requests go to the routes connected when the request is created.

## 3. Try it

Send a new question from a [connected agent](agents.md). Each chat should get a short notice with a review link. Open the link, sign in with a **reviewer** key and select **Send answer**. Open the link from the other chat to see the same recorded answer. Command approvals work the same way with **Approve once** or **Deny**.

## If something goes wrong

- **The link only works on my computer.** A link to `127.0.0.1` or `localhost` points to the reader's own computer. Use a shared HTTPS address that both the agent and reviewers can reach. [Host a shared workspace](hosting.md)
- **I saved the route but see no message.** Submit a *new* request, open it in **Requests**, and check **Delivery**. A delivered status means the provider accepted the notice. For Teams, check the workflow's run history to see whether it posted to the intended chat.
- **ReviewRelay rejects the URL.** Copy the full HTTPS webhook URL again. Use a Teams Workflows URL for Power Platform or Azure Logic Apps with **Anyone** authentication. Legacy Teams connectors, tenant sign-in triggers and sovereign-cloud endpoints are unsupported.
- **Two notices arrived for one request.** An interrupted delivery can be retried. Both copies open the same request, even if it has already expired or been decided.

To disconnect a chat, go to **Chat routes → Remove → Remove route**. This stops future requests going there. To invalidate the URL itself, also delete the webhook or disable the workflow in the chat platform.
