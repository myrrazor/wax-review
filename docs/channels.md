# Connect a chat

Add a destination in ReviewRelay, choose its platform, give it a recognizable name, and paste the webhook URL from the platform. Repeat for every channel that should receive each new request. ReviewRelay posts a short notice with a link. The reviewer opens it in a browser and authenticates to read the request, answer a question, or approve or deny an action.

Use a ReviewRelay HTTPS address that every reviewer can reach. A localhost link works only on the machine hosting ReviewRelay. The chat platform needs no inbound access to the relay.

| Platform | Get the destination URL |
| --- | --- |
| Slack | In [Slack app settings](https://api.slack.com/apps), create or select an app in your workspace. Select **Incoming Webhooks**, enable it, choose **Add New Webhook to Workspace**, select the channel, and authorize. Copy its webhook URL. For private channels, the person authorizing must be a member. [Slack instructions](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) |
| Microsoft Teams | Open **Workflows** from the chat or channel menu. Pick a template that posts a webhook alert to that chat or channel, sign in, select the destination and create it. Copy the HTTP POST URL from the trigger **When a Teams webhook request is received**. Use the **Anyone** authentication option, which accepts a request signed by the secret in the URL. ReviewRelay does not acquire tenant OAuth tokens. Tenant policies can restrict this template. Consider adding a co-owner so the workflow survives staff changes. [Microsoft instructions](https://support.microsoft.com/en-us/office/send-messages-in-teams-using-incoming-webhooks-323660ec-12ca-40b1-a1d3-a3df47e808c4) |
| Discord | Open **Server Settings → Integrations → Webhooks**, choose **New Webhook**, set the target text channel, save, and **Copy Webhook URL**. You need permission to manage webhooks there. [Discord instructions](https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks) |
| Google Chat | Open the space, click its name, choose **Apps & integrations → Add webhooks**, give the webhook a name and save. Copy the full URL, including the key and token. Your Workspace admin must allow incoming webhooks. [Google Chat instructions](https://developers.google.com/workspace/chat/quickstart/webhooks) |

ReviewRelay accepts standard commercial Slack, Discord and Google Chat URLs, plus Microsoft Teams Workflows signature URLs on Power Platform or Azure Logic Apps. Legacy Teams connectors, tenant OAuth triggers, arbitrary webhook receivers and sovereign-cloud endpoints require a different adapter. Provider delivery status means the endpoint accepted the notice. Teams workflow execution history can show whether the later post succeeded.

Every notice for one request opens the same decision. An older message continues to open its original request, including its recorded result or expiry. Slow or interrupted delivery can produce a duplicate notice. Discord sends use its confirmation mode. The relay bounds each outbound attempt, and on rate limiting or service unavailability observes a valid provider retry delay of up to one hour while the request is pending.

Remove a route in ReviewRelay to stop new notices. To invalidate the URL itself, delete the provider webhook or disable its workflow in the platform. A webhook URL allows anyone holding it to post to the configured chat. Store it only in ReviewRelay's protected settings and your organization's secret manager.
