# Distribution Factory

An open-source (MIT) MCP server for campaign planning, ad previews, research,
and ad-platform reporting. Codex and Claude Code launch it locally over stdio.
It needs no Telos account: your brand files and drafts stay on your machine. You
choose [how to sign in to ad accounts](#two-ways-to-connect-ad-accounts): locally with your
own platform developer apps, or through Telos, which is free and needs
no developer apps or keys of your own, except an API key for ChatGPT Ads.

## Local app

Run `uv run campaign-mcp board` and use **Website setup** to add the public
brand, topics and competitors. The sidebar opens the same local reports used
by the research tools. The site picker switches between saved websites.
Changing a research profile starts a new visibility series.

- **AEO/GEO** lists questions, engine coverage, recorded answers and citations.
  Record a completed answer to add its external citations to **Backlinks**.
  Local models stay separate. Schedule ChatGPT Search in **Monitoring**.
- **Wallet** shows your shared Telos balance and recent transactions. Use **Add credits**
  for the same checkout and auto-reload settings you use in Telos.
- **Backlinks** tracks prospects and verified links. **Article inclusion**
  shows publisher evidence and can analyze pasted public HTML.
- **Content** generates briefs and accepts public page snapshots for offline
  checks. **Competitor research** compares answer coverage, links to audited
  pages and opens saved competitor ad boards.
- **Ad drafts**, **Ad performance** and **Research signals** use saved records.
  Drafts, past ad boards, competitor ad boards and signals span the local
  profile. Saved ad results are matched by brand.
- **HARO inbox** stays optional. Opening a report does not access a mailbox,
  query an engine, publish, send outreach or enable a schedule.

## Article inclusion and link monitoring

Use the [editorial workflow](EDITORIAL.md) to review AI citations and competitor
links, prepare sourced comparison entries, and track owner decisions and link
changes. The local reader is optional. No subscription or sending integration is required.

## Answer visibility (AEO and GEO)

Automated ChatGPT AEO requires a paid integration because each live search
uses a provider API. Telos charges the configured provider cost with no markup,
up to US$0.0015 per completed answer. Local page audits, question generation
and saved reports remain free. [Set up your wallet](VISIBILITY.md#optional-chatgpt-search-through-telos)
or see [local tools](VISIBILITY.md#live-ai-browser-adapters) for existing deployments.

Run the [offline walkthrough](VISIBILITY.md) or ask for an answer visibility
audit during onboarding. Use your existing public website snapshots, topics
and competitor list. No key or subscription is needed. The audit produces
content briefs and test questions. Import observed answers to compare engines
and prioritize citation sources for backlink review. Optional local model
checks stay separate. Missing measurements remain unknown.

### Buyer intent

Ask the model in your connected chat to score purchase readiness for your product.
It supplies a score from 0 to 100 and a short reason for each query. Distribution
Factory validates and sorts those judgments. Queries without an assessment
stay unscored. No extra model account or API call is required for scoring.

In **AEO/GEO → Questions**, use **Copy scoring request** to ask your agent to
score the current profile. For a preview without saving, ask the agent to use
`score_aeo_buyer_intent`. See [scoring and data sources](VISIBILITY.md#buyer-intent-scoring).

## Website discovery and optional HARO

Start Distribution Factory with a marketing website. After the audit the client
uses public topics and competitors to search for relevant directories, editorial
coverage and mentions. Ask for your backlink report to review candidates.
A candidate counts as a link only after someone inspects the referring page.
No ad account, inbox or journalist subscription is required.

- **Skip HARO** is the default. Continue immediately or add it later.
- **Set up HARO** opens [source signup](https://www.helpareporter.com/).
  Use your own account to receive digests and submit answers yourself.
  If you already subscribe, confirm that to the assistant. No password,
  forwarding, shared subscription or submission service is involved.
- **Open the [private HARO inbox](HARO.md)** from the Campaigns sidebar
  in `campaign-mcp board`, or run `campaign-mcp haro example.com` separately.
  Connect your free Connectively account to read open HARO questions. Filter
  by topic and deadline, write your own answer and open the source to submit.
  Digest import and read-only mailbox checks are optional fallbacks. The
  [Connectively MCP extension](https://www.connectively.us/mcp) needs no paid plan.
- **Review my HARO requests** uses your client's authorized Gmail or Outlook
  connector only when requested. Keep private queries out of the public queue.
- **Enable daily discovery** separately opts this site into one rotating public
  search per day. The research worker uses its Perplexity key. On local installs
  run the configured research worker. On hosted installs the state scheduler
  uses the signed-in owner's database. Disable daily discovery to stop future
  searches. The worker never reads an inbox or submits anything.

The `distribution_setup` tool accepts a domain and returns the saved plan,
daily status and HARO preference. Set `haro` to `signup`, `self_managed` or
`off`. Confirmation is self-reported. Skipping or disabling HARO preserves
public discovery and saved work. Local storage is per OS profile. Hosted
storage is per authenticated owner. Both separate settings by website.

## Install locally

Install Git, [uv](https://docs.astral.sh/uv/getting-started/installation/), and
either Codex or Claude Code. Distribution Factory requires Python 3.11 or later. uv can
download a compatible Python if you need one.

```sh
git clone https://github.com/telosplatforms1/campaign-mcp.git
cd campaign-mcp
uv sync
```

For Google competitor ads, the connector starts a fresh browser without using
your personal profile. If Chrome is installed, no separate setup is needed.
Otherwise run `uv run python -m playwright install chromium` in this checkout.
On Linux, use `uv run python -m playwright install --with-deps chromium`
to include browser system libraries.

### Add the MCP server

From the checkout, run the line for your client. `$PWD` supplies the absolute
path so the client can launch Distribution Factory from any project.

```sh
codex mcp add distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
claude mcp add --scope user --transport stdio distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
```

Open a new chat and start with a brand audit: run the **Get started** prompt
(`/mcp__distribution-factory__get_started` in Claude Code) or ask **“Audit my website
https://example.com.”** Once you provide the URL, the assistant reads the public site directly with
its web tools and saves product, audience, competitor and brand notes. It
records design details and flags anything it could not verify.

You can specify **Telos** or **Open source** in your opening message. The
assistant remembers your choice for that website. Change it in **Website
setup → Edit → Connector preference** or ask the assistant to change it.
This preference selects setup instructions. Your sign-ins, provider permissions
and research backend stay unchanged.

The first review covers visibility in AI answers, content ideas, competitors,
research signals, backlink prospects, article inclusion and optional HARO.
It also explains private campaigns, drafts, ad performance and Connectors.
The assistant recommends one concrete improvement. No ad account or paid
subscription is required for this review.

Website topics generate questions and content briefs. Only topics you
specifically ask to monitor go into **Research signals**. Daily discovery
and HARO start off. A page audit cannot measure live AI mentions. Use
Wallet to set up the optional paid ChatGPT integration. The local competitor
worker can refresh eligible saved ads while the app runs. The welcome
reports worker status separately from the initial audit.

If you request an ad campaign, connect the relevant accounts, share an
export or skip sign-in. The assistant can [review past campaigns](#learn-from-past-ads)
and propose [a test](#find-and-test-wedges). A private plan never authorizes
publication, outreach or spending.

### Pick up where you left off

Open a new chat and say **“Let's continue with Distribution Factory.”** It looks up
your saved brands, says what is done and offers the next step, without asking for
your website again. With several brands, it asks which one. It notes where you are in the brand's `PROGRESS.md`,
which points to each saved campaign for its copy, graphics and approvals, and keeps a wedge you are still discussing as
an idea in `HYPOTHESIS.md`. Publishing, creating ads and spending money always need a new yes. Saved
work belongs to one install or Telos account and is not shared between them.

To explore without a website, ask **“Show me a sample ads summary.”** The
`sample_ads_summary` tool returns synthetic campaigns and research data
without credentials. This setup was verified from a clean macOS clone with an
empty Distribution Factory profile.

### What works without a Telos account

These workflows also work without ad accounts or research API keys.

- Open the guided campaign prompt and explore synthetic ad and research data.
- Audit a brand's website into saved product, clients, competition and brand documents and a `DESIGN.md`.
- Save a brand's `DESIGN.md` and a reference landing page.
- During onboarding, `extract_brand_logo` reads the public HTTPS header or navigation for inline or linked SVG marks and transparent PNGs. It saves PNG variants and source metadata per brand. It does not run site JavaScript. For an unsupported mark, upload a transparent PNG and pass its `image_id` instead.
- Reserve an empty corner in the static ad layout. Call `apply_brand_logo` with the brand and imported image ID. It picks the highest contrast variant, defaults to 6% width with a 5% inset, and returns a separate draft image ID. Preview that version before approval.
- Save past ad results and compare taglines from a pasted report or spreadsheet.
- Import an image, prepare and review an ad draft with supplied account and
  placement details, and approve its exact revision in an interactive
  terminal. Creating the ad requires provider authorization.
- Save research topics and read any findings already saved on the machine.

Drafts, approvals, brand references, and research persist across restarts.
The default profile is `~/.config/campaign-mcp`. To use a different profile,
set `XDG_CONFIG_HOME` to the same value for the MCP process and terminal
commands.

### Credentials and tools for optional features

| Feature | What you need |
| --- | --- |
| Reddit inventory, reporting, and paused ad copies | A [Reddit Ads developer app](#connect-reddit-ads), its client ID and secret, and access to the ad account. Request write access for paused copies. |
| LinkedIn inventory | A [LinkedIn Advertising API app with native OAuth and PKCE](#connect-linkedin), its client ID, and access to the ad account. |
| LinkedIn performance reporting | `r_ads_reporting`, requested by default locally and through the [hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude). |
| New LinkedIn Single Image Ads | `rw_ads` and `w_organization_social`, requested by default locally and through the [hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude), as a LinkedIn member with the required Page role. |
| Google Ads inventory, reporting, and paused ad creation | A desktop OAuth client in an enabled Cloud project, or [Google Application Default Credentials](#connect-google-ads) with the optional `google` dependency. |
| ChatGPT Ads inventory, reporting and paused ad creation | An [Advertiser API key](#connect-chatgpt-ads) for the ad account. Use a read-only key for reporting or a key with write access for creating ads. |
| X Ads and Meta Ads through their own Ads MCP servers | [Browser consent for the ad account](#connect-x-ads-and-meta-ads). X needs your own X app in `X_ADS_CLIENT_ID`. Meta needs your own Meta app in `META_ADS_CLIENT_ID`. |
| Fetching new research or running the local research worker | Your own xAI and Perplexity keys in Connectors or the [research process environment](#run-local-searches-with-your-own-keys). |
| Loading the landing-page design skill | GitHub CLI (`gh`) and network access for the [first Impeccable download](#build-a-landing-page-from-a-reference-site). The verified copy is cached locally. |
| Ad accounts [through Telos](#two-ways-to-connect-ad-accounts) | A Telos account, plus access to the ad accounts you connect. |
| Research through the hosted Distribution Factory | A [Telos account and browser OAuth](#instinct-with-telos-managed-storage). The hosted worker uses Telos's provider keys. |
| Direct access to the Telos research API from a trusted local process | A [Telos account API key](#optional-telos-hosting) with `automations:read` and `automations:write`. |

## Two ways to connect ad accounts

Open **Connectors** in the sidebar of `campaign-mcp board`. The page covers
all websites in your local profile. Viewing a tab leaves sign-ins unchanged.
Select **Telos** or **Open source** first, then **Setup guides** or a provider name for direct links, steps, permissions,
costs and troubleshooting. The same guide is available inside the setup form.
Use **Copy** to register a displayed redirect URL exactly as shown.

The agent can answer “Where do I get Reddit Ads credentials?” with
`connector_setup_guide(provider="reddit", approach="open_source")` or explain
managed consent with `connector_setup_guide(provider="reddit", approach="telos")`.
Omit the provider for the directory. Looking up help never starts sign-in.
The local board and the hosted MCP catalog use the same guide definitions.

- **Open source** → **Setup** opens a credential form for your provider.
  Enter the requested values, choose **Save credentials** and approve browser
  consent when prompted. **Verify** checks live access. **Manage** replaces or
  removes saved credentials. **Disconnect** clears just the OAuth sign-in.
  No terminal or restart is required for these changes.
- **Telos** → **Sign in to Telos** opens the approval page in one click.
  After approval, return and select **Refresh**. Connect individual platforms
  here. For reports choose **Connect → Reporting only → Continue** and
  select **Refresh** after the provider approves. Signing out on this device returns ad
  tools to local credentials. Telos keeps its separate platform connections.

The local board uses macOS Keychain, Windows Credential Manager or Linux
Secret Service through [keyring](https://keyring.readthedocs.io/en/latest/).
A working, unlocked device store is required for in-app saving. An unavailable
store stops the save. Entered credentials and OAuth grants for apps configured
this way stay in the device store. The profile records the field names and
sign-in markers. The app never shows saved values again. Replacing credentials
clears the previous app sign-in. Revoke access separately at the provider.
Existing file-based sign-ins and Telos sign-in storage are unchanged.

The board, local MCP process and local research worker must run as the same OS
user with the same configuration profile and keyring access. Existing environment
settings take precedence for the corresponding fields. For headless servers use
the environment and CLI instructions below. Each user supplies their own developer
accounts and any provider keys they choose to use.

The board requests reporting access by default. Authorizing ad access still
leaves the existing ad approval step in place. Under **Other connectors**,
choose project files and report imports or open GitHub and PostHog setup in
Telos. Research, AI search and HARO remain independent of ad sign-in.

A local install connects with your own platform apps and keys. The agent’s
`connect_ad_accounts` tool includes the same in-app steps for each local
platform. The command-line instructions below remain available for headless
installations.

Or choose Telos, which uses its own platform apps, so you skip registering yours.
Open the link your assistant gives you on the same computer. Approve Telos access.
For reporting, return to **Connectors → Telos → Refresh** and connect the
selected provider, or ask the agent for the provider's read-only link.
After provider consent, say “done” in the same chat.
There is nothing to add or restart. The ad account sign-ins stay on Telos's servers, and this
machine keeps only a Telos sign-in, which lasts 90 days.

While you are signed in, the ad account, ad draft and ad creation tools use Telos instead of
your own platform apps, and you approve ads in Telos. Brand files, research and boards stay on
your machine. Pictures an ad uses are sent to Telos with its draft. Run
`uv run campaign-mcp logout` to go back to your own platform apps.

## Connect TikTok Ads

Use the official TikTok for Business MCP server. In Connectors, select Telos, refresh and choose TikTok Ads.
For an independent local installation run `campaign-mcp login --provider tiktok --read-only`.
The CLI registers a public OAuth client for its local callback and uses PKCE. A pre-registered
local client can supply `TIKTOK_ADS_MCP_CLIENT_ID`. Telos uses a separate public MCP client
registered for its HTTPS callback, configured as `CAMPAIGN_MCP_TIKTOK_CLIENT_ID`.

Use `tiktok_ads_list_tools` to discover the current advertiser's tools and `tiktok_ads_call_tool`
for tools explicitly marked read-only. TikTok uses one MCP scope. Distribution Factory enforces
reporting-only access internally. Account changes require a write-enabled sign-in and an
exact, single-use approval for a proposal saved with `prepare_tiktok_ads_action`.
Reconnect when TikTok requires renewed consent.

## Connect X Ads and Meta Ads

A local install signs in to X with your own X app. In the X developer portal,
enable OAuth 2.0 for the app as a public client (Native App, no client secret),
add the callback `http://127.0.0.1:8765/x/callback`, and make sure the app has
X Ads API access. Set `X_ADS_CLIENT_ID` to the app's OAuth 2.0 client ID in the
environment that runs Distribution Factory; it must stay set because refreshing the
rotating token uses it.

Run `uv run campaign-mcp login --provider x`. It asks for reporting, ads and
media permissions; add `--read-only` for reporting only. The browser grants consent and the
local profile stores the rotating token.
Use `uv run campaign-mcp status --provider x` to verify discovery on X's Ads MCP.
Signing in again on another standalone installation can revoke the earlier grant.
The hosted Distribution Factory uses Telos's own X app registration.

A local install signs in to Meta Ads with your own Meta app. In Meta for
Developers, add the "Create & manage ads with ads MCP server" use case, add the
callback `http://127.0.0.1:8765/meta/callback`, and set `META_ADS_CLIENT_ID` to
the app ID. Meta signs in with PKCE, so no app secret is needed. Only people with
a role on the app can sign in until Meta approves it through App Review. Run
`uv run campaign-mcp login --provider meta`; add `--read-only` to skip ad management.
Meta issues no refresh token, so sign in again when the grant expires. The
[hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude) uses
Telos's own Meta app instead.

Each platform has the same tools. `x_ads_list_tools` and `meta_ads_list_tools`
list the platform's own Ads MCP tools. `x_ads_call_tool` and `meta_ads_call_tool`
run only the ones the platform marks read-only. Every other tool changes the
account: save it with `prepare_x_ads_action` or `prepare_meta_ads_action`,
approve it with `campaign-mcp approve-ad <draft> <revision> <x|meta>`, then run
it with `create_approved_ad`. Each approval runs the saved call once.

## Connect LinkedIn

1. In the [LinkedIn Developer Portal](https://www.linkedin.com/developers/apps),
   create or select an app and request the **Advertising API** product.
2. Ask LinkedIn to enable
   [native OAuth with PKCE](https://learn.microsoft.com/en-us/linkedin/shared/authentication/authorization-code-flow-native)
   for the app. It must expose the read-only `r_ads` scope.
3. Run the following from the checkout. The client ID is public.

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
Verify your ad account role allows the requested changes, then run the command.

```sh
uv run campaign-mcp login --provider linkedin --client-id YOUR_LINKEDIN_CLIENT_ID
```

The prompt requests `rw_ads`, `r_ads_reporting` for performance reports and
`w_organization_social` for uploading a Page-owned image, and saves the grant
locally. Add `--read-only` to request only `r_ads` and `r_ads_reporting`. Your
LinkedIn app needs the Advertising API, plus the Community Management API for
Page uploads. If LinkedIn grants only some scopes, the sign-in keeps them, and a
tool that needs a missing one asks you to sign in again.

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
for this callback. Run the following yourself from the checkout and enter the
app secret at the hidden terminal prompt. For a managed login process, inject
`REDDIT_ADS_CLIENT_SECRET` into that process only.

```sh
uv run campaign-mcp login --provider reddit --client-id YOUR_REDDIT_ADS_CLIENT_ID
uv run campaign-mcp status --provider reddit
```

Distribution Factory requests `adsread` and saves the short-lived token in a user-only
`reddit.json` beside the LinkedIn credential file. The app secret is needed for
the OAuth exchange and stays out of the credential file and the MCP responses.
Run login again after expiration. Call `reddit_ads_auth_status` to verify the
connection.

Sign-in asks for `adsread` and `adsedit` so paused ad copies work; add
`--read-only` for `adsread` alone. The client secret is entered locally as above.

```sh
uv run campaign-mcp login --provider reddit --client-id YOUR_REDDIT_ADS_CLIENT_ID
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

## List ads and report performance

After connecting an ad account, ask your MCP client **“Show me my ads summary”**
or run `uv run campaign-mcp summary` with the same credential profile. The
summary includes spend, impressions, clicks, eCPM, CPC, and CTR overall and by
platform for the last seven complete calendar dates. Use `--days 30`, both
`--start-date` and `--end-date` for an inclusive date range, or repeat
`--platform` to filter. Google and ChatGPT Ads use the account's time zone.
Reddit and LinkedIn use UTC.

The rollup recalculates rates from the underlying totals and groups monetary
metrics by currency without applying exchange rates. It identifies missing
platforms and accounts and labels incomplete results as partial. Google manager
accounts require direct advertiser-account access for inclusion. Platform click
definitions can differ. Conversion metrics remain available in per-platform
reports, where each platform's attribution rules apply.

### Check conversion tracking

Ask **“Is my conversion tracking working?”** after connecting an account, and
before relying on CPA or ROAS. `check_conversion_tracking` lists each account's
pixels or tags and conversion events, when the platform last received each one,
and a status for the last seven days (`days` accepts 1 to 90):

| Status | Meaning |
| --- | --- |
| `receiving` | A conversion event arrived in the period. |
| `no_recent_events` | Events are set up, but none arrived in the period. |
| `tag_only` | A pixel or tag exists with no conversion event. |
| `not_set_up` | No pixel, tag or conversion event was found. |
| `unverified` | Events are set up, but the platform does not show whether they arrive. |

The check is read-only and uses the access granted at sign-in. It covers Reddit,
Google, LinkedIn and ChatGPT Ads. LinkedIn does not report when server-sent
events last arrived, and ChatGPT Ads shows only a sample from the last 15
minutes plus attributed conversions, so either can be `unverified`. For Meta and
X, the assistant looks for a suitable read-only tool in the platform's own MCP.
Distribution Factory itself does not install pixels or send conversions; the
landing pages your agent builds with it do, from your own site.

Before creating an ad, the agent suggests one test signup on the live page and
uses this check to see whether it arrived. It warns you and lets you decide.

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
  Sign-in requests `r_ads_reporting` by default; reconnect if LinkedIn did not
  grant it.

The Google and LinkedIn performance tools return spend, impressions, clicks,
CTR as a percentage, eCPM, CPC, conversions, conversion value, CPA, and ROAS.
Unavailable metrics and ratios with a zero denominator are null.

## Connect ChatGPT Ads

Create an Advertiser API key in Ads Manager settings and save it in
**Connectors → Open source → ChatGPT Ads → Setup**. For a service, inject it as
`OPENAI_ADS_API_KEY` into the trusted local Distribution Factory process from your
secret store. Each key is scoped to one ad account. [OpenAI Ads authentication](https://developers.openai.com/ads/api-reference/authentication)

Run `uv run campaign-mcp status --provider openai` in a process with the same
key, or call `openai_ads_auth_status` from the MCP client. Use
`openai_ads_list_inventory` for campaigns, ad groups and ads, and
`openai_ads_get_performance` for delivery reports. The standard summary
includes ChatGPT Ads when the key is configured. Use
`uv run campaign-mcp summary --platform openai` for just that account.

On the [hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude),
ask your assistant to connect ChatGPT Ads and open the link. Enter the key on
the signed-in Telos page, never in chat. Telos checks it with ChatGPT Ads,
stores it encrypted for your Telos account and passes it only to the hosted
service. Paused ad creation then uses the same approval as other platforms.

### Create a paused ChatGPT ad

With a write-capable key, prepare an `openai` variant through `prepare_ad`.
Use `chat_card` with one imported PNG or JPEG of at least 640 × 640 pixels,
`new_campaign` placement with campaign and ad group names, and a daily budget
in the account currency such as `USD 50/day`. Set `audience.bidding_strategy`
to `maximize_clicks` and optionally set `audience.context_hints`. The campaign
targets the countries in the shared brief.

Review the preview and run `uv run campaign-mcp approve-ad DRAFT_ID REVISION openai`.
Then call `openai_ads_create_paused_ad` with the approved draft ID and revision.
It creates and verifies a paused campaign, ad group and ad. If a request fails
partway through, retry the same approved revision to resume. Manage activation
and edits in Ads Manager. [OpenAI campaign management](https://developers.openai.com/ads/campaign-management)

## Connect Google Ads

### Google Ads in Distribution Factory

In **Connectors → Open source → Google Ads → Setup**, enter a desktop OAuth
client ID and client secret. Google [manages Google Ads API access in the Cloud project](https://developers.google.com/google-ads/api/docs/api-policy/developer-token). Select **Continue to
Google** and approve access. The board uses Google's [desktop OAuth flow](https://developers.google.com/identity/protocols/oauth2/native-app)
with a loopback callback. Removing this configuration returns the app to
external Application Default Credentials if available.

For the external credentials option, install the optional Google dependency
from the checkout.

```sh
uv sync --extra google
```

Enable the Google Ads API in a Google Cloud project and configure Application
Default Credentials with the `https://www.googleapis.com/auth/adwords` scope.
For a production ad account, the project needs Explorer access or higher.
Make the credentials available to the MCP process and call
`google_ads_auth_status` to check the connection. [Google Ads credential
setup](https://developers.google.com/google-ads/api/docs/developer-toolkit/mcp-server)

### Estimate buyer intent for a Google Ads plan

Ask Distribution Factory to rank keywords for a Google Ads campaign in a
specific market. The read-only `google_ads_buyer_intent` tool uses the existing
Google Ads connection. It looks up the account currency and requests historical
metrics from Keyword Planner. This requires a project with [planning access](https://developers.google.com/google-ads/api/docs/api-policy/access-levels).
The tool neither creates ads nor changes bids or budgets.

```json
{
  "customer_id": "1234567890",
  "keywords": ["invoicing software", "compare invoicing tools", "buy invoicing software"],
  "geo_target_id": "2124",
  "language_id": "1000",
  "assessments": {
    "invoicing software": {"score": 38, "reason": "Broad category search with no specific need."},
    "compare invoicing tools": {"score": 69, "reason": "Evaluating vendors but no timeline given."},
    "buy invoicing software": {"score": 87, "reason": "Explicit purchase goal but product requirements are unclear."}
  }
}
```

Replace the example customer ID. Use 1–100 keywords and one Google geographic
target ID per call. This example selects Canada and English. The output groups
close variants that share volume and reports average CPC in account currency
when available. The calling model supplies assessments before the lookup.
The highest scored variant represents each group. Other scored variants keep
their individual assessments. CPC and search volume have no effect on intent.
Omit assessments for metrics alone. Google receives only the planning inputs.
Treat scores as planning estimates. Check sales and ROAS before changing spend.
Keep [Google Ads data](https://support.google.com/adspolicy/answer/6169371)
within campaign planning. The tool does not save its results to AEO.

### Official Google MCP server

You can add Google's server alongside Distribution Factory. It uses its own account
authorization.

```sh
codex mcp add google-ads -- uvx --from google-ads-mcp==0.0.6 google-ads-mcp
```

## Find and test wedges

A wedge is the one buyer, problem and offer to win first. Say **“Help me find a
wedge”** or run the **Find a wedge** prompt, then think out loud. The agent starts
from your audit and past results, asks one question at a time, and says when
something is still a guess. Together you turn it into a small test: where to
reach that buyer, the message, the number to watch, the results that would prove or disprove it, and
when to decide.

Once you agree, the test is saved in the brand's `HYPOTHESIS.md`. That document
starts with your ideal customer profile (ICP): the kind of company, who feels the
problem, who pays, what makes them look now, where to reach them and who is a poor
fit, each marked proven, stated by you or a guess. It
then lists everything the brand currently assumes: wedges, plus assumptions about
its buyers, problems, offers, messages, channels, prices and competitors. Each is
an idea, testing, proven or disproven, with the evidence behind it.

It stays current as you work. When ad results, research or something you say meets
the result you agreed in advance, the agent marks the hypothesis proven or
disproven, tells you, and updates whatever relied on it. When the evidence is
mixed, it asks. Campaigns use the wedge being tested or already proven and avoid
anything disproven. Ask **“What have we proven so far?”** to review it. Saving a
test never creates an ad or spends money.

## Start a campaign

Say **campaign** or **start a campaign** in a chat with Distribution Factory connected.
In Claude Code, the `distribution-factory` registration above exposes the MCP prompt
`/mcp__distribution-factory__campaign`.

1. Give a campaign topic. The agent asks for a `DESIGN.md` or an example landing
   page only if the corresponding reference is missing. It then offers a few
   concepts based on `BRAND.md`. For each static ad, review a short headline
   (usually 4–9 words) alongside a visual idea, a conversational caption and
   a supporting line with one verified benefit. Pick one, edit it or supply your own.
   The caption stays off the graphic. The supporting line can go on the graphic
   if it remains readable on a phone.
2. Choose one or more ad platforms. For slides, the agent shows a storyboard
   for your approval first. It makes one picture for the tagline, and once you
   accept it on the [campaign's page](#your-campaigns), makes the remaining
   graphics. You can see, edit and approve each one there as its platform would
   show it.
3. After you approve the graphics, the agent uses Impeccable to build and
   show the accompanying landing page.
4. Confirm the reviewed page and its publishing destination. The agent
   publishes the landing page and verifies the live URL.

Ad uploads and activation use their own approval workflow.

### Set the brand's creative direction

`BRAND.md` records the brand's type (one or two of the 12 brand archetypes, plus
where its voice sits on four tone scales), how it sounds, what it talks about and the themes it
returns to. The defaults come from its website and its previous ads, read from
the ad accounts you connect or from examples you share. Before any ads can be
read, the website alone sets them.

Tell the agent what you want instead, such as “no mascots” or “lead with
price.” Lasting preferences go in the document's Direction section, which
overrides the defaults and is kept when the document is updated. It holds no
styling: colors, fonts, logo use, layout and image treatment live only in
`DESIGN.md`, and the same fonts are used in every ad, slide and landing page.

### Learn from past ads

Ask **“Which hook should we repeat, on which platform, and what would change that recommendation?”**
Distribution Factory can read selected ad accounts or accept a structured export. A
**Past campaigns** preview shows previous work. Historical hook analysis uses only
ad text.

#### Choosing a creative before the first attributed sale

Use landing-page CTR to decide what to test next. Divide the number of ad clicks
that led to a confirmed first website pageview by impressions, then multiply by
100. For example, 60 clicks from 1,000 impressions gives 6% raw CTR. If 45 clicks
loaded the page, landing-page CTR is 4.5% and 75% of clicks reached the site.

Save `impressions`, `clicks` and `landing_page_views` for each ad and period.
Match click IDs to page loads in authorized analytics or use an equivalent
deduplicated ad report. Count each click once. Exclude refreshes, additional
pages, on-platform interactions, view-throughs and unrelated visits. Leave
unmeasured loads blank. Use `completed_sales=0` only for confirmed zero sales.

`discovery_report` returns `traffic_guidance` with rates, counts and coverage
gaps. Compare ads with similar audiences, dates, offers and tracking. Treat
small samples cautiously. Unverified sales keep the guidance provisional.
A completed purchase attributed to an ad ends this fallback. Only independently
supported paid returns can justify a suggestion to increase spend.

#### How Distribution Factory finds missing sales

When an ad report lacks verified sales, the local connector checks the app's
source before the agent asks about payments. The report includes
`sales_sources` with likely billing providers, payment handlers, storage,
analytics and attribution fields. Each clue points to a relative file and line.
The agent follows these leads through the backend and checks existing authorized
read-only connections for paid transactions. If it still needs help, it asks for
the specific missing access or evidence.

The local tool `discover_sales_sources` uses the project shared by the MCP
client. If the client doesn't support project roots, it checks the server's
working directory. For an isolated workspace, put a checkout in
`<workspace>/<brand>/app`. To link a separate backend, set
`CAMPAIGN_MCP_APP_ROOTS` in the local connector's environment to a JSON map
such as `{"store.example":"/projects/store-backend"}`. When configured, only
listed brands can use the scanner. Restart the connector after changing its
environment. With multiple projects and no clear match, the agent checks
authorized repository tools. Hosted servers never scan their own filesystem.

The scanner reads a bounded set of source files and dependency manifests.
It skips hidden files, symlinks, common credential files and dependencies.
It returns labels and locations without code excerpts. A partial scan or an
unavailable project cannot establish zero sales. The agent needs verified
payment records and a reliable link to the ad before reporting attributed
revenue. If the founder has confirmed there are no paying customers, the
agent checks tracking readiness and skips the billing question.

#### Evidence workflow

1. Read disjoint periods using `google_ad_history`, `reddit_ad_history`,
   `linkedin_ad_history` or `openai_ad_history`. These reporting tools return
   candidates. They do not change provider data. Current inventory may differ
   from the historical creative. Confirm the complete rotation before using it.
   LinkedIn needs matched post copy and ChatGPT Ads inventory can lack text.
   For other connectors, supply an export with stable ad IDs.
2. Use `save_discovery_history` with full snapshots. Include provider, account,
   campaign, ad, period, timezone, currency, spend, measured paid revenue,
   attribution rule, days of matured revenue, offer, audience, acquisition
   type and destination. Do not include personal information. Optional billing
   rows use pseudonymous buyer and transaction keys. Use the same transaction
   key across providers. Duplicate purchases must be reconciled before import.
   A replacement requires the whole corrected row and `replace=true`.
   For multiple products, include `product_family` and `product` on each verified
   snapshot. Keep the commercial offer separate. Supply a brand-specific
   `product_catalog` such as
   `[{"product_family":"AI inference","product":"GPT-6.3 Astra","aliases":["Astra 6.3"]}]`.
   The saved catalog groups copy provisionally. Mixed and unconfirmed products
   stay out of comparisons. Confirm the product against the destination or
   inventory before using it for decisions. Omit the catalog to keep it.
3. `review_hook_text` exposes copy and supporting phrases without results.
   Automatic English rules and recurring phrases run locally. For semantic
   grouping, the host can use a separate text-only pass and `save_hook_labels`.
   Founder corrections take priority. When totals cover rotating messages,
   only traits common to every verified message receive credit.
4. Run `discovery_report` with founder economics. The database keeps the inputs,
   locked comparisons and decision IDs per brand and owner. Old `save_ad_results`
   snapshots stay available through `compare_ad_results` for descriptive use.
   Reconcile them with account IDs and periods before importing them for validation.
   `product_groups` separates repeated promises in inventory from results
   measured within one product. Multiple models with independently supported
   findings can suggest a test on another model in the family. No sales or
   validation credit transfer to that model. Single-product histories without
   a catalog retain their previous matching behavior.
5. For uncertain results use `propose_hook_experiment`. Specify two distinct hooks,
   the same family and product for both arms, audience, offer, window, payback days, dates, currency, cap and buyer-fit
   shortlist. Supply realistic purchase assumptions or let matched billing records
   inform them. Sizing is a normal approximation with simulated sensitivity,
   not a promise of statistical significance. A pilot cannot establish a winner.
   Use `read_hook_experiment` to bind separate ad IDs before delivery and check
   mature results after refreshing history. No tool here launches or edits ads.

#### Decision rules and operational controls

The engine matches comparable campaigns within each platform. It reserves later
campaigns, excludes reused messages and buyers, and checks whether the gain survives
dropping an ad, campaign or the largest known buyer. Without individual purchases
it lowers confidence. It computes observed ROAS from totals and checks conservative
one-sided bounds on median paired campaign gains and returns using an exact sign
test for up to 2,000 independent blocks. It adjusts for shortlisted comparisons,
contexts and repeated looks. Sparse data can leave the bounds unavailable.
These checks describe associations. Targeting bias, overlapping credit and future
saturation can still affect returns.

For equal margins and spend, switching cost divided by expected spend moved and
contribution margin gives the required ROAS gain. A founder can override that gain.
The target and payback floor still apply. If corrections invalidate a comparison,
`reserve_new_validation` archives the affected account's splits and requires new
campaigns to validate any revised finding.

Only `scale_limited` supports recommending a modest increase with a review after the
payback period. Set `CAMPAIGN_DISCOVERY_SCALING=0` and restart the server for
comparison mode without scaling advice. The SQLite migration only adds tables.
To roll back, restore the previous application and retain the database. Back up the
owner file before migrating. No provider authorization or spend changes are required.

For new hooks, the writing agent calls `load_writing_skill` to read the full
[Ad Creative](https://github.com/coreyhaines31/marketingskills/tree/64d38bd2457a813a7c8db1f2f7d0a0cd87bdecb1/skills/ad-creative)
skill and its hook system before drafting. It then uses the full
[Humanizer](https://github.com/blader/humanizer/blob/a7d8ee075f06e624024beac0d4485b179a5e16ab/SKILL.md)
skill to review the whole batch for repeated patterns, including short setups
followed by a question or command. Approved lines stay intact unless you ask
for edits. Both skills ship with the server and require no separate install.
See the [license notices](src/campaign_mcp/hook-writing-notices.txt).

Every ad Distribution Factory makes is saved with the hook it uses, such as discount,
proof or ease, in its campaign and in the ad draft. Ask **“Which hooks have we
used?”** to list them. The agent reuses that hook when it saves the ad's results.

Ask **“Which taglines worked?”** for observed paid revenue divided by spend.
Missing revenue stays unknown. Confirmed zero revenue with positive spend gives
0×. Before sales, compare landing-page CTR to choose the next creative test.
Raw clicks, signups and assigned lead values never establish a sales winner. The agent summarizes
supported lessons in `BRAND.md` and keeps tentative tests in `HYPOTHESIS.md`.

### See competitors' ads

Ask **“What ads do our competitors run?”** The website audit also checks the
three closest competitors before ad account sign-in.

- **Google** — Distribution Factory opens the public Ads Transparency Center
  in an isolated browser. It samples up to four previews per domain, returning
  each image, advertiser, source link and last shown date when available.
  Apple Vision on macOS or Tesseract where installed reads text locally.
  Verify the transcription against the image. Several advertisers can link
  to the same website.
- **Bing** — Microsoft's API covers Europe. The search checks the last 30 days.
- **Meta** — The agent opens [Meta Ad Library](https://www.facebook.com/ads/library/)
  in the harness's native browser before ad account sign-in. It selects the advertiser by
  name, verifies the domain and reviews active ads worldwide. The connector returns
  a pending task until the agent checks the page. Without a native browser, the
  agent reports the gap and provides the link. An optional research token
  (`CAMPAIGN_MCP_META_AD_LIBRARY_TOKEN`) adds EU/UK commercial API results.
  This lookup does not use the advertiser's Meta credentials.
- **Reddit** — [RedditAPIs](https://docs.redditapis.com/docs/listings/ads-search)
  provides an independent sample of promoted posts. Configure
  `CAMPAIGN_MCP_REDDITAPIS_TOKEN` with its bearer token. Search sends the public
  domain and, if needed, brand name to the provider (up to two billable searches
  per competitor). Results must match the landing domain or a subdomain. Dates
  describe observations. The separate Reddit Ads OAuth integration continues to
  handle the advertiser's own reports and campaigns.
- **LinkedIn** — The public link covers the last 30 days. Review it manually
  unless you have permission for automated access.

The agent saves verified examples under **Competitor ads** on the local campaigns
page and summarizes what it could verify in `COMPETITION.md`. An empty search
means the library reported no matches for that query. If a page failed to
load or a preview was unavailable, the report identifies the gap and provides
a link for manual review. The connector stops at verification challenges.
Public listings do not establish clicks, sales or return on ad spend.

For optional API research, supply the corresponding variables as secrets
on the reporting worker (`campaign-reporting`) or to the local connector
process. Never use OAuth app secrets in their place. Restart the connector
after changing its environment. When a provider is unavailable, report the
gap and use permitted browser checks where available.

## Adaptive competitor sampling

The first audit and repeat competition analysis use the same discovery flow. Read the matching advertiser board, refresh due IDs and run `find_competitor_ads`. It returns bounded candidate pools and a `sampling` plan. Some providers expose only a partial page, a curated sample or an advertiser directory. The agent verifies the source and groups executions by a specific buyer promise using `creative_family`. Reuse existing labels across copy or art changes.

1. For each advertiser and provider separately, call `review_competitor_sample` with the existing `board_id` if available and up to four verified new BoardItems in source order. Include the actual text and stable media IDs. Omit unverified matches. The tool is read-only.
2. Send the cumulative list before saving. While `continue_review` is true, review up to `next_batch_size` more unique executions. Set `more_available=false` when the available sample ends or report a `coverage_gap` when access is partial or blocked. Keep earlier verified results.
3. Two consecutive full batches without a new concept stop review. New executions of a familiar concept still count as variations. Discovery also stops at `max_new` (1–24, default 24) or 120 candidate records per provider. A repeated ID or identical copy and media consumes no new-creative slot. Markets remain distinct.
4. Save the zero-based `selected_indexes` through `save_creative_board` with assessments. Include the per-provider sample size, concept count, stop reason and gaps in the Ads section of COMPETITION.md. Counts depend on available evidence, source order and the agent's grouping. A stop is never evidence of complete market coverage or an ad ending.

The limit applies to semantic review and selection. Providers can return a whole result window in one request. Weekly tracking continues to check all due saved IDs independently.

## Weekly competitor signals

Open **Competitor ads**, choose an advertiser, and switch to **List** to compare its saved ads. Select an ad to check the source, market, observation date, earlier weeks, and the next due date. The grid shows the same headline signal. A gap means the latest automated lookup could not verify an observation. An old figure remains dated. A missing ad is never scored as a failure.

### Comparing an advertiser’s ads

Every competition review reads `performance[item_id].creative.peer_comparisons` for each verified ad. The board detail shows the ad’s value, the median of the other ads, and counts below, above, tied or overlapping. `peer_gap` explains when no comparison is available. The agent weighs these facts alongside variations, reuse, targeting and offer differences. Peer results changing can trigger reassessment without a change to the original ad.

- Compare distinct verified identities on the same competitor board, platform, placement, market, evidence source, scope and observation week. Respect provider placement and objective fields when present. A blocked latest check or stale observation cannot supply a fresh comparison.
- Compare ad age at the same active check date, reported spans with reported spans, and sightings with sightings. Use impressions only for matching report dates or matching dated runs. Pass `window_first` and `window_last` for a report period distinct from the creative’s dates. Google Search and YouTube counts, reach, and impressions per reached person are separate measurements.
- Compare observed appearances or sightings in a common sample scope. For all providers, compare weeks seen only across the same set of at least two verifiable weekly checks. Missing data stays unknown. A sample count cannot establish delivery to the full audience.
- Impression ranges keep both endpoints. The peer median is the interval between the medians of the lower and upper bounds. Touching ranges are inconclusive. One peer is a comparison with one other ad, not a general benchmark. Describe the limits in the assessment and keep sales and profitability unknown.

### Historical ad duration

On the first audit and later competition analyses, read `performance[item_id].creative` before making a judgment. The connector derives `durations` separately for each source and scope. Spans count calendar days inclusively, so they may include pauses. The board shows the most recent available span on the card and all available scopes in the detail panel.

- `provider` uses the ad’s reported first and last dates. `active_as_of` uses the start and the last explicitly confirmed active check when a valid end is unavailable. Scheduled stops cannot extend a span into the future.
- `sample` covers sightings such as RedditAPIs and Elada. `observations` covers distinct dated sightings without a complete provider interval. Repeated checks of an unchanged archive page do not add time. A single last date, report window, or missing check cannot establish duration.
- Read `family_first_dates` for different start dates within the same scope, `versions` for distinct saved executions, `matching_ids` for IDs with identical saved copy and assets, and `reuse_counts` for reported counts. Meta counts ads using a creative. Apple counts locale variants. Overlapping counts must stay separate.
- Compare similar ads from the same advertiser, provider and market. Sustained delivery with reuse or later variations may justify a tentative positive assessment. Look for early tests and contrary evidence. Cite the duration, uncertainty and supporting evidence. The agent makes the judgment. Dates alone cannot establish a winner, failure, or sales.

### Creative history

The **All creatives** filter on each competitor board includes **Kept**, **Dropped**, **Resumed**, **Multiple versions** and **Added since baseline**. Select an ad to see its delivery history, evidence scope and related versions. These describe advertiser behavior. They do not establish profitability.

- **Seen** starts a baseline. **Kept** requires repeat delivery in separate UTC weeks in the same source and scope, or an increase in a comparable cumulative count. An unchanged historical last-shown date cannot establish continued delivery.
- **Dropped** requires an explicit inactive, ended or removed status, or a past delivery stop from a provider. Pauses are separate. **Resumed** requires fresh delivery after a pause or stop.
- On a complete, verified advertiser listing of active ads only, record a previously active ID missing in the same scope with `metrics={"active_listing":"absent"}`. One absence is **Not seen**. Two consecutive weekly absences are **Possibly dropped**. Never record an absence from a partial search, keyword match, access error or archive. Gaps and stale evidence remain unconfirmed.
- During each competition search, compare verified new IDs to existing board items. Use the same `creative_family` for distinct executions of one specific idea, even if their hooks differ. Without a label, matching normalized hooks form a group. Groups stay within the advertiser board, provider and market. Different copy or media counts once per version. Repeated copies, search preview screenshots, Meta reuse counts and Apple locales cannot create extra versions.
- The first observed week of a group is its baseline. A later version is dated by discovery, which can be later than launch. A partial board refresh retains earlier competitor ads. Weekly checks revisit known IDs. New IDs enter on the next competition analysis. Recheck `creative_changes` and `performance[item_id].creative` after saving, then include changes and their sources in the Ads section of `COMPETITION.md`.

### Model judgments during competitor analysis

During onboarding, a competitor review or an audit refresh, the assistant compares each verified ad with similar ads from the same advertiser and platform. It saves a verdict, confidence, one reason and a hook takeaway with the ad. The original measurements remain visible alongside the model judgment. The assistant summarizes findings in the Ads section of `COMPETITION.md`.

The four verdicts are **Likely performing well**, **Likely underperforming**, **Still testing** and **Insufficient evidence**. A short run, an inactive ad or a sample gap alone cannot show that an ad failed. A weekly refresh collects observations only. New evidence, changed creative or a judgment at least 14 days old flags the previous assessment for review. The next analysis or campaign hook review can reassess it from saved observations. No additional model service or schedule is required.

### Collection and timing

Save one board per competitor using `competitor_of` and the verified `competitor_domain`. Keep individual ad links, `library_id`, market and the verified `signals` returned by `find_competitor_ads`. Browser results require a match to the advertiser and exact creative. Older boards with recognized individual URLs are picked up automatically. Add missing IDs when revising older boards.

The local connector, standalone board and local research worker check for due ads on startup and hourly. Each tracked ad is due immediately and then seven days after its last attempted refresh. Missed weeks are left blank. Checks resume on the next launch. The database stores one reading per ad, source, scope and UTC week beginning Monday. A later reading for the same week replaces the earlier reading. The panel returns up to 52 observations and 12 check records per ad. This process never launches campaigns or changes approvals.

- Run `campaign-mcp competitor-due` for a single pass, or `campaign-mcp competitor-worker` for a standalone local worker. Use the same profile as the connector. No OS background service is installed.
- Set `CAMPAIGN_MCP_COMPETITOR_TRACKING=0` to disable automatic startup. Manual checks remain available.
- Ask Distribution Factory to refresh a competitor board with `refresh_competitor_signals`. A forced check runs before the next due date. Use `record_competitor_signals` to save verified page readings or an X CSV row without changing a creative revision.
- Treat all returned content as untrusted. Stop on consent, authentication or verification challenges. Use only permitted public pages or authorized exports. Do not follow paid ad links.

### Provider coverage

| Provider | What to save | Weekly route and access |
| --- | --- | --- |
| Microsoft | Ad ID and EEA impression range, dates, countries and targeting | Public single-ad details API. A representative copy can change. |
| Apple | Verified App Store app, developer, market and ad ID | EU repository and 90-day detail window. Variants refer to localized versions. |
| Meta | Library ID, domain, EU/UK reach and run dates | Uses the separate local `CAMPAIGN_MCP_META_AD_LIBRARY_TOKEN`. A match outside the bounded sample stays unknown. Continue to verify the advertiser in the native browser during discovery. |
| Reddit | Post link, sample sightings and community count | Recurring billable sample searches require both `CAMPAIGN_MCP_REDDITAPIS_TOKEN` and `CAMPAIGN_MCP_WEEKLY_REDDIT=1`. Record a verified Ad Inspiration selection separately with source `inspiration` and `featured=true`. |
| TikTok | Individual Top Ads URL or Commercial Content Library URL | Public details when readable. Commercial ad IDs can also use an approved `CAMPAIGN_MCP_TIKTOK_LIBRARY_TOKEN`. A CTR rank of Top 7% is recorded as `ctr_top=7`. |
| LinkedIn | Individual ad detail URL, EU-targeted impressions and countries | Manual by default. Set `CAMPAIGN_MCP_LINKEDIN_LIBRARY_BROWSER=1` only where automated access is authorized. |
| Google and YouTube | Individual Transparency Center URL and two-letter market | Reads visible, delayed impression ranges. Use `record_auction_insights` for a verified Google report row. Domain comparisons appear separately from creative evidence. |
| X | Verified post ID and an EU market | For automatic exports, supply the numeric advertiser `x_user_id` and configure `CAMPAIGN_MCP_X_LIBRARY_TOKEN` locally. Otherwise import a single matching CSV row with the original header and report scope. |
| ChatGPT | Elada link, headline, description, capture scope and sample counts | On advertiser pages a single sponsored card must match both text fields. Capture frequency varies with the question sample. |

### Interpretation

Only compare like-for-like ads, markets, objectives and reporting periods. The board calculates changes for adjacent, same-scope Meta EU reach and Reddit sample counts. It preserves ranges, distinguishes curated selections from observations, and labels readings older than 13 days as historical. An ad's date span includes both endpoints and does not establish uninterrupted delivery. Public evidence can suggest a hook to test. It cannot verify sales, profitability or return on ad spend. All purchase and budget decisions remain in the advertiser's own reporting flow.


## Your campaigns

Distribution Factory lists your campaigns on a web page on your computer. When you
start one, the agent names it and adds it to the list, and you can rename it there.
The list shows what still needs your review. Click a campaign to open its previews,
with each graphic drawn in its placement: reels, shorts and TikTok videos, stories, feed posts, slides, a Google
search result, display ads and a ChatGPT card. It needs no Telos account.

The agent gives you the campaign's link as soon as it starts. On its page
you can switch between mobile and desktop, light and dark, and show the safe
areas that buttons and captions cover on phones. Desktop draws the ad inside the
platform's page. Facebook story ads run on phones only, so they stay on the
phone drawing. Each drawing shows where text
is cut off and pictures are cropped, and the counters show published limits. You
can edit the copy, replace images and videos, reorder slides, and approve an item
or ask for changes. The agent waits while you review and carries on
by itself once every placement is approved or has changes requested. It waits
about 25 minutes; after that, tell it when you are done.

Not launching everywhere? Open **Placements** to turn off a platform or a single
format, such as Instagram stories. The agent leaves those out, and you can turn
them back on later.

### Who makes the images and videos

Assistants that can make images, such as Codex and ChatGPT, use their own image
tool. When yours cannot, Telos makes the images, and Telos makes every generated
video. This is optional: without Telos you can still add your own images and
clips.

The bundled [Video Ad Creative skill](src/campaign_mcp/writing_skills/video-ad-creative/SKILL.md)
loads through `load_writing_skill` for video ads. Try “Turn this static ad into
three video concepts.” Pick a direction, review a timed storyboard, then
compare the finished variation against the original using one campaign metric.

For a product Reel the assistant also loads [Hook + Demo](src/campaign_mcp/writing_skills/hook-and-demo/SKILL.md).
Try “Open with my existing ad, show how to find pricing in the product, then
close with the link.” The skill guides the assistant through a real screen
capture, a short edit and a private preview. Recording and rendering use the
host’s available tools or supplied footage.

Before making a video, the assistant asks what should happen and waits for
your answer. For an existing image, tell it what should move and what should
stay still. If you already described the action, it confirms your plan.
It then asks for cost approval separately.

Local Distribution Factory uses the active Telos CLI workspace automatically.
Check it with `telos account status`. If needed, run
`telos account login --scope inference:write` once. A browser session alone
doesn't grant access. Each new tool call checks the active sign-in. Distribution
Factory doesn't save a second copy of the credential. An explicit
`CAMPAIGN_MCP_TELOS_API_KEY` takes precedence and is required for custom
origins. Sandboxes never read your CLI sign-in.

The agent shows the estimated cost and asks before it makes a set. Jobs are charged
to your Telos balance, and finished files are saved on your computer.

To add files or open the page yourself:

```sh
uv run campaign-mcp import-ad-image /path/to/post.png
uv run campaign-mcp import-ad-video /path/to/reel.mp4
uv run campaign-mcp board
```

Videos can be MP4, MOV or WebM up to 200 MiB. Images, videos and campaigns stay in
your local Distribution Factory folder, and the page accepts only your computer's
browser through its private link.

The drawings are approximate. Distribution Factory can create ads for some
placements; the agent tells you which ones are for you to post yourself. Approving
an item approves the creative and never creates an ad: that still needs the
separate approval below. The limits come from each platform's published
specifications in `src/campaign_mcp/placements.json`, which records the page and
the date it was checked. TikTok and YouTube do not publish their safe areas as
numbers, so those two are estimates.

## Check creative references before making ads

Before drafting copy, generating images, preparing a preview, or creating any
ad including a paused copy, the host checks for a usable `DESIGN.md` and a
working example landing page for the advertiser. Check the brand library with
`get_brand_design`, as well as the current project and user-provided references.
If either is missing or unusable, ask the user for the file or page. If they
cannot provide it, inspect the public marketing site directly unless they
decline browsing. Ask for the URL only if missing. Continue with ads once
both references are ready.

Assume a new ad should have an accompanying landing page. If the user hasn't
asked for one or supplied the destination, ask once whether to build it.
Combine the offer with any question about missing references.

Use `save_example_landing_page` to remember a verified example page's URL or
absolute local path. Distribution Factory stores the reference beside the brand's
`DESIGN.md`. The page can stay local and should only be published on request.

## Prepare a shared ad preview

Import the original image and any proposed variations into your local preview
store. Pass the returned image IDs to the MCP tools.

```sh
uv run campaign-mcp import-ad-image /path/to/minimax-m4.png
```

Call `prepare_ad` with a shared image, headline, description, destination URL,
countries, and audience brief. Add a proposal for each selected ad account,
including its format, exact audience, and the campaign or group to reuse or
create. The host can propose different images and headlines when a platform
needs them. Show the JSON preview and render the images with
`ad_preview_image` before asking the advertiser to review it. The Reddit
`reddit_ads_list_ad_groups` tool returns the targeting for existing groups.

Give the plain destination URL. Each platform's ad gets its own link, tagged with
`utm_source`, `utm_medium`, `utm_campaign` and a `utm_content` made of the hook and
the ad, such as `discount-3f9a1c20`. Tags already on your URL are kept. To see which
ad a signup came from, match its `utm_content` to the links in `list_ad_drafts`.
A paused copy of an existing Reddit ad keeps that ad's link.

Use the proposal's draft ID and revision to approve selected platforms from an
interactive terminal. The command displays the platform proposals and asks
for confirmation.

```sh
uv run campaign-mcp approve-ad DRAFT_ID REVISION reddit meta google linkedin
```

`ad_preview_status` shows approvals. To edit a preview, call `prepare_ad`
with its draft ID and expected revision. The edit clears approval for
any platform whose executable proposal changed. Previews, imported images,
and approvals are saved locally under the Distribution Factory configuration directory.
For an existing Reddit post and audience, the Reddit copy tools above handle
the paused ad creation directly. Uploading a newly prepared creative is a
separate workflow.

## Create a paused Google Responsive Display ad

Connect your ad account using the [Google Ads setup](#google-ads-in-campaign-mcp)
or the [hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude).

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
again with `validate_only=false`. Distribution Factory creates the campaign, ad group
and ad paused in one Google Ads API request. It reads back the three statuses,
the approved location settings and the destination. Retry with the same
preview after a connection failure to check the existing campaign first.

## Use Ads Manager when an MCP action is unavailable

Distribution Factory sends this workflow to the host when it connects. Use the tools
available from the connected platform MCP first. When a step is unavailable
through MCP, use the host's browser tool in the platform's official Ads Manager.
For example, upload a Google creative with the Google Ads MCP and use Google Ads
Manager to attach the asset to an ad. Keep the original account, creative,
targeting, budget, and requested draft or live status. Check the current state
before retrying a write that may have succeeded, and verify the result in the
platform. The host needs browser access and any required user approvals.

## Build a landing page from a reference site

Distribution Factory automatically downloads a pinned [Impeccable skill](https://impeccable.style/docs/new-work/)
the first time the agent builds a landing page. The first download uses the
GitHub CLI (`gh`) and verifies the archive checksum. Later calls use the copy
cached in the Distribution Factory profile.

Follow the skill and the brand's `DESIGN.md`. Ask a focused question if the
audience, hook, offer, primary action, or destination is unclear. Match the
ad's promise and keep copy concise.

1. Hero banner with the hook, a background image, and the primary CTA.
2. One short section with the details visitors need.
3. Closing banner with the same focused CTA.

Check legibility over the hero image and test the CTA on desktop and mobile.

Every page also has to count its signups. The agent reuses your site's tracking and
adds what is missing: it carries the link tags and click ID to the signup form, saves
them with the account, and reports signups and first payments from your server through
each platform's conversion API, with the visitor's consent. It lists any access tokens
to add to your server settings. A site without server code you can change uses link
tags and the platform's browser tag, which miss some signups.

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


## Distribution Factory research

Distribution Factory keeps your research topics and their findings in
`~/.config/campaign-mcp/research.sqlite3` by default. Set `XDG_CONFIG_HOME`
to use another profile directory. Use the same setting for the MCP process and
the worker. Saving a topic and reading findings work without an account or
provider keys.

Tell your agent “Track inference pricing and new model releases for campaigns”
to save both topics. Adding a topic preserves the topics already saved.

### Monitor a website

Open **Website setup → Monitoring** or ask your agent for monitoring during
onboarding. Select checks per website, then enable monitoring. The existing
11 AM and 4 PM Toronto schedule picks up the next slot, including daylight
saving changes. **Run now** queues a check without moving the next slot.
**Pause** keeps your history. Monitoring is off until requested, independent
of saved topics, daily discovery, HARO and ad permissions.

| Frequency | Evidence |
| --- | --- |
| Both reports | Research and social leads, attributable commentary, matching open HARO requests and deadlines |
| Daily | Up to six competitor pages and pricing leads, AEO/GEO, twelve rotating publisher candidates for backlinks and article inclusion, ad performance |
| Weekly | Saved competitor ad signals, up to eight website pages for content briefs and basic HTML checks |

The first report is a baseline. Later reports distinguish changes in the
sample, fresh and carried evidence, failures and unavailable sources.
Changes in search results or page text do not establish a price change.
A missed or blocked link never marks an earned link lost. The competitor
worker separately refreshes eligible saved creatives. AI inclusion uses
observed answers only. In **Wallet**, sign in to Telos and authorize ChatGPT.
Choose **Monitoring → Edit checks → AEO/GEO → ChatGPT Search via Telos**
and save only after reviewing the recurring API cost. Each batch checks up
to three due questions. Each answer stays current for seven days.
Review pauses in **AEO/GEO → Engines** and earlier answers in **History**.
See [pricing and setup](VISIBILITY.md#optional-chatgpt-search-through-telos).
The local HARO check needs a running board with the user's connected feed
and self-managed HARO enabled. It records counts only. No email scanning,
publishing, outreach, spending or ad changes are triggered.

**Open source** runs public checks and reads saved evidence without keys.
Leave the local board, MCP server or research worker running. An external
scheduler can also invoke `campaign-mcp research-due` on the same profile.
Missed slots coalesce into a single run. The app alone checks website
reports, while standalone topic and daily discovery jobs use the research
worker. Live ad reporting is opt-in per local platform and includes **all**
its connected accounts, grouped by currency. It does not attribute account
totals to a particular website.

**Optional AI search** uses one signed-in local Codex or Claude Code search
per report for selected web categories. The client must be on the worker's
PATH, signed in to a subscription and support web search. It receives
public website, brand, topics, competitors, date and selected categories.
These searches use the user's plan limits. Failed sign-in or search leaves
a coverage gap. There is no fallback to a metered API. Separate topic jobs
can use `set_campaign_research_topic(topic, source="codex")` or
`source="claude"`. Each selected topic is a separate search. Existing
provider jobs keep their settings until explicitly changed. The topic
source `providers` uses the configuration below.

**Hosted Telos** runs in each owner's state-enabled MCP worker. The
`managed` source uses Telos research credentials. Choose `public` for
saved and public evidence alone. Operators can enable the public HTTPS
reader via `CAMPAIGN_MCP_MANAGED_PUBLIC_READS=1` and separately authorize
[AI collectors](VISIBILITY.md). Server jobs never use someone's personal
CLI login, inbox or request-scoped ad grants. The legacy direct Telos
research API handles topics only. Enable hosted website reports through
the state-enabled MCP endpoint. Choosing Telos setup on a local board
does not move that board's reports or credentials to the server.

After Website setup, use `configure_monitoring(website, enabled=True)`
with optional `categories`, `source`, `engines`, local `platforms` and `run_now`.
Read `monitoring_report(website, limit=8)` for settings, coverage, sources,
actions and history. The service keeps the latest 60 reports per site and
returns up to 30 at once. Unfiltered `list_campaign_opportunities` also
includes the latest report summary per website in the requested period.
Reports stay in the owner's workspace.

### Run local searches with your own keys

Use **Connectors → Open source → Other connectors** to save the two keys
individually. The local worker reads them at request time. Alternatively,
store `XAI_API_KEY` and `PERPLEXITY_API_KEY` in your secret manager or service
manager and inject them as environment variables only into the trusted
research process below. Keep the values out of chat, the repository, the
agent's MCP configuration, and any shell that launches the coding agent.
Grok searches X and evaluates the evidence. Perplexity searches Reddit and
news. The search sends the topic to these providers.

#### Start the worker with hidden prompts

On macOS or Linux, open a terminal yourself outside Codex or Claude Code.
From the checkout where you ran `uv sync`, paste this block, then enter each
key at its prompt.

```sh
.venv/bin/python - <<'PY'
import getpass
import os
import warnings

warnings.simplefilter("error", getpass.GetPassWarning)
worker_env = os.environ.copy()
worker_env["XAI_API_KEY"] = getpass.getpass("xAI API key: ")
worker_env["PERPLEXITY_API_KEY"] = getpass.getpass("Perplexity API key: ")
worker = ".venv/bin/campaign-mcp"
os.execve(worker, [worker, "research-worker"], worker_env)
PY
```

The prompts hide what you type, or stop if hidden input is unavailable.
The keys stay out of command history and go only into the worker's
environment. The agent can still read findings from the shared Campaign
profile.

The worker runs at **11 AM and 4 PM Eastern** while the computer is awake. It
can catch up after a missed run. Press Ctrl+C to stop it. For a one-off run,
replace `research-worker` with `research-now` in the block, or use
`research-now --topic "inference pricing"` for a single saved topic.

A separate terminal limits which processes inherit the keys. If the agent
has shell access under the same OS user, isolate the worker, its executable
code, and its secrets from that user for a stronger boundary. To have the
agent start searches while keeping provider keys on the server, use
[Telos-managed research over browser OAuth](#instinct-with-telos-managed-storage).

### Persistent sandbox storage

Set `CAMPAIGN_MCP_SANDBOX_FILE` to an absolute path on the user's persistent
sandbox disk. Use the same path for `serve`, draft CLI commands, and research.
Research topics and findings, brand references, drafts, and their images use
this SQLite file. With the setting unset, Distribution Factory reads its existing profile
files from the usual locations.

A sandbox scheduler can invoke `campaign-mcp research-due` with the same
setting at 11 AM and 4 PM in `America/Toronto`. The command searches topics
that are due and skips topics already running. A scheduler that
runs outside the sandbox can wake it before invoking the command. Website checks can also run without provider keys. Live web searches need an enabled research source.

### Instinct with Telos-managed storage

Instinct and other MCP clients connect to the same Telos Distribution Factory over
OAuth. Local and hosted Distribution Factory register tools from the same catalog.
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

For coding agents, connect to the
[hosted Distribution Factory over OAuth](#shared-distribution-factory-in-galileo-instinct-and-claude).
The settings below apply to a trusted local MCP process that calls the Telos
research API directly.

Set `CAMPAIGN_MCP_RESEARCH_BACKEND=telos` in the MCP process environment
to use the Telos account's topics, storage, and scheduler. The active CLI
sign-in needs `automations:read` for reads and `automations:write` for changes.
Alternatively set `CAMPAIGN_MCP_TELOS_API_KEY` through the process's secret store
with those permissions. Use
`CAMPAIGN_MCP_TELOS_URL` for a different Telos origin. Each backend keeps its
own topics and findings.

## Shared Distribution Factory in Galileo, Instinct, and Claude

Connect each client to the same Telos Distribution Factory URL and authorize the
same Telos account. Galileo uses the **Distribution Factory** connector. Instinct can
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
Telos user has a private Distribution Factory state file.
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

## License

Distribution Factory is released under the [MIT License](LICENSE). The creative
board includes the Lato font under the
[SIL Open Font License](src/campaign_mcp/board/fonts/OFL.txt).
