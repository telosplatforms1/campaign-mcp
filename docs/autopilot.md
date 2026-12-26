[Distribution Factory](../README.md) / [Guides](README.md)

# Autopilot

Autopilot uses your saved buyer questions, competitor research and campaign results to propose an ad and a matching landing page. It starts off. You can try it without connecting an ad account.

## Start with a private draft

1. [Install Distribution Factory](getting-started.md) and open a new chat in Codex or Claude Code.
2. Send **Start Distribution Factory Autopilot**. Choose your website. If you're new, finish the website audit first.
3. Follow the private link, or run `uv run campaign-mcp board` and open **Campaigns → Automation settings**. Check the website in the picker.
4. Choose **Set up Autopilot**. Pick your objective, channels, currency and target return on ad spend (ROAS). For a dry run, choose **Advisory**, enter zero for all three limits and leave launch details empty.
5. Choose a model and enable Autopilot. With **Current chat only** and no connected agent, ask “Draft an Autopilot campaign for my site.” With **Codex** or **Claude Code**, the local worker requests a draft from that signed-in client.

### Choose how reviews run

In **Campaigns → Automation settings → Run reviews**, choose one of three options.

- **Automatic** is the default for new setups. It prefers an agent heartbeat, then a recurring agent task. Until a real callback arrives, the local worker handles due reviews. After 45 minutes without a callback the local worker takes over again. Check **Execution** for the active trigger and last agent check-in.
- **Local worker** keeps existing setups on their current schedule. The worker checks every 30 seconds while the local MCP server, board or `uv run campaign-mcp research-worker` is running. Keep the computer awake.
- **Manual only** waits for **Run now**. This queues one review for the local worker. It does not repeat.

Automatic and local reviews run at setup and at 11 AM and 4 PM Toronto time. Open campaigns get hourly checks. All triggers share one lock per website. Website monitoring, paid visibility checks, model choices and launch approvals stay separate.

### Connect a proactive or scheduled agent

On Autopilot startup and after enabling Automatic, the agent calls `marketing_check_in`. If the board is still waiting, use **Copy agent setup** in your agent chat. Reload an existing MCP connection to pick up the new tool.

Host developers can advertise `capabilities.experimental.distributionFactory` with boolean `heartbeat` and `scheduled` flags during MCP initialization. This is a Distribution Factory extension. Agents can also report the native tools they have through the same two arguments. Omit `website` to discover all locally opted-in sites. Discovery alone never transfers scheduling.

For a `register` response, the host creates or updates one native callback using the returned key. Call the specified tool with the website and trigger immediately and every 15 minutes. Only due reviews run. With Current chat, a `draft` response asks the agent for a private proposal using the current brief. On `stop`, remove that site's callback. Hosts without native scheduling continue locally. A remote agent needs access to the local MCP server.

The scheduled client uses your plan. It receives your public profile, research excerpts, campaign copy, feedback, goals and performance figures. Optional web research sends the public site, brand, topics and competitors to the selected client. The worker never switches clients on failure. Keep confidential details out of feedback.

## Review a campaign

Open **Campaigns**. For **Needs site preview**, build the page as described below. Click **Awaiting review** to inspect the campaign. Review the budget, platform, ad preview and landing page together. Open **Automation settings** from the campaign list to see the activity history.

- Google Search uses the same text assets as the launch request. Choose **Show another combination** to see a different order. Google selects which assets appear each time.
- Switch between Facebook and Instagram for Meta. Attach an image for a feed post or chat card, or a video for TikTok.
- For a new page, open the marketing project and ask the agent to build the campaign page. Autopilot uses the [existing site workflow](campaigns.md#add-the-page-to-an-existing-marketing-site). The agent calls `autopilot_landing_page`, builds the route, checks the shared layout, CTA and attribution on desktop and mobile, then records those checks and the preview with `save_autopilot_preview`. The board links to the preview. Publication needs separate approval.
- A destination already configured when the draft was created can be reused. New pages and edited copy need a current preview before approval or ad preparation. Enter the matching live URL in settings after publication. The preview never becomes the ad destination.
- **Approve copy** saves your review without publishing the page, launching the ad or committing a budget. The campaign shows **Copy approved**.
- **Request changes** leaves feedback for the next draft. **Reject** closes the proposal.
- Click the landing page headline, body or button text to edit it. **Save changes** returns the draft to review. Ask the agent to update the site preview after a copy edit.
- New ads and landing pages use the bundled Humanizer skill to keep the copy concise. You can edit the result without an automatic rewrite.
- **Check without launching** checks the public page, purchase event and Google Ads validation. It creates no ad. **Approve and launch** submits a live campaign. **Pause ad** stops delivery. Resuming requires confirmation.

Choose **[Check tracking](campaign-tracking.md)** to see where attribution stops. You can review copy while tracking is unresolved. A live destination is required. Missing test receipts generate a warning and leave attributed revenue unknown.

### Submit through a connected ad account

Use a [local ad connection](ad-accounts.md) with write access. Open the campaign to prepare or attach a draft. Review the exact account, destination and proposed change before confirming it. Editing the page, media or campaign name disconnects the draft.

| Platform | What you can do |
| --- | --- |
| Google Search | Validate, launch, pause and resume a fixed-budget test. |
| LinkedIn | **Prepare ad** with your account and campaign group IDs. Confirmation creates a paused campaign and submits the creative to LinkedIn for review. |
| ChatGPT Ads | **Prepare ad** with your advertiser account ID. Confirmation creates a paused campaign, ad group and ad. |
| Reddit | **Prepare paused copy** with your account and source ad IDs. The copy keeps the original post, links and targeting. The proposed creative stays private. |
| Meta, X and TikTok | **Use saved action** to attach a new, unapproved change from recent Ad drafts. If you need one, copy the prompt for your assistant. Check the exact tool and arguments before choosing **Run once**. |

For LinkedIn and ChatGPT Ads, add an image, country and published URL. The proposed daily budget is the total divided by seven, rounded down to cents. Enabling these campaigns later requires setting your own stop date. Account actions on Meta, X and TikTok can affect spend immediately. Only Google Search launches use Autopilot's automatic stop date and budget reservations.

If you see **Check submission**, verify the result in the provider account, then choose **I checked the account** to close the submission without retrying.

## Choose who decides

| Mode | Launch authority |
| --- | --- |
| Advisory | Research and draft only |
| Supervised | Review each launch on the private board |
| Autonomous | Review stays on by default. Choose standing permissions for Google Search launches and WordPress publishing independently. |

### Set standing permissions

Choose **Autonomous** and a signed-in **Codex** or **Claude Code** client in Automation settings. Choose permissions, set limits and save once. The next due review can act immediately. With manual scheduling, **Run now** can perform the same live actions. Existing setups receive no new permissions. Changing the website profile invalidates the grant until you save it again.

- **Launch Google Search ads** applies to new worker proposals only. Select Google alone and complete the account, country, live destination, purchase action and nonpolitical declaration. Automatic launches require positive limits, verified tracking and Google validation. A failed check leaves the draft for review. Other providers and new landing pages retain their existing review flow.
- **Use unallocated funds** lets the worker repeat a validated winner once at the same or lower cost when automatic launches are enabled. It checks the target ROAS, maturity, matching account and audience, and current discovery evidence. The repeat uses the proven campaign allocation. No existing reservation is released or raised.
- **Publish WordPress articles** sends a new plain-text article to the selected category without review. Set a topic, numeric category ID and daily limit (1–24). The topic guides the writing model. The worker enforces the destination, category and count. It attempts at most one post per planning pass. Toronto dates apply. The ad budget does not control publishing.

For WordPress, configure the board and worker processes with `DF_WP_SITE` (the exact domain shown on the board, without a scheme), `DF_WP_USER` and `DF_WP_APP_PASSWORD` (a dedicated [application password](https://developer.wordpress.org/rest-api/using-the-rest-api/authentication/)). Keep secrets out of chat and board settings. This connector supports one domain per process and the standard HTTPS [posts endpoint](https://developer.wordpress.org/rest-api/reference/posts/) at the site root. Redirects are disabled. Check Automation history for results. If a request times out, inspect WordPress before selecting **I checked WordPress**. The attempt still counts against the limit.

Drafts saved through chat always wait for review. A model can suggest a campaign but cannot grant itself spending authority. Stale board submissions are rejected. Only enable automatic launches if you're comfortable with new keywords and copy going live without review.

**Stop scheduling** stops future work. It cannot cancel a submitted request or pause a running ad. Pause active campaigns individually or use Google Ads. If a write is uncertain, check Google Ads for the campaign named `Distribution Factory` followed by the proposal ID. Autopilot holds the reservation and reads the account again instead of resubmitting.

## Set the budget

Each site has one currency and its own monthly, daily and per-campaign limits. These cover only launches from that local profile. Separate devices, external changes and campaigns started elsewhere do not share this ledger.

For example, with a CAD 1,000 monthly limit, 20% for experiments and 10% in reserve, CAD 200 is available for new tests and CAD 700 for validated repeats. With a CAD 50 campaign limit and CAD 75 daily limit, a CAD 50 test leaves at most CAD 25 for a second overlapping test.

Autopilot reserves the entire campaign total before submission, against both the month and each overlapping day. Paused and uncertain launches keep their reservations. Closing a campaign doesn't free its monthly allocation. The seven-day run must fit in a single Toronto calendar month. Lowering limits restricts new launches and leaves existing commitments intact. Only the user can raise limits.

## Connect Google Search

Use a [local Google Ads connection](ad-accounts.md#connect-google-ads) with write access. Hosted grants and reporting-only sessions cannot launch here. Configure the developer token in the server environment if your connection needs one. Use the advertiser account ID, its currency, a two-letter country code, a primary purchase action ID and the published HTTPS URL on the same site.

Use [Check tracking](campaign-tracking.md) to verify signup, the first payment and the selected Google purchase action. Confirm the page and the nonpolitical use of the ads on the board.

The adapter uses one exact-match keyword, one responsive Search ad, country presence targeting and a [fixed campaign total](https://developers.google.com/google-ads/api/docs/campaigns/budgets/create-budgets) with start and end dates. A rejected validation blocks launch. There is no fallback to an average daily budget.

Automatic pauses are optional. They can stop an ad when its total is reached or when the selected client recommends pausing below target on verified paid returns. Clicks alone cannot justify scaling. Optional repeats use the [discovery report](discovery.md), a matching independently validated Google campaign ID, mature paid returns at or above target and available funds. They run at the same or lower total. They never increase a live budget.
