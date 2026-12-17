[Distribution Factory](../README.md) / [Guides](README.md)

# Autopilot

Autopilot uses your saved buyer questions, competitor research and campaign results to propose an ad and a matching landing page. It starts off. You can try it without connecting an ad account.

## Start with a private draft

1. [Install Distribution Factory](getting-started.md) and open a new chat in Codex or Claude Code.
2. Send **Start Distribution Factory Autopilot**. Choose your website. If you're new, finish the website audit first.
3. Follow the private link, or run `uv run campaign-mcp board` and open **Campaigns → Automation settings**. Check the website in the picker.
4. Choose **Set up Autopilot**. Pick your objective, channels, currency and target return on ad spend (ROAS). For a dry run, choose **Advisory**, enter zero for all three limits and leave launch details empty.
5. Choose a model and enable Autopilot. With **Current chat only**, ask “Draft an Autopilot campaign for my site.” With **Codex** or **Claude Code**, the local worker requests a draft from that signed-in client.

The worker runs while the local MCP server, board or `uv run campaign-mcp research-worker` is running. Your computer must be awake. It checks for due work every 30 seconds. It reviews research on setup and at 11 AM and 4 PM Toronto time, and checks open campaigns roughly hourly. **Run now** queues an extra pass. It leaves [website monitoring](monitoring.md) and paid AI visibility checks unchanged.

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

Choose **[Check tracking](campaign-tracking.md)** to see where attribution stops. You can review copy while tracking is unresolved. A live destination and verified test receipts are required for Autopilot to submit an ad.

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
| Autonomous | Review stays on by default. Turning it off explicitly authorizes recurring Google Search launches for the selected account, country, tested destination and limits. |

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

Automatic pauses are optional. They can stop an ad on a tracking failure, when its total is reached or when the selected client recommends pausing below target on verified paid returns. Clicks alone cannot justify scaling. Optional repeats use the [discovery report](discovery.md), a matching independently validated Google campaign ID, mature paid returns at or above target and available funds. They run at the same or lower total. They never increase a live budget.
