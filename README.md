# Campaign MCP

A local stdio MCP server with browser sign-in for LinkedIn Ads and Reddit Ads. The
`linkedin_auth_status` tool checks whether the signed-in member can reach the
Advertising API. Campaign MCP also lists Reddit Ads campaigns and ads and runs
performance reports with the authorized Reddit account.

## Sign in through Telos in Claude

For an enabled Telos deployment, register the installed MCP in Claude Code:

```sh
claude mcp add --transport stdio campaign-mcp \
  --env CAMPAIGN_MCP_AUTH_URL=https://api.telosplatforms.com/api/campaign-mcp \
  -- campaign-mcp serve
```

Ask Claude **“Log into all three.”** Open the links, sign in to
Telos, and approve access at Reddit, LinkedIn, and Google. Ask Claude to finish
connecting. Campaign MCP verifies account access and saves each platform grant
in the local profile. You need permission to use each advertiser account.

The default links request read access on Reddit and LinkedIn. Ask for write
access explicitly to request their write permissions. Google uses one Ads
scope for reads and writes. Request LinkedIn Page write access separately
when an approved workflow needs to upload Page-owned images.

The Telos operator registers the three provider apps and stores their secrets
on the Telos backend. See the Campaign MCP section of the Telos backend setup
guide for callback configuration. To run Campaign MCP independently with your
own credentials, use the manual setup below.

## Connect X Ads

Run `campaign-mcp login --provider x` for reporting permissions or add
`--write` for ads and media permissions. Standalone installs use Campaign MCP's
registered public client and the callback `http://127.0.0.1:8765/x/callback`.
The browser grants consent and the local profile stores the rotating token.
Use `campaign-mcp status --provider x` to verify discovery on X's Ads MCP.
Signing in again on another standalone installation can revoke the earlier grant.
Telos-connected installations use the hosted sign-in service with its own app registration.

## Connect LinkedIn

1. In the [LinkedIn Developer Portal](https://www.linkedin.com/developers/apps),
   create or select an app and request the **Advertising API** product.
2. Ask LinkedIn to enable
   [native OAuth with PKCE](https://learn.microsoft.com/en-us/linkedin/shared/authentication/authorization-code-flow-native)
   for the app. It must expose the read-only `r_ads` scope.
3. Run the following from the checkout with Python 3.11+ and
   [uv](https://docs.astral.sh/uv/). The client ID is public.

```sh
uv run campaign-mcp login --client-id YOUR_LINKEDIN_CLIENT_ID
uv run campaign-mcp status
```

The login opens LinkedIn in the system browser. The user chooses whether to
authorize read-only ad account access. The token is saved in a user-only file
at `$XDG_CONFIG_HOME/campaign-mcp/linkedin.json` (default
`~/.config/campaign-mcp/linkedin.json`). Run login again to renew an expired or
revoked grant.

For LinkedIn Ads write access, add the advertiser's account under **Products**
→ **Advertising API** → **View Ad Accounts** for apps on Development Tier.
Verify your ad account role allows the requested changes. Then run:

```sh
campaign-mcp login --provider linkedin --client-id YOUR_LINKEDIN_CLIENT_ID --write
```

The prompt requests `rw_ads` and saves the resulting grant locally.

### Prepare a paused LinkedIn Single Image Ad

Choose the `Single Image Ad` format in the shared preview. The current writer
supports US and Canada, an English locale, and a new campaign in a verified
existing campaign group. Include one approved image and a daily budget in the
account currency such as `CAD 10/day`. Use the audience settings
`{"locale": "en_US", "audience_expansion": false, "offsite_delivery": false}`.

LinkedIn requires the image and the Direct Sponsored Content author to belong
to the same Page. Creating the ad uses `rw_ads`, and uploading the Page image
requires a grant with `w_organization_social` and the appropriate Page role.
After the advertiser approves the exact revision, use
`linkedin_ads_create_paused_ad`. A new campaign is created paused. LinkedIn
requires creative review before the creative can be set to paused. Use
`submit_for_review=true` only after the advertiser authorizes submission.
The creative is marked active for review while the verified paused campaign
prevents delivery. The creative has no organic feed distribution. Repeat the
call for the same revision to check the review and pause the creative once
LinkedIn approves it.

## Connect Reddit Ads

Create a [Reddit Ads developer application](https://ads-api.reddit.com/docs/v3/guides/quick-start/create-dev-app)
with the redirect URI `http://127.0.0.1:8765/reddit/callback`. Use an app reserved
for this callback. Run the following from this checkout and enter the app secret
at the terminal prompt or supply it through `REDDIT_ADS_CLIENT_SECRET`.

```sh
uv run campaign-mcp login --provider reddit --client-id YOUR_REDDIT_ADS_CLIENT_ID
uv run campaign-mcp status --provider reddit
```

Campaign MCP requests `adsread` and saves the short-lived token in a user-only
`reddit.json` beside the LinkedIn credential file. The app secret is needed for
the OAuth exchange and stays out of the credential file and the MCP responses.
Run login again after expiration. Call `reddit_ads_auth_status` to verify the
connection.

To authorize paused ad copies, sign in with `--write` and approve the Reddit
OAuth prompt. The command asks for `adsread` and `adsedit`. The client secret is
entered locally as above, and the token response must confirm both scopes.

```sh
campaign-mcp login --provider reddit --client-id YOUR_REDDIT_ADS_CLIENT_ID --write
```

Use `reddit_ads_preview_paused_copy` to review the exact source post, audience,
and reused campaign and ad group for a new ad name. After user authorization,
call `reddit_ads_create_paused_copy` with the same account, source ad, name, and
revision. The tool requests `PAUSED` and reads the new ad back. If the write
times out, repeat the same call to check for the existing ad without creating
another one. A copy of a text ad keeps any pricing link embedded in the post.

Use `reddit_ads_list_businesses` and `reddit_ads_list_ad_accounts` to find an
account, then call `reddit_ads_list_campaigns`, `reddit_ads_list_ads`, and
`reddit_ads_get_performance`. The tools follow Reddit's pagination, request
read-only access, and preserve the API's metric units. For example, divide
`spend` by 1,000,000 to display it in the account currency. Use `CAMPAIGN_ID` or
`AD_ID` to report per entity. Supply explicit hourly UTC start and end timestamps.
See the [Reddit report reference](https://ads-api.reddit.com/docs/v3/api/get-a-report)
for supported fields and breakdowns.

## Add the MCP server

Run the command for your client with the absolute path to this checkout.

```sh
codex mcp add campaign -- uv --directory /absolute/path/to/campaign-mcp run campaign-mcp serve
claude mcp add --transport stdio campaign -- uv --directory /absolute/path/to/campaign-mcp run campaign-mcp serve
```

Call `linkedin_auth_status` from your MCP client to verify the connection.

## List ads and report performance

Ask your MCP client **“Show me my ads summary”** or run `campaign-mcp summary`
with the same credential profile. The summary includes spend, impressions,
clicks, eCPM, CPC, and CTR overall and by platform for the last seven complete
calendar dates. Use `--days 30`, both `--start-date` and `--end-date` for an
inclusive date range, or repeat `--platform` to filter. Google uses the account's
time zone. Reddit and LinkedIn use UTC.

The rollup recalculates rates from the underlying totals and groups monetary
metrics by currency without applying exchange rates. It identifies missing
platforms and accounts and labels incomplete results as partial. Google manager
accounts require direct advertiser-account access for inclusion. Platform click
definitions can differ. Conversion metrics remain available in per-platform
reports, where each platform's attribution rules apply.

Ask your MCP client to list ads and show delivery status before running a
performance report. Inventory includes ads with no activity in the report dates.

- Reddit lists campaigns, ad groups, and ads. Its performance tool accepts
  documented fields and breakdowns, including conversion, reach, and video
  metrics where available. Spend, eCPM, and CPC are in millionths of the
  account currency.
- Google uses `google_ads_search` for inventory and advanced read-only GAQL
  reports. `google_ads_get_performance` returns account, campaign, ad group, or
  ad metrics in the account currency, with optional daily breakdowns.
- LinkedIn uses `linkedin_ads_list_inventory` for ad accounts, campaign groups,
  campaigns, and ads. `linkedin_ads_get_performance` supports LinkedIn's
  Analytics Finder pivots, daily breakdowns, and custom metric fields.
  Reconnect with `linkedin_reporting=true` to grant `r_ads_reporting` through
  an updated Telos sign-in service. Include approved write and Page permissions
  when you want to retain them.

The Google and LinkedIn performance tools return spend, impressions, clicks,
CTR as a percentage, eCPM, CPC, conversions, conversion value, CPA, and ROAS.
Unavailable metrics and ratios with a zero denominator are null.

## Connect Google Ads and Meta Ads

Add the official servers alongside Campaign MCP in the same MCP client. Each
server uses its own account authorization.

For Google Ads, enable the API in a Google Cloud project and configure
Application Default Credentials with the Google Ads scope. To use a production
ad account, the project also needs an appropriate API access level. Follow the
[Google Ads MCP setup guide](https://developers.google.com/google-ads/api/docs/developer-toolkit/mcp-server).
The example below uses `uvx` to run the version listed in the guide.

```sh
codex mcp add google-ads -- uvx --from google-ads-mcp==0.0.6 google-ads-mcp
codex mcp add meta-ads --url https://mcp.facebook.com/ads
```

For Meta, follow [Meta's connection instructions](https://www.facebook.com/business/help/1456422242197840)
to sign in and authorize an eligible ad account. If your host needs a custom OAuth
client, use the [Meta developer setup](https://developers.facebook.com/documentation/ads-commerce/ads-ai-connectors/ads-mcp-server/ads-mcp-server-get-started).

## Start a campaign

Say **campaign** or **start a campaign** in a chat with Campaign MCP connected.
In Claude Code, use the MCP prompt `/mcp__campaign-mcp__campaign` when the server
is registered as `campaign-mcp`.

1. Give a campaign topic. The agent asks for a `DESIGN.md` or an example landing
   page only if the corresponding reference is missing.
2. Choose one or more ad platforms. The agent generates a graphic for each
   platform and shows them for approval.
3. After you approve the graphics, the agent uses Impeccable to build and
   show the accompanying landing page.
4. Confirm the reviewed page and its publishing destination. The agent
   publishes the landing page and verifies the live URL.

Ad uploads and activation use their own approval workflow.

## Check creative references before making ads

Before drafting copy, generating images, preparing a preview, or creating any
ad including a paused copy, the host checks for a usable `DESIGN.md` and a
working example landing page for the advertiser. Check the brand library with
`get_brand_design`, as well as the current project and user-provided references.
If either is missing or unusable, ask the user for the file or page. If they
cannot provide it, ask whether to create it from their website and request the
website URL if needed. Continue with ads once both references are ready.

Assume a new ad should have an accompanying landing page. If the user hasn't
asked for one or supplied the destination, ask once whether to build it.
Combine the offer with any question about missing references.

Use `save_example_landing_page` to remember a verified example page's URL or
absolute local path. Campaign MCP stores the reference beside the brand's
`DESIGN.md`. The page can stay local and should only be published on request.

## Prepare a shared ad preview

Import the original image and any proposed variations into your local preview
store. Pass the returned image IDs to the MCP tools.

```sh
campaign-mcp import-ad-image /path/to/minimax-m4.png
```

Call `prepare_ad` with a shared image, headline, description, destination URL,
countries, and audience brief. Add a proposal for each selected ad account,
including its format, exact audience, and the campaign or group to reuse or
create. The host can propose different images and headlines when a platform
needs them. Show the JSON preview and render the images with
`ad_preview_image` before asking the advertiser to review it. The Reddit
`reddit_ads_list_ad_groups` tool returns the targeting for existing groups.

Use the proposal's draft ID and revision to approve selected platforms from an
interactive terminal. The command displays the platform proposals and asks
for confirmation.

```sh
campaign-mcp approve-ad DRAFT_ID REVISION reddit meta google linkedin
```

`ad_preview_status` shows approvals. To edit a preview, call `prepare_ad`
with its draft ID and expected revision. The edit clears approval for
any platform whose executable proposal changed. Previews, imported images,
and approvals are saved locally under the Campaign MCP configuration directory.
For an existing Reddit post and audience, the Reddit copy tools above handle
the paused ad creation directly. Uploading a newly prepared creative is a
separate workflow.

## Create a paused Google Responsive Display ad

Use the Google Ads scope and an API-enabled Cloud project with Explorer access
or higher for a production account. Install the optional Google auth dependency
with `uv sync --extra google`. Campaign MCP reads the same Application Default
Credentials as the official Google Ads MCP server.

Prepare a Google preview with format `Responsive Display`, a proposed new
campaign and ad group, and an average daily budget in the account currency
(for example `CAD 10/day`). For this workflow, set the audience to
`{"location_mode": "presence", "optimized_targeting": false}` and set the
countries on the shared brief. Specify the business name and long headline
as `business_name` and `long_headline`, and supply the approved asset IDs as
`landscape_image_id` and `square_image_id` in `extra_creative`. Include both
images in the Google variant's image list.

Call `google_ads_create_paused_ad` with the preview's draft ID and revision.
The default is validate-only. Review and approve the exact preview, then call
again with `validate_only=false`. Campaign MCP creates the campaign, ad group
and ad paused in one Google Ads API request. It reads back the three statuses,
the approved location settings and the destination. Retry with the same
preview after a connection failure to check the existing campaign first.

## Use Ads Manager when an MCP action is unavailable

Campaign MCP sends this workflow to the host when it connects. Use the tools
available from the connected platform MCP first. When a step is unavailable
through MCP, use the host's browser tool in the platform's official Ads Manager.
For example, upload a Google creative with the Google Ads MCP and use Google Ads
Manager to attach the asset to an ad. Keep the original account, creative,
targeting, budget, and requested draft or live status. Check the current state
before retrying a write that may have succeeded, and verify the result in the
platform. The host needs browser access and any required user approvals.

## Build a landing page from a reference site

Campaign MCP automatically downloads a pinned [Impeccable skill](https://impeccable.style/docs/new-work/)
the first time the agent builds a landing page. The first download uses the
GitHub CLI (`gh`) and verifies the archive checksum. Later calls use the copy
cached in the Campaign MCP profile.

Follow the skill and the brand's `DESIGN.md`. Ask a focused question if the
audience, hook, offer, primary action, or destination is unclear. Match the
ad's promise and keep copy concise.

1. Hero banner with the hook, a background image, and the primary CTA.
2. One short section with the details visitors need.
3. Closing banner with the same focused CTA.

Check legibility over the hero image and test the CTA on desktop and mobile.

Tell the agent the brand, the landing-page goal, the destination project, and a
reference website URL. The host uses `get_brand_design` with a stable brand
identifier, such as `telos`. If no design exists, it inspects the reference site
at desktop and mobile sizes and uses `save_brand_design` to store Markdown that
records the source URL, observed design patterns and uncertainties. The library
stores a real file at `$XDG_CONFIG_HOME/campaign-mcp/brands/BRAND/DESIGN.md`
(default `~/.config/campaign-mcp/brands/BRAND/DESIGN.md`). Existing files are
never overwritten by `save_brand_design`; edit a file explicitly to revise it.

### Add the page to an existing marketing site

Use the closest existing campaign or marketing page as a technical reference.
Read the project's instructions and follow its routing or content configuration
for the page location and URL. Check for collisions and preserve the site's
locale, navigation, and indexing conventions. Ask which site or URL to use if
the workspace leaves that choice unclear.

Compose the page from the site's shared layout, sections, design tokens, and
CTA or form components. Use existing metadata and tracking helpers where needed.
Run the site's checks and open the new route directly on desktop and mobile.
Include the page location and preview URL in the review, then use the site's
existing deployment workflow after publication is approved.

Example: “Build a landing page for our MiniMax campaign in this project. Use
brand `telos` and https://telosplatforms.com/ as the reference.”


## Campaign research

Campaign MCP keeps your research topics and their findings in
`~/.config/campaign-mcp/research.sqlite3` by default. Set `XDG_CONFIG_HOME`
to use another profile directory. Use the same setting for the MCP process and
the worker. Saving a topic and reading findings work without an account or
provider keys.

Tell your agent “Track inference pricing and new model releases for campaigns”
to save both topics. Adding a topic preserves the topics already saved. To
collect results, set `XAI_API_KEY` and `PERPLEXITY_API_KEY` in the worker's
private environment. Grok searches X and evaluates the evidence. Perplexity
searches Reddit and news. The worker sends the topic to these providers.

- Run `campaign-mcp research-now` to search all saved topics immediately, or use
  `--topic "inference pricing"` to search one saved topic.
- Run `campaign-mcp research-worker` in a separate terminal or in your OS
  service manager for the **11 AM and 4 PM Eastern** schedule. Claude Code
  can close while the worker runs. Leave the computer awake for on-time
  runs. If a run is missed, the worker can catch up when it next starts.
- Ask your agent “What campaign opportunities came up this week?” to read
  saved findings across topics. Name a topic to filter the findings.

### Persistent sandbox storage

Set `CAMPAIGN_MCP_SANDBOX_FILE` to an absolute path on the user's persistent
sandbox disk. Use the same path for `serve`, draft CLI commands, and research.
Research topics and findings, brand references, drafts, and their images use
this SQLite file. With the setting unset, Campaign reads its existing profile
files from the usual locations.

A sandbox scheduler can invoke `campaign-mcp research-due` with the same
setting at 11 AM and 4 PM in `America/Toronto`. The command searches topics
that are due and skips topics already running. A scheduler that
runs outside the sandbox can wake it before invoking the command. The command
still needs a configured research provider connection to collect findings.

### Instinct with Telos-managed storage

Instinct and other MCP clients connect to the same Telos Campaign MCP over
OAuth. Local and hosted Campaign register tools from the same catalog.
The hosted endpoint lists the tools available for the acting account's
permissions and runtime capabilities. Its first Campaign
request calls `setup_campaign`, which creates or opens the authenticated
account's private SQLite file. Saving a research topic schedules the first
run. The worker reads that file and runs searches at 11 AM and 4 PM in
`America/Toronto`, independently of chat activity.

Ask Instinct to run research now to queue searches for every saved topic, or
name a topic to search it on its own. The worker saves results to the same
file and keeps the daily schedule. The saved topics include per-topic manual
run status.

The private worker uses a persistent Railway volume and Telos's xAI and
Perplexity credentials. Telos supplies the account identity to the worker.
The public client receives a status and schedule, and can read its saved
topics and opportunities through the same gateway.

### Optional Telos hosting

Set `CAMPAIGN_MCP_RESEARCH_BACKEND=telos` in the MCP process environment
to use the Telos account's topics, storage, and scheduler. Set
`CAMPAIGN_MCP_TELOS_API_KEY` privately to an account key with
`automations:read` and `automations:write`. Use `CAMPAIGN_MCP_TELOS_URL`
for a different Telos origin. The local worker is for local storage.
Each backend keeps its own topics and findings.

## Shared Campaign in Galileo, Instinct, and Claude

Connect each client to the same Telos Campaign MCP URL and authorize the
same Telos account. Galileo uses the **Campaign** connector. Instinct can
use the remote MCP directly or run `campaign-mcp serve-instinct` with
`CAMPAIGN_MCP_INSTINCT_MCP_URL` and the path to its token in
`CAMPAIGN_MCP_INSTINCT_TOKEN_FILE`. For local Claude, register the Telos
URL as an HTTP MCP connection and complete browser consent. The full
connection grants `campaign:read`, `campaign:research`, `campaign:preview`,
and `campaign:ads`. Earlier read-only credentials need renewed consent.

Find drafts with `list_ad_drafts`. Create the proposal with `prepare_ad` or
save a Reddit copy with `reddit_ads_preview_paused_copy`. Open the returned
`review_url` in Telos to view the creative and approve its exact revision for
the selected platforms. Then ask any connected client to create the approved
paused ad on Google, LinkedIn, or Reddit. Ad-provider write authorization is
requested separately. The standalone stdio profile uses its local storage.

### Private service

Run `campaign-mcp serve-http` to serve the shared catalog at `/mcp`.
Set `RAILWAY_VOLUME_MOUNT_PATH` to the persistent volume mount so each
Telos user has a private Campaign state file.
Configure `PORT` (default 8000), a random `CAMPAIGN_REPORTING_SERVICE_KEY`
of at least 32 characters, and `GOOGLE_ADS_DEVELOPER_TOKEN` if required by
your Google Ads deployment. The Dockerfile provides the same entry point.

Deploy this interface on a private network for a trusted gateway. The gateway
authenticates end users, verifies access, and sends the service key as a bearer
credential. When calling a reporting tool, it supplies only that user's required
provider grants in the `X-Campaign-Grants` header, as URL-safe base64 of a JSON
object keyed by provider. Each value has `access_token`, `expires_at` (Unix
seconds), and `scopes` (list of strings). The service uses these values only for
the current request. Use HTTPS or encrypted private networking and omit the
credential headers from request logs. The local stdio entry point continues to
use the local profile.

## Read product analytics (GA4 and PostHog)

Campaign MCP reads your own analytics so ad results can be tied to what users
do in the product. These tools are read-only and run locally with credentials
you already have.

**Google Analytics 4.** Install with the google extra and sign in with
Application Default Credentials that include the read-only Analytics scope:

```sh
gcloud auth application-default login \
  --scopes=https://www.googleapis.com/auth/analytics.readonly,https://www.googleapis.com/auth/cloud-platform
uv run campaign-mcp status --provider ga4
```

A service account key in `GOOGLE_APPLICATION_CREDENTIALS` with Viewer access to
the property also works. Tools: `ga4_auth_status`, `ga4_list_properties` and
`ga4_run_report` (any GA4 metrics and dimensions for a date range).

**PostHog.** Create a personal API key with only the **Query Read** permission
and set:

```sh
export POSTHOG_PERSONAL_API_KEY=phx_...
export POSTHOG_PROJECT_ID=12345
export POSTHOG_HOST=https://us.posthog.com   # or https://eu.posthog.com
uv run campaign-mcp status --provider posthog
```

Tools: `posthog_auth_status`, `posthog_get_event_trends` (daily events and
unique users for events such as `$pageview` or your signup event) and
`posthog_query` (a single HogQL `SELECT`).

## No outreach

Campaign MCP covers ads, spend, analytics, research, creative and landing
pages. It never sends emails, DMs, comments or other messages to people. See
[NO_OUTREACH.md](NO_OUTREACH.md); CI fails if sending code is added.

## Development

```sh
uv sync --extra google --group dev
uv run pytest
```

GitHub Actions runs the same tests on Python 3.11, 3.12 and 3.13.

## License

Campaign MCP is released under the [MIT License](LICENSE).
