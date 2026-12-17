# Distribution Factory

Use Distribution Factory with Codex or Claude Code to research competitors, plan campaigns and preview ads. Once a campaign runs, you can ask how it performed. You can also check which brands AI recommends when buyers compare products like yours.

[Install the open-source MCP server](#install-locally) on your computer. Codex and Claude Code run it locally over stdio. Your brand files and drafts stay local. You don't need a Telos account.

When you're ready to [connect ad accounts](#two-ways-to-connect-ad-accounts), use your own developer apps or sign in through Telos for free. Telos handles the developer apps and keys for you, except for ChatGPT Ads, which requires your own API key.

## Local app

After installation, run `uv run campaign-mcp board`. In **Website setup**, enter your brand's public name, topics and competitors. Use the site picker to switch websites. If you change a research profile, the app starts a new series of visibility measurements so you can still review the earlier results separately.

The sidebar opens the same local reports your agent uses.

- **AEO/GEO** shows which questions you've checked, which engines answered and what they cited. When you record an answer, its external citations appear in **Backlinks**. Results from local models stay separate. Use **Monitoring** to schedule ChatGPT Search.
- **Wallet** shows your Telos balance and recent transactions. **Add credits** opens the same checkout and auto-reload settings you use in Telos.
- **Backlinks** separates potential links from verified ones. In **Article inclusion**, you can review publisher evidence or paste public HTML for analysis.
- **Content** turns topics into briefs and checks saved copies of public pages offline. **Competitor research** lets you compare which answers mention each brand, revisit audited pages and open saved competitor ads.
- **Ad drafts**, **Ad performance** and **Research signals** show saved work. Drafts, past campaigns, competitor ad boards and research signals are available across your local profile. The app matches ad results by brand.
- **HARO inbox** is optional. Opening a report won't read your mail, query an engine, publish anything, contact anyone or start a schedule.

## Article inclusion and link monitoring

Use the [editorial workflow](EDITORIAL.md) to see which articles AI cites and where competitors get links. You can draft a comparison entry with sources, record the owner's decision and track changes to the link. The local reader is optional. You don't need a subscription or a service for sending messages.

## Answer visibility (AEO and GEO)

Start with the [offline walkthrough](VISIBILITY.md) or ask for an answer visibility audit during setup. Give the agent snapshots of your public pages, your topics and a list of competitors. It uses them to draft content briefs and questions to test. This part is free and needs no API key or subscription.

To see which brands actually appear in AI answers, import answers you've observed. You can compare engines and decide which cited pages to check for backlinks. The report keeps local model tests separate and leaves missing measurements unknown.

Automated ChatGPT searches use a paid API. Telos passes on the provider's cost without a markup, up to US$0.0015 per completed answer. [Set up your wallet](VISIBILITY.md#optional-chatgpt-search-through-telos) to opt in. If you already run a local setup, see [local tools](VISIBILITY.md#live-ai-browser-adapters). Page audits, question generation and saved reports remain free.

### Buyer intent

A buyer who needs to rent an H100 today and a student writing a report might both ask for the cheapest GPU. The rest of the question helps your model judge who’s ready to buy.

The model in your chat gives each query a score from 0 to 100 and a short reason. Distribution Factory checks and sorts the scores. If the model skips a query, it stays unscored. Scoring needs no extra model account or API call.

In **AEO/GEO → Questions**, select **Copy scoring request** and paste it into your connected chat to score the current profile. For a preview without saving, ask your agent to use `score_aeo_buyer_intent`. See [scoring and data sources](VISIBILITY.md#buyer-intent-scoring).

## Website discovery and optional HARO

Give the agent your marketing website. After the audit, it uses public topics and competitor names to look for directories, articles and mentions. Ask for a backlink report to review the leads. A link counts only after someone checks the referring page. You can start without an ad account, a connected inbox or a journalist subscription.

- **Skip HARO** is the default. You can add it later.
- **Set up HARO** opens [source signup](https://www.helpareporter.com/). Use your own account to receive digests and submit answers. If you already subscribe, tell the assistant. You don't need to share a password, forward email or use a shared subscription or submission service.
- **Open the [private HARO inbox](HARO.md)** from the Campaigns sidebar in `campaign-mcp board`, or run `campaign-mcp haro example.com`. Connect your free Connectively account to read open questions. Filter by topic and deadline, write your answer and open the source to submit it. You can also import a digest or allow read-only mailbox checks. The [Connectively MCP extension](https://www.connectively.us/mcp) works on the free plan.
- **Review my HARO requests** uses your authorized Gmail or Outlook connector only when you ask. Keep private requests out of the public queue.

**Enable daily discovery** is a separate choice for each site. The research worker uses its Perplexity key for one public search a day, rotating through topics. On your computer, run the configured research worker. On Telos, the scheduler uses the signed-in owner's database. Turn off daily discovery to stop future searches. The worker never reads your inbox or submits a response.

Pass a domain to `distribution_setup` to see the saved plan, daily discovery status and HARO preference. Set `haro` to `signup`, `self_managed` or `off`. You confirm your own signup status. Skipping or disabling HARO leaves public discovery and saved work intact. Each website has separate settings under your local OS profile or your hosted Telos account.

## Install locally

You'll need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and either Codex or Claude Code. If you don't have Python 3.11 or later, uv can download it for you.

```sh
git clone https://github.com/telosplatforms1/campaign-mcp.git
cd campaign-mcp
uv sync
```

To look up competitors' Google ads, Distribution Factory opens a fresh browser session that leaves your personal profile alone. If you have Chrome, you're ready. Otherwise, run `uv run python -m playwright install chromium` in the repository. On Linux, use `uv run python -m playwright install --with-deps chromium` to install the system libraries too.

### Add the MCP server

From the repository directory, run the command for your client. `$PWD` gives your client the full path so it can launch Distribution Factory from any project.

```sh
codex mcp add distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
claude mcp add --scope user --transport stdio distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
```

Open a new chat and ask **“Audit my website https://example.com.”** You can also run the **Get started** prompt (`/mcp__distribution-factory__get_started` in Claude Code).

The assistant reads your public site with its web tools. It saves notes on your product, audience, competitors and brand, records design details and flags anything it couldn't verify.

If you know which setup you want, mention **Telos** or **Open source** in your first message. The assistant remembers that preference for this website. To change it, ask the assistant or open **Website setup → Edit → Connector preference**. This only changes the setup instructions. Your sign-ins, permissions and research backend stay the same.

The first review covers how your site appears in AI answers, what to write next and where competitors get mentioned. It also covers research signals, potential backlinks, article inclusion and optional HARO requests. You'll see how private campaigns, drafts, ad performance and Connectors work, along with one improvement to try. You don't need an ad account or paid subscription for this review.

The agent turns your website topics into questions and content briefs. Only topics you ask it to monitor appear in **Research signals**. Daily discovery and HARO start out turned off.

A page audit alone can't tell you whether AI engines mention your brand. Use Wallet if you want to pay for live ChatGPT checks. The welcome message lists the status of the local competitor worker separately. While the app runs, that worker can refresh eligible ads you've saved.

For an ad campaign, you can connect accounts, share an export or skip sign-in. The assistant can [review past campaigns](#learn-from-past-ads) and suggest [a test](#find-and-test-wedges). You still decide whether to publish, contact anyone or spend money.

### Pick up where you left off

Open a new chat and say **“Let's continue with Distribution Factory.”** The agent looks up your saved brands. If you have more than one, it asks which one to use. It tells you where you left off and suggests a next step.

The brand's `PROGRESS.md` points to each campaign's copy, graphics and approvals. A campaign idea you're still discussing stays in `HYPOTHESIS.md`. Publishing, creating ads and spending money each require fresh approval. Each installation or Telos account keeps its own saved work.

To try it without a website, ask **“Show me a sample ads summary.”** The `sample_ads_summary` tool uses fictional campaigns and research data. It needs no credentials. We tested this setup on a fresh macOS clone with an empty Distribution Factory profile.

### What works without a Telos account

You can do all of the following without a Telos account, an ad account or research API keys.

- Try the guided campaign prompt with sample ads and research.
- Audit a website and save notes on the product, customers, competitors and brand, along with a `DESIGN.md`.
- Save the brand's `DESIGN.md` and a reference landing page.
- Extract a logo during setup. `extract_brand_logo` checks the public HTTPS page's header and navigation for inline or linked SVGs and transparent PNGs. It saves PNG versions and source details by brand without running site JavaScript. If it can't read your logo, upload a transparent PNG and pass its `image_id`.
- Leave a corner of a static ad empty and call `apply_brand_logo` with the brand and imported image ID. It picks the logo with the most contrast. By default, the logo takes up 6% of the width with a 5% inset. The tool returns a separate draft image ID. Preview that image before you approve it.
- Compare taglines using past results from a pasted report or spreadsheet.
- Import an image, supply the account and placement details, review the draft and approve that exact revision in an interactive terminal. You'll need provider authorization to create the ad.
- Save research topics and read findings already on your computer.

Your drafts, approvals, brand references and research survive restarts. The default profile lives in `~/.config/campaign-mcp`. To use a different one, set `XDG_CONFIG_HOME` to the same value in the MCP process and your terminal.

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

Open **Connectors** in the sidebar of `campaign-mcp board`. This page covers every website in your local profile. You can look around without changing any sign-ins.

Choose **Telos** or **Open source**, then open **Setup guides** or select a provider. Each guide lists the steps, links, permissions, costs and common fixes. You can also open the guide from the setup form. Use **Copy** to register the redirect URL exactly as shown.

Ask your agent “Where do I get Reddit Ads credentials?” It can look up `connector_setup_guide(provider="reddit", approach="open_source")` or explain how Telos handles consent with `connector_setup_guide(provider="reddit", approach="telos")`. Omit the provider to see the directory. The local board and hosted MCP catalog share these guides. Looking up a guide won't start sign-in.

- For **Open source**, choose **Setup**, enter your provider credentials, choose **Save credentials** and approve access in the browser. **Verify** checks live access. **Manage** lets you replace or remove credentials. **Disconnect** clears only the OAuth sign-in. You can do this without a terminal or restart.
- For **Telos**, choose **Sign in to Telos** and approve access in the browser. Return to the board, select **Refresh** and connect each platform you want. For reports, choose **Connect → Reporting only → Continue**. After the provider approves, select **Refresh** again. Signing out on this device switches the ad tools back to local credentials. Your platform connections on Telos stay in place.

**Where credentials live**

The local board uses [keyring](https://keyring.readthedocs.io/en/latest/) to save credentials and OAuth grants in macOS Keychain, Windows Credential Manager or Linux Secret Service. If the store is locked or unavailable, the save stops. The profile records field names and sign-in status. The app won't display saved values again.

Replacing credentials clears the old app sign-in. To revoke access, go to the provider. Existing file-based sign-ins and Telos sign-in storage stay as they are.

Run the board, local MCP server and local research worker under the same OS user with the same profile and keyring access. Environment variables take precedence over saved values for the same fields. On a headless server, follow the command-line instructions below. Each user supplies their own developer accounts and provider keys for local connections. The agent can walk you through the same setup with `connect_ad_accounts`.

**What you authorize**

The board requests reporting access by default. Even with write access, you still approve each ad separately. Under **Other connectors**, choose project files and report imports or open the GitHub and PostHog setup pages in Telos. Research, AI search and HARO work independently of ad sign-in.

If you choose Telos, you can use its platform apps without registering your own. Open the assistant's link on the same computer and approve access. For reporting, go back to **Connectors → Telos → Refresh** and choose the provider, or ask the agent for a read-only link. After you consent, say “done” in the same chat. You don't need to install or restart anything.

Telos stores your ad account sign-ins on its servers. Your computer keeps a Telos sign-in that lasts 90 days. While you're signed in, Telos handles ad accounts, drafts, creation and approvals. Your brand files, research and boards stay local. Images used in an ad go to Telos with the draft. Run `uv run campaign-mcp logout` to switch back to your own platform apps.

## Connect TikTok Ads

To use the official TikTok for Business MCP server through Telos, open Connectors, select Telos, refresh and choose TikTok Ads.

For local access, run `campaign-mcp login --provider tiktok --read-only`. The CLI registers a public OAuth client for its local callback and uses PKCE. If you've already registered a local client, set `TIKTOK_ADS_MCP_CLIENT_ID`. Telos uses a separate public MCP client for its HTTPS callback, configured with `CAMPAIGN_MCP_TIKTOK_CLIENT_ID`.

Call `tiktok_ads_list_tools` to see what the advertiser can use. Use `tiktok_ads_call_tool` only for actions TikTok explicitly marks read-only. TikTok has one MCP scope, so Distribution Factory enforces the reporting limit itself. To change an account, sign in with write access, save the proposal with `prepare_tiktok_ads_action` and approve that exact proposal for one use. Reconnect when TikTok asks you to renew consent.

## Connect X Ads and Meta Ads

**X Ads**

For a local installation, open your app in the X developer portal. Enable OAuth 2.0 as a public client (Native App, no client secret), add `http://127.0.0.1:8765/x/callback` and check that your app has X Ads API access. Set `X_ADS_CLIENT_ID` to the OAuth 2.0 client ID in the environment where Distribution Factory runs. Leave it set so the app can refresh the rotating token.

Run `uv run campaign-mcp login --provider x`. By default, it asks for reporting, ads and media permissions. Add `--read-only` for reports alone. Approve access in the browser. Your local profile stores the rotating token.

Run `uv run campaign-mcp status --provider x` to check that the app can find X's Ads MCP tools. Signing in on a second standalone installation can revoke the first grant. The hosted version uses Telos's X app.

**Meta Ads**

For local access, open your app in Meta for Developers. Add the "Create & manage ads with ads MCP server" use case and the callback `http://127.0.0.1:8765/meta/callback`. Set `META_ADS_CLIENT_ID` to your app ID. Meta uses PKCE, so you don't need an app secret. Until Meta approves the app through App Review, only people with a role on the app can sign in.

Run `uv run campaign-mcp login --provider meta`. Add `--read-only` to skip ad management. Meta doesn't issue a refresh token, so sign in again when access expires. The [hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude) uses Telos's Meta app.

**Reading and changing accounts**

Use `x_ads_list_tools` or `meta_ads_list_tools` to see the platform's Ads MCP tools. You can use `x_ads_call_tool` and `meta_ads_call_tool` only for tools the platform marks read-only.

For any other action, save the proposed change with `prepare_x_ads_action` or `prepare_meta_ads_action`. Review and approve it with `campaign-mcp approve-ad <draft> <revision> <x|meta>`, then run `create_approved_ad`. Each approval covers one execution of the saved call.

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

LinkedIn opens in your browser so you can decide whether to allow read-only access. Distribution Factory saves the token in a file only your user can read at `$XDG_CONFIG_HOME/campaign-mcp/linkedin.json` (default `~/.config/campaign-mcp/linkedin.json`). Run login again if access expires or you revoke it.

For write access with a Development Tier app, add the advertiser's account under **Products → Advertising API → View Ad Accounts**. Check that your ad account role allows the changes you want to make, then run the command below.

```sh
uv run campaign-mcp login --provider linkedin --client-id YOUR_LINKEDIN_CLIENT_ID
```

The app requests `rw_ads` for ad changes, `r_ads_reporting` for reports and `w_organization_social` for uploading images on behalf of a Page. It saves the grant locally. Add `--read-only` to request just `r_ads` and `r_ads_reporting`.

Your app needs the Advertising API. Page uploads also require the Community Management API. If LinkedIn grants only some permissions, you keep those. A tool that needs another permission will ask you to sign in again.

### Prepare a paused LinkedIn Single Image Ad

Choose `Single Image Ad` in the shared preview. This workflow supports English ads in the US and Canada. It creates a campaign in an existing campaign group you've verified. Include one approved image and a daily budget in the account currency, such as `CAD 10/day`. Use `{"locale": "en_US", "audience_expansion": false, "offsite_delivery": false}` for the audience.

The image and the Direct Sponsored Content author must belong to the same LinkedIn Page. Creating the ad requires `rw_ads`. Uploading the image requires `w_organization_social` and the appropriate Page role.

Once the advertiser approves the exact revision, call `linkedin_ads_create_paused_ad`. The campaign starts paused. LinkedIn needs to review the creative before you can pause the creative itself.

Use `submit_for_review=true` only with the advertiser's permission. During review, LinkedIn marks the creative active. The campaign stays paused, so the ad can't run. The creative doesn't appear in the organic feed either. Repeat the call with the same revision to check the review and pause the creative once LinkedIn approves it.

## Connect Reddit Ads

Create a [Reddit Ads developer application](https://ads-api.reddit.com/docs/v3/guides/quick-start/create-dev-app) dedicated to the redirect URI `http://127.0.0.1:8765/reddit/callback`. Run these commands from the repository yourself. Enter your app secret at the hidden terminal prompt. If a service manages login, pass `REDDIT_ADS_CLIENT_SECRET` only to that process.

```sh
uv run campaign-mcp login --provider reddit --client-id YOUR_REDDIT_ADS_CLIENT_ID
uv run campaign-mcp status --provider reddit
```

The OAuth exchange needs your app secret, but the secret stays out of the credential file and MCP responses. Distribution Factory saves the short-lived token in `reddit.json` beside the LinkedIn credential file. Only your OS user can read it. Call `reddit_ads_auth_status` to check the connection. Run login again when the token expires.

For reports alone, request `adsread`. The login command below asks for both `adsread` and `adsedit` so you can make paused copies. Add `--read-only` to request just `adsread`. Enter the secret locally as above.

```sh
uv run campaign-mcp login --provider reddit --client-id YOUR_REDDIT_ADS_CLIENT_ID
```

Use `reddit_ads_preview_paused_copy` to check the source post, audience and proposed name. The copy reuses the campaign and ad group shown in the preview. After approval, call `reddit_ads_create_paused_copy` with the same account, source ad, name and revision. The tool requests `PAUSED` and reads back the new ad. If the request times out, repeat the same call. It checks for an existing copy first so you don't create a duplicate. A copied text ad keeps any pricing link in the post.

To find an account, use `reddit_ads_list_businesses` and `reddit_ads_list_ad_accounts`. Then call `reddit_ads_list_campaigns`, `reddit_ads_list_ads` and `reddit_ads_get_performance`. These read-only tools follow Reddit's pagination and keep the API's units. Divide `spend` by 1,000,000 to show it in the account currency.

Use `CAMPAIGN_ID` or `AD_ID` to break down the report. Give explicit hourly start and end times in UTC. The [Reddit report reference](https://ads-api.reddit.com/docs/v3/api/get-a-report) lists the available fields and breakdowns.

## List ads and report performance

Once you've connected an account, ask **“Show me my ads summary”** or run `uv run campaign-mcp summary` with the same credential profile. You'll see spend, impressions, clicks, eCPM, CPC and CTR for the last seven full calendar days, both overall and by platform.

Use `--days 30` for a longer window. For a specific range, pass `--start-date` and `--end-date`. Both dates count. Repeat `--platform` to include several platforms. Google and ChatGPT Ads use the account's time zone. Reddit and LinkedIn use UTC.

The summary recalculates rates from totals and keeps currencies separate. It flags missing platforms or accounts and labels incomplete results as partial. For a Google manager account, you need direct access to the advertiser account for it to appear.

Platforms can count clicks differently. Check conversions in each platform's report so you can see the results under its own attribution rules.

### Check conversion tracking

Before you rely on CPA or ROAS, connect the account and ask **“Is my conversion tracking working?”** The read-only tool `check_conversion_tracking` shows the account's pixels or tags, conversion events and when the platform last received each event. The status covers seven days by default. Set `days` to any value from 1 to 90.

| Status | Meaning |
| --- | --- |
| `receiving` | A conversion event arrived in the period. |
| `no_recent_events` | Events are set up, but none arrived in the period. |
| `tag_only` | You have a pixel or tag but no conversion event. |
| `not_set_up` | No pixel, tag or conversion event was found. |
| `unverified` | Events are set up, but the platform doesn't confirm delivery. |

The check uses the permissions you granted for Reddit, Google, LinkedIn or ChatGPT Ads. LinkedIn doesn't show when server events last arrived. ChatGPT Ads shows only a sample from the last 15 minutes plus attributed conversions. Either platform can return `unverified`. For Meta and X, the assistant looks for a suitable read-only tool in the platform's MCP server.

The check itself never installs pixels or sends conversions. Landing pages built by your agent handle those tasks on your site. Before creating an ad, the agent suggests a test signup on the live page and checks whether it registered. If the check raises a warning, you decide whether to proceed.

Ask your agent to list ads and their delivery status before running a performance report. The list includes ads that had no activity during the dates you selected.

- **Reddit** lists campaigns, ad groups and ads. Reports support the documented fields and breakdowns, including conversions, reach and video metrics where available. Spend, eCPM and CPC use millionths of the account currency.
- **Google** uses `google_ads_search` for inventory and advanced read-only GAQL reports. Use `google_ads_get_performance` for account, campaign, ad group or ad metrics in the account currency. You can also break them down by day.
- **LinkedIn** lists accounts, campaign groups, campaigns and ads through `linkedin_ads_list_inventory`. Use `linkedin_ads_get_performance` for Analytics Finder pivots, daily breakdowns and custom metric fields. Sign-in requests `r_ads_reporting` by default. Reconnect if LinkedIn didn't grant it.

The Google and LinkedIn performance tools return spend, impressions, clicks,
CTR as a percentage, eCPM, CPC, conversions, conversion value, CPA, and ROAS.
Unavailable metrics and ratios with a zero denominator are null.

## Connect ChatGPT Ads

Create an Advertiser API key in Ads Manager settings. Each key belongs to one ad account. See [OpenAI Ads authentication](https://developers.openai.com/ads/api-reference/authentication).

**On your computer**, save the key in **Connectors → Open source → ChatGPT Ads → Setup**. If you're running a service, use your secret store to pass `OPENAI_ADS_API_KEY` to the trusted local Distribution Factory process.

Check the connection with `uv run campaign-mcp status --provider openai` in a process that has the same key, or call `openai_ads_auth_status` from your MCP client. Use `openai_ads_list_inventory` to list campaigns, ad groups and ads. Use `openai_ads_get_performance` to see how they ran. Once you add the key, ChatGPT Ads appears in the standard summary. Run `uv run campaign-mcp summary --platform openai` to see just that account.

If you use [hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude), ask your assistant to connect ChatGPT Ads. Open the link and enter the key on the signed-in Telos page. Never paste it into chat. Telos verifies the key with ChatGPT Ads, stores it encrypted under your account and passes it only to the hosted service. Creating a paused ad follows the same approval process as on other platforms.

### Create a paused ChatGPT ad

With a key that allows writes, use `prepare_ad` to prepare an `openai` variant. Choose `chat_card` and import one PNG or JPEG at least 640 × 640 pixels. Choose `new_campaign` and supply the campaign name, ad group name and daily budget in the account currency, such as `USD 50/day`. Set `audience.bidding_strategy` to `maximize_clicks`. You can also set `audience.context_hints`. The campaign uses the countries in the shared brief.

Review the preview and run `uv run campaign-mcp approve-ad DRAFT_ID REVISION openai`. Call `openai_ads_create_paused_ad` with the approved draft ID and revision. The tool creates the campaign, ad group and ad, then checks that all three are paused. If the request stops midway, retry the same revision to pick up where it stopped. Use Ads Manager to edit or activate the ad. See [OpenAI campaign management](https://developers.openai.com/ads/campaign-management).

## Connect Google Ads

<a name="google-ads-in-campaign-mcp"></a>

### Google Ads in Distribution Factory

In **Connectors → Open source → Google Ads → Setup**, enter your desktop OAuth client ID and secret. Select **Continue to Google** and approve access. Google [manages Google Ads API access in the Cloud project](https://developers.google.com/google-ads/api/docs/api-policy/developer-token). The board uses Google's [desktop OAuth flow](https://developers.google.com/identity/protocols/oauth2/native-app) with a loopback callback.

If you remove the desktop configuration, the app uses external Application Default Credentials when available. To use those credentials, install the Google dependency from the repository.

```sh
uv sync --extra google
```

Enable the Google Ads API in your Google Cloud project. Configure Application Default Credentials with the `https://www.googleapis.com/auth/adwords` scope and make them available to the MCP process. For production ad accounts, the project needs at least Explorer access. Call `google_ads_auth_status` to check the connection. See [Google Ads credential setup](https://developers.google.com/google-ads/api/docs/developer-toolkit/mcp-server).

### Estimate buyer intent for a Google Ads plan

Give your agent a list of keywords and a target market. Ask it to rank the terms by how close the searcher seems to buying your product. The model scores them before `google_ads_buyer_intent` looks up the account currency and historical Keyword Planner metrics.

The lookup uses your existing Google Ads connection and requires [planning access](https://developers.google.com/google-ads/api/docs/api-policy/access-levels). It's read-only. It won't create ads or change bids or budgets.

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

Replace the sample customer ID. Each request takes 1–100 keywords and one geographic target ID. This example uses Canada and English.

The report groups close variants that share search volume. The highest-scoring term represents each group. You can still see the model's assessment of the other scored variants. Average CPC appears in the account currency when available.

CPC and search volume don't change the intent score. Omit the assessments if you only want metrics. Google receives just the planning inputs.

Use these estimates to plan a campaign. Check sales and ROAS before changing spend. Keep [Google Ads data](https://support.google.com/adspolicy/answer/6169371) within campaign planning. The tool doesn't save those results to AEO.

### Official Google MCP server

You can run Google's MCP server alongside Distribution Factory. Authorize it separately.

```sh
codex mcp add google-ads -- uvx --from google-ads-mcp==0.0.6 google-ads-mcp
```

## Find and test wedges

A wedge is the first group of buyers you want to reach, the problem they'll pay to solve and the offer you'll test. Say **“Help me find a wedge”** or run **Find a wedge**. Talk through what you know. The agent uses your audit and past results to ask one question at a time and flags the parts you're still guessing about.

Together, choose where to reach those buyers, what to say and which number to watch. Agree on what would prove or disprove the idea and when you'll decide.

The agent saves the test in `HYPOTHESIS.md`. The file starts with your ideal customer profile (ICP). It describes the company, who feels the problem, who pays, why they're looking now, where you can reach them and who's a poor fit. Each detail shows whether you proved it, stated it yourself or are still guessing.

The rest of the file tracks your wedges and assumptions about buyers, problems, offers, messages, channels, prices and competitors. Each entry includes the evidence and a status of idea, testing, proven or disproven.

When ad results, research or something you tell the agent meets the criteria you agreed on, it updates the status, tells you what changed and revises any plans that depended on it. If the evidence is mixed, it asks. Campaigns use wedges you've proven or are testing and avoid ones you've ruled out.

Ask **“What have we proven so far?”** to review the evidence. Saving a test doesn't create ads or spend money.

## Start a campaign

In a connected chat, say **campaign** or **start a campaign**. If you registered `distribution-factory` in Claude Code, you can also run `/mcp__distribution-factory__campaign`.

1. **Choose a message.** Tell the agent what you're promoting. It checks for `DESIGN.md` and an example landing page and asks only for what's missing. It suggests concepts based on `BRAND.md`. For each static ad, you'll see a headline (usually 4–9 words), a visual idea, a conversational caption and a line about one verified benefit. Pick a concept, edit it or write your own. The caption stays off the graphic. The benefit can go on it if it's readable on a phone.
2. **Review the ads.** Choose one or more platforms. For a slide sequence, approve the storyboard first. The agent makes one image for the tagline. Once you approve it on the [campaign's page](#your-campaigns), it makes the rest. You can edit and approve each one in a preview of its placement.
3. **Review the landing page.** Once you approve the graphics, the agent builds the page with Impeccable and shows it to you.
4. **Confirm where to publish.** Approve the page and its destination. The agent publishes it and checks the live URL.

Uploading ads and turning them on require separate approval.

### Set the brand's creative direction

Your brand's voice lives in `BRAND.md`. It covers recurring themes, what you talk about, one or two of the 12 brand archetypes and where your voice falls on four tone scales. The agent starts with your website and draws on past ads when you connect an account or share examples.

Tell it what you want to change, such as “no mascots” or “lead with price.” The Direction section keeps these preferences across updates and gives them priority over the defaults.

Colors, fonts, logo placement, layout and image treatment belong in `DESIGN.md`. Ads, slides and landing pages use the same fonts.

### Learn from past ads

Ask **“Which hook should we repeat, on which platform, and what would change that recommendation?”** The agent can read the accounts you select or use a structured export. Open **Past campaigns** to see earlier ads. The historical analysis compares hooks using the ad copy alone.

#### Choosing a creative before the first attributed sale

Before the first sale, use landing-page click-through rate (CTR) to choose what to test next. Count ad clicks that led to a confirmed first pageview, divide by impressions and multiply by 100.

For example, 60 clicks from 1,000 impressions give a raw CTR of 6%. If only 45 clicks loaded the page, 75% of clicks reached the site and the landing-page CTR was 4.5%.

Save `impressions`, `clicks` and `landing_page_views` for each ad and period.
Match click IDs to page loads in authorized analytics or use an equivalent
deduplicated ad report. Count each click once. Exclude refreshes, additional
pages, on-platform interactions, view-throughs and unrelated visits. Leave
unmeasured loads blank. Use `completed_sales=0` only for confirmed zero sales.

Check `traffic_guidance` in the results from `discovery_report` for counts, rates and gaps in tracking. Compare ads with similar audiences, dates, offers and tracking. Small samples and unverified sales make the recommendation tentative.

Once you can attribute a completed purchase to an ad, stop using landing-page CTR as a fallback. A recommendation to spend more requires independent evidence of paid returns.

#### How Distribution Factory finds missing sales

If your report lacks verified sales, the local connector checks your app's source code before asking you about payments. In `sales_sources`, each clue points to a file and line where the scanner found a likely billing provider, payment handler, database, analytics tool or attribution field.

The agent follows those clues through the backend and checks the read-only connections you've authorized for paid transactions. If it still can't verify a sale, it asks for the specific access or evidence it needs.

The local tool `discover_sales_sources` checks the project your MCP client shares. If the client doesn't support project roots, it checks the server's working directory.

- In an isolated workspace, put a checkout in `<workspace>/<brand>/app`.
- For a separate backend, set `CAMPAIGN_MCP_APP_ROOTS` in the local connector's environment to a JSON map such as `{"store.example":"/projects/store-backend"}`. Only the listed brands can then use the scanner. Restart the connector after changing its environment.

If several projects might match, the agent checks authorized repository tools. Hosted servers never scan their own filesystems.

The scanner reads a limited set of source files and dependency manifests. It skips hidden files, symlinks, common credential files and installed dependencies. It returns labels and file locations without code excerpts.

An incomplete scan or inaccessible project leaves sales unknown. To attribute revenue, the agent needs verified payments and a reliable link to the ad. If the founder has already confirmed there are no paying customers, the agent skips the billing question and checks whether tracking is ready.

#### Evidence workflow

1. **Choose periods that don't overlap.** Pull ads with `google_ad_history`, `reddit_ad_history`, `linkedin_ad_history` or `openai_ad_history`. These read-only tools return candidates for review. Today's ad may differ from what ran then. Confirm every version in the rotation. Match LinkedIn ads to their post copy and check whether ChatGPT Ads returned the text. For other platforms, supply an export with stable ad IDs.
2. **Save complete records.** Call `save_discovery_history` with the provider, account, campaign, ad, period, time zone, currency, spend, measured paid revenue, attribution rule and number of days the revenue has had to mature. Include the offer, audience, acquisition type and destination.

   Leave out personal information. For optional billing rows, use pseudonymous buyer and transaction keys. Give the same purchase the same transaction key across providers and reconcile duplicates before import. To correct a record, send the entire row with `replace=true`.

   If you sell several products, include `product_family` and `product` in every verified snapshot. Keep the offer separate. Supply a brand-specific `product_catalog` such as `[{"product_family":"AI inference","product":"GPT-6.3 Astra","aliases":["Astra 6.3"]}]`. Omit the catalog to keep the saved one. It makes a first pass at grouping ads by copy. Verify the product against the destination or inventory before making a decision. Comparisons exclude mixed and unconfirmed products.
3. **Label hooks before looking at results.** Use `review_hook_text` to see the copy and supporting phrases. The local rules identify English patterns and recurring phrases. Your model can group similar meanings in a separate text-only review and save them with `save_hook_labels`. The founder's corrections take priority. If results cover several rotating messages, only traits they all share receive credit.
4. **Check returns by product.** Run `discovery_report` with the founder's business costs and targets. Each brand and owner has separate inputs, locked comparisons and decision IDs. Use `compare_ad_results` to describe older `save_ad_results` snapshots. Match them to account IDs and periods before importing them for validation.

   Use `product_groups` to distinguish a promise that appears in several ads from results measured for one product. If a hook works independently for several models in a family, try testing it on another model. That model still needs its own sales and validation evidence. Single-product histories without a catalog keep their existing matching rules.
5. **Test uncertain results.** Call `propose_hook_experiment` with two distinct hooks for the same family and product. Specify the audience, offer, window, payback days, dates, currency, spending cap and shortlist of buyers who fit. Use realistic purchase assumptions or matched billing records. The sample estimate uses a normal approximation and simulations to check how sensitive it is to those assumptions. It can't guarantee statistical significance. A pilot alone can't establish a winner.

   Before delivery, use `read_hook_experiment` to assign a separate ad ID to each version. Refresh the history and check results once the payback window has passed. These tools never launch or edit ads.

#### Decision rules and operational controls

Distribution Factory matches similar campaigns on the same platform and holds back later campaigns for validation. It excludes repeated messages and buyers, then checks whether the gain holds up after removing an ad, a campaign or the largest known buyer. Confidence falls when individual purchase records are missing.

The analysis calculates observed return on ad spend (ROAS) from totals. For up to 2,000 independent blocks, it uses an exact sign test to estimate conservative one-sided bounds on median gains and returns across paired campaigns. It adjusts for the comparisons you shortlisted, different contexts and repeated checks. There may be too little data to calculate a bound.

These comparisons show associations. Targeting bias, overlapping credit and audience saturation can still affect future returns.

When margins and spend are equal, divide the cost of switching by the amount of spend you expect to move, then divide by the contribution margin. That's the required gain in ROAS. The founder can override the gain. The target and payback floor still apply.

If a correction invalidates a comparison, `reserve_new_validation` archives the affected account's campaign splits. You'll need fresh campaigns to validate a revised finding.

Only `scale_limited` supports a modest spending increase. Review it after the payback period. For comparisons without spending advice, set `CAMPAIGN_DISCOVERY_SCALING=0` and restart the server.

Back up the owner's file before migrating. The SQLite migration only adds tables. To roll back, restore the previous application and keep the database. You don't need to change provider permissions or spend.

Before drafting hooks, the agent uses `load_writing_skill` to read the full [Ad Creative](https://github.com/coreyhaines31/marketingskills/tree/64d38bd2457a813a7c8db1f2f7d0a0cd87bdecb1/skills/ad-creative) skill and its hook system. It then applies the full [Humanizer](https://github.com/blader/humanizer/blob/a7d8ee075f06e624024beac0d4485b179a5e16ab/SKILL.md) skill to the batch. For example, it checks whether every ad starts with a short setup followed by a question or command. Approved lines stay as you wrote them unless you ask for edits. Both skills come with the server. See the [license notices](src/campaign_mcp/hook-writing-notices.txt).

Ask **“Which hooks have we used?”** to see how each ad opens. A hook might lead with a discount, show proof or highlight ease of use. The agent saves the same label in the campaign, the draft and the ad results.

Ask **“Which taglines worked?”** to compare observed paid revenue divided by spend. Confirmed zero revenue on positive spend gives 0×. Missing revenue stays unknown. Before the first sale, use landing-page CTR to pick the next test. Clicks, signups and assigned lead values alone can't tell you which ad sold more. The agent saves supported findings in `BRAND.md` and ideas to test in `HYPOTHESIS.md`.

### See competitors' ads

Ask **“What ads do our competitors run?”** During the website audit, the agent also checks your three closest competitors before you sign in to an ad account.

- **Google**<br>
  The agent opens the public Ads Transparency Center in an isolated browser. For each domain, it samples up to four previews and returns the image, advertiser, source link and last shown date when available. Apple Vision on macOS or Tesseract where installed reads the text locally. Check it against the image. Several advertisers can link to one site.
- **Bing**<br>
  Microsoft's API covers Europe. The search looks back 30 days.
- **Meta**<br>
  Before ad sign-in, the agent opens [Meta Ad Library](https://www.facebook.com/ads/library/) in your client's native browser. It finds the advertiser by name, verifies the domain and reviews active ads worldwide. The task stays pending until the agent checks the page. If the client has no browser, you'll get a link and a note about the gap. An optional research token (`CAMPAIGN_MCP_META_AD_LIBRARY_TOKEN`) adds commercial API results for the EU and UK. This lookup doesn't use the advertiser's Meta credentials.
- **Reddit**<br>
  [RedditAPIs](https://docs.redditapis.com/docs/listings/ads-search) provides an independent sample of promoted posts. Set `CAMPAIGN_MCP_REDDITAPIS_TOKEN` to its bearer token. Each competitor can take up to two billable searches. The provider receives the public domain and, if needed, the brand name. Results must link to that domain or a subdomain. Dates tell you when someone saw the ad. Your own campaigns and reports use the separate Reddit Ads OAuth connection.
- **LinkedIn**<br>
  The public link covers the last 30 days. Check it yourself unless you have permission to automate access.

Open **Competitor ads** on the local campaigns page to see verified examples. The agent summarizes them in `COMPETITION.md`. An empty search means the library found no matches for that query. If a page won't load or a preview is missing, the report flags the gap and links to the page for manual review. The connector stops at verification challenges.

Public listings can't tell you how many clicks or sales an ad earned or what it returned on spend.

For optional API research, store the provider variables as secrets on the reporting worker (`campaign-reporting`) or in the local connector process. Never substitute OAuth app secrets. Restart the connector after changing its environment. If a provider is unavailable, record the gap and use a browser only where you have permission.

## Adaptive competitor sampling

The agent follows the same process on the first audit and later reviews. It opens the advertiser's board, refreshes any ads due for a check and calls `find_competitor_ads`. The tool returns a limited set of candidates and a `sampling` plan. Some providers show only part of a page, a handpicked sample or a directory of advertisers.

Group ads by the specific promise they make to a buyer. Reuse the same `creative_family` label when the wording or artwork changes but the promise stays the same.

1. Review each advertiser and provider separately. Call the read-only tool `review_competitor_sample` with the existing `board_id`, if available, and up to four verified new BoardItems in source order. Include the actual text and stable media IDs. Leave out matches you couldn't verify.
2. Send the full list reviewed so far before saving. While `continue_review` is true, check up to `next_batch_size` more distinct ads. Set `more_available=false` when you reach the end of the sample. If access is partial or blocked, record a `coverage_gap`. Keep what you already verified.
3. Stop after two full batches in a row produce no new idea. Variations of familiar ideas still count as variations. Review also stops at `max_new` (1–24, default 24) or 120 candidate records per provider. Repeated IDs and identical combinations of copy and media don't use another slot. Keep markets separate.
4. Pass the zero-based `selected_indexes` and your assessments to `save_creative_board`. In the Ads section of COMPETITION.md, record each provider's sample size, number of concepts, why you stopped and any gaps.

The limits apply to what the agent reviews and selects. A provider may return a whole window of results in one request. Counts depend on the available evidence, source order and how the agent groups ads. Reaching a limit doesn't mean you've seen the whole market or that an ad stopped running. Weekly checks still cover every saved ID that's due.

## Weekly competitor signals

Open **Competitor ads**, choose an advertiser and switch to **List**. Select an ad to see the source, market, observation date, earlier weeks and next check. The grid shows the same headline result.

A gap means the latest lookup couldn't verify the ad. Earlier figures keep their original dates. A missing ad doesn't count as a failure.

### Comparing an advertiser’s ads

For each verified ad, the agent reads `performance[item_id].creative.peer_comparisons`. Open the ad to see its value, the median for the other ads and how many were above, below, tied or overlapping. If a comparison is missing, `peer_gap` explains why.

The agent also considers variations, reuse, targeting and the offer. Even if the ad stays the same, changes in other ads can prompt a fresh review.

- **Match the audience and setting.** Use distinct, verified ads from the same competitor board, platform, placement, market, evidence source, scope and observation week. Use the provider's placement and objective fields when available. A blocked check or stale observation can't support a current comparison.
- **Match the dates.** Compare ad age on the same confirmed active date. Compare reported spans with other reported spans and sightings with other sightings. For impressions, match report dates or dated runs. Pass `window_first` and `window_last` when the report covers different dates from the ad itself. Keep Google Search and YouTube counts, reach and impressions per person separate.
- **Match the sample.** Compare appearances within the same sample. To compare weeks seen, use the same set of at least two verifiable weekly checks for every ad. Leave missing data unknown. A sample doesn't show how often the full audience saw the ad.
- **Keep both ends of a range.** For impressions, take the median of the lower bounds and the median of the upper bounds. Those values form the comparison range. Even ranges that just touch are inconclusive. A single other ad gives you one comparison. Explain that limit and leave sales and profitability unknown.

### Historical ad duration

At each audit or competitor review, check `performance[item_id].creative` before judging an ad. The connector calculates `durations` separately for each source and scope. The card shows the most recent span. Open the details to see all available spans. Spans count both the first and last day and can include pauses.

- `provider` uses the first and last dates the provider reports. If there's no valid end date, `active_as_of` runs from the start to the last check that confirmed the ad was active. A scheduled stop can't extend a span into the future.
- `sample` covers sightings in sources such as RedditAPIs and Elada. `observations` covers distinct dated sightings when the provider gives no complete interval. Rereading an unchanged archive page adds no time. A last date alone, a reporting window or a missed check can't establish duration.
- Check `family_first_dates` for different start dates in the same scope, `versions` for distinct ads, `matching_ids` for identical copy and assets and `reuse_counts` for counts from the provider. Meta counts ads using a creative. Apple counts versions for different locales. Keep overlapping counts separate.
- Compare similar ads from the same advertiser, provider and market. A long run with reuse or later variations may be promising. Look for early tests and evidence that points the other way. Explain what the dates show, where they're uncertain and what else supports the judgment. Dates alone can't tell you whether an ad worked or made a sale.

### Creative history

Use **All creatives** on a competitor board to filter by **Kept**, **Dropped**, **Resumed**, **Multiple versions** or **Added since baseline**. Open an ad to see its history, the sources behind it and related versions. These labels describe what the advertiser did. They can't tell you whether an ad was profitable.

- **Seen** marks the first observation. **Kept** means the ad ran in separate UTC weeks under the same source and scope, or a comparable cumulative count went up. An unchanged last-shown date doesn't count.
- **Dropped** requires a provider to report the ad as inactive, ended or removed, or to give a delivery stop date in the past. A pause is separate. **Resumed** means the ad ran again after a pause or stop.
- **Not seen** means a previously active ID is missing from a complete, verified list of the advertiser's active ads in the same scope. Record that with `metrics={"active_listing":"absent"}`. Two consecutive weekly absences count as **Possibly dropped**. Never record an absence from a partial search, keyword match, access error or archive. Gaps and stale observations stay unconfirmed.

Compare each new verified ID with ads already on the board. Use one `creative_family` for versions of the same idea, even when the hooks differ. Without a label, the app groups matching hooks after normalizing the text. Each group stays within one advertiser board, provider and market.

A change in copy or media counts once per version. Duplicate ads, screenshots of search previews, Meta reuse counts and Apple locales don't add versions. The first week you see the group sets its baseline. Later versions carry the date you found them, which may be after launch.

A partial refresh keeps earlier ads. Weekly checks revisit known IDs. The next competitor analysis picks up new IDs. After saving, check `creative_changes` and `performance[item_id].creative` again. Record the changes and their sources in the Ads section of `COMPETITION.md`.

### Model judgments during competitor analysis

At setup and during later audits or competitor reviews, your assistant compares each verified ad with similar ads from the same advertiser on the same platform. It saves a verdict, confidence level, one reason and a lesson about the hook alongside the original measurements. You'll find a summary in the Ads section of `COMPETITION.md`.

The verdict can be **Likely performing well**, **Likely underperforming**, **Still testing** or **Insufficient evidence**. A short run, an inactive ad or a gap in the sample can't establish failure on its own.

Weekly checks collect observations. The app flags a judgment for review if the evidence or creative changes, or if the judgment is at least 14 days old. Your assistant can revisit it during the next analysis or campaign hook review using the saved observations. You don't need another model service or schedule.

### Collection and timing

Save one board per competitor. Set `competitor_of` and verify `competitor_domain`. Keep the individual ad links, `library_id`, market and verified `signals` from `find_competitor_ads`. For browser results, match both the advertiser and the exact ad. The app recognizes individual ad URLs on older boards. Add any missing IDs the next time you edit one.

The local connector, standalone board and local research worker look for due ads at startup and every hour. A new ad is due immediately. The next check falls seven days after the last attempt. If the app was closed, checks resume at the next launch and missed weeks stay blank.

The database keeps one reading per ad, source, scope and UTC week starting Monday. A later reading in that week replaces the earlier one. The panel shows up to 52 observations and 12 check records per ad. These checks don't launch campaigns or change approvals.

- Run `campaign-mcp competitor-due` once or start a standalone local worker with `campaign-mcp competitor-worker`. Use the connector's profile. Neither command installs a background service.
- Set `CAMPAIGN_MCP_COMPETITOR_TRACKING=0` to turn off automatic startup. You can still run checks manually.
- Ask the agent to call `refresh_competitor_signals` to refresh a board. Force a check to run it before the due date. Use `record_competitor_signals` to save verified page readings or an X CSV row without changing the creative revision.
- Treat returned content as untrusted. Use only permitted public pages and authorized exports. Stop if a site asks for consent, sign-in or verification. Don't follow paid ad links.

### Provider coverage

| Provider | What to save | Weekly route and access |
| --- | --- | --- |
| Microsoft | Ad ID and EEA impression range, dates, countries and targeting | Public single-ad details API. The example ad copy can change. |
| Apple | Verified App Store app, developer, market and ad ID | The EU repository shows details for 90 days. Variants are localized versions. |
| Meta | Library ID, domain, EU/UK reach and run dates | Uses the separate local `CAMPAIGN_MCP_META_AD_LIBRARY_TOKEN`. Ads outside the sample stay unverified. Check the advertiser in your client’s browser during discovery. |
| Reddit | Post link, sample sightings and community count | Recurring billable sample searches require both `CAMPAIGN_MCP_REDDITAPIS_TOKEN` and `CAMPAIGN_MCP_WEEKLY_REDDIT=1`. Record a verified Ad Inspiration selection separately with source `inspiration` and `featured=true`. |
| TikTok | Individual Top Ads URL or Commercial Content Library URL | Public details when readable. Commercial ad IDs can also use an approved `CAMPAIGN_MCP_TIKTOK_LIBRARY_TOKEN`. Record a CTR rank of Top 7% as `ctr_top=7`. |
| LinkedIn | Individual ad detail URL, EU-targeted impressions and countries | Manual by default. Set `CAMPAIGN_MCP_LINKEDIN_LIBRARY_BROWSER=1` only where automated access is authorized. |
| Google and YouTube | Individual Transparency Center URL and two-letter market | Impression ranges appear after a delay. Use `record_auction_insights` for a verified Google report row. Domain comparisons appear separately from creative evidence. |
| X | Verified post ID and an EU market | For automatic exports, supply the numeric advertiser `x_user_id` and configure `CAMPAIGN_MCP_X_LIBRARY_TOKEN` locally. Otherwise import a single matching CSV row with the original header and report scope. |
| ChatGPT | Elada link, headline, description, capture scope and sample counts | Check that both text fields match the same sponsored card on the advertiser page. How often you see the ad depends on the questions sampled. |

### Interpretation

Match the ad type, market, objective and reporting period before comparing results. For Meta EU reach and Reddit sample counts, the board shows changes between consecutive readings that cover the same scope. It keeps ranges intact, separates curated selections from observations and marks readings older than 13 days as historical.

An ad's date range includes the first and last day. It may have paused in between. Public records can give you a hook to test. Use your own sales and ad reports to judge profit, return on ad spend and budget changes.

## Your campaigns

When you start a campaign, the agent names it and sends you a private link to the campaign page on your computer. You can rename the campaign there. The list shows which items still need your review. You don't need a Telos account.

Open a campaign to see how your work will look in each placement. Previews cover reels, shorts, TikTok videos, stories, feed posts, slides, a Google search result, display ads and a ChatGPT card.

Switch between mobile and desktop or light and dark mode. On mobile, turn on safe areas to see where buttons and captions might cover your work. Desktop previews show the ad inside the platform's page. Facebook stories only run on phones, so they always use the phone preview. Look for cropped images and cut-off text. The counters show each platform's published limits.

Edit the copy, replace an image or video, or reorder the slides. For each placement, approve the work or request changes. Once you've reviewed them all, the agent continues automatically. It waits about 25 minutes. If you need longer, tell it when you're done.

Open **Placements** to turn off an entire platform or just one format, such as Instagram stories. You can turn it back on later.

### Who makes the images and videos

If your assistant has an image tool, as Codex and ChatGPT do, it uses that tool. Otherwise, Telos can generate the images. Telos handles all generated videos. You can skip Telos and supply your own images and clips.

Try “Turn this static ad into three video concepts.” Your assistant loads the bundled [Video Ad Creative skill](src/campaign_mcp/writing_skills/video-ad-creative/SKILL.md) through `load_writing_skill`. Choose a direction and review a timed storyboard. Once the video is ready, compare it with the original ad using one campaign metric.

For a product Reel, try “Open with my existing ad, show how to find pricing in the product, then close with the link.” The assistant also loads [Hook + Demo](src/campaign_mcp/writing_skills/hook-and-demo/SKILL.md) to plan a real screen recording, edit it and show you a private preview. It uses the recording and rendering tools available on your system or footage you supply.

Before generating a video, the assistant asks what should happen and waits for your answer. If you start from an image, explain what should move and what should stay still. If you've already described the action, the assistant confirms it. You'll approve the cost separately.

The local app uses your active Telos CLI workspace. Check it with `telos account status`. If needed, run `telos account login --scope inference:write` once. Signing in through a browser alone doesn't grant CLI access.

Each tool call checks the current sign-in without saving a second copy of your credential. If you set `CAMPAIGN_MCP_TELOS_API_KEY`, it takes precedence. Custom origins require this key. Sandboxes never read your CLI sign-in.

The agent shows you the estimated cost before you approve a batch. Telos charges your balance and saves the finished files on your computer.

To import files or open the board yourself, run the commands you need below.

```sh
uv run campaign-mcp import-ad-image /path/to/post.png
uv run campaign-mcp import-ad-video /path/to/reel.mp4
uv run campaign-mcp board
```

You can import MP4, MOV or WebM videos up to 200 MiB. Your local Distribution Factory folder holds the media and campaigns. The private link opens only in a browser on your computer.

Previews are approximate. The agent tells you which placements it can create and which ones you'll need to post yourself. Approving a preview only signs off on the creative. Creating the ad requires the separate approval below.

The file `src/campaign_mcp/placements.json` lists each platform's published limits, the source page and the date it was checked. TikTok and YouTube don't publish numerical safe areas, so the previews estimate them.

## Check creative references before making ads

Before writing copy, generating images, preparing a preview or creating an ad (even a paused copy), the agent looks for two references. It needs a usable `DESIGN.md` and a working example of the advertiser's landing page.

The agent checks the brand library with `get_brand_design`, then looks in the project and any references you've shared. If a reference is missing or unusable, it asks you for it. If you can't supply it, the agent checks your public marketing site unless you've declined browsing. It asks for the URL only if it doesn't already have it. Work on the ad starts once both references are ready.

By default, the agent expects a new ad to have a landing page. If you haven't requested one or given a destination, it asks once whether to build one, along with any questions about missing references.

Use `save_example_landing_page` to save a verified URL or absolute local path beside the brand's `DESIGN.md`. The page can stay on your computer. Publish it only when requested.

## Prepare a shared ad preview

Import the original image and any variations into the local preview store. Pass the image IDs it returns to the MCP tools.

```sh
uv run campaign-mcp import-ad-image /path/to/minimax-m4.png
```

Call `prepare_ad` with the shared image, headline, description, destination URL, countries and audience brief. For each account, specify the format, exact audience and which campaign or group to create or reuse. You can vary images and headlines by platform.

Show the JSON preview and render the images with `ad_preview_image` before asking the advertiser to review them. On Reddit, `reddit_ads_list_ad_groups` shows the targeting for existing groups.

Supply the plain destination URL. Each platform gets a link with `utm_source`, `utm_medium`, `utm_campaign` and a `utm_content` value that identifies the hook and ad, such as `discount-3f9a1c20`. The app preserves existing tags. A paused copy of a Reddit ad keeps its original link.

To trace a signup back to an ad, match its `utm_content` to a link in `list_ad_drafts`.

In an interactive terminal, enter the draft ID, revision and platforms you want to approve. The command shows each proposal and asks you to confirm.

```sh
uv run campaign-mcp approve-ad DRAFT_ID REVISION reddit meta google linkedin
```

Check approvals with `ad_preview_status`. To edit a preview, call `prepare_ad` with the draft ID and expected revision. If an edit changes what the app will send to a platform, you'll need to approve that platform again. The local configuration directory holds previews, imported images and approvals.

For an existing Reddit post and audience, use the Reddit copy tools above to make a paused ad. Uploading new creative is a separate step.

## Create a paused Google Responsive Display ad

Connect your ad account using the [Google Ads setup](#google-ads-in-campaign-mcp)
or the [hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude).

Choose `Responsive Display` in the Google preview. Propose a new campaign and ad group with an average daily budget in the account currency, such as `CAD 10/day`.

Set the audience to `{"location_mode": "presence", "optimized_targeting": false}` and list the countries in the shared brief. Supply `business_name` and `long_headline`. In `extra_creative`, enter the approved asset IDs as `landscape_image_id` and `square_image_id`. Include both images in the Google variant's image list.

Call `google_ads_create_paused_ad` with the draft ID and revision. By default, this call only validates the preview. Review and approve that exact version, then call again with `validate_only=false`.

One Google Ads API request creates the campaign, ad group and ad, all paused. Distribution Factory checks all three statuses, the location settings and the destination. If the connection fails, retry with the same preview so the tool can check for an existing campaign first.

## Use Ads Manager when an MCP action is unavailable

When you connect, Distribution Factory gives your agent instructions to try the platform's MCP tools first. If a step is missing, the agent can use its browser to open the platform's official Ads Manager. For example, it can upload a Google creative through MCP and attach it to the ad in Google Ads Manager.

The agent needs browser access and any required approvals. It must keep the account, creative, targeting, budget and requested draft or live status unchanged. If a request might have succeeded, check the platform before retrying. Verify the result there afterward.

## Build a landing page from a reference site

The first time you build a landing page, Distribution Factory uses the GitHub CLI (`gh`) to download a pinned version of the [Impeccable skill](https://impeccable.style/docs/new-work/). It verifies the archive checksum and saves a copy in your profile for future pages.

Use the skill and the brand's `DESIGN.md` to build a page that delivers what the ad promises. If the audience, hook, offer, main action or destination is unclear, ask a specific question before drafting. Keep the copy short.

1. Open with the hook, a background image and the main call to action (CTA).
2. Give visitors the details they need in one short section.
3. Close with a banner that repeats the same CTA.

Check that visitors can read the text over the image. Test the CTA on desktop and mobile.

Every page needs to track signups. The agent checks what your site already tracks and fills in the gaps. It carries the link tags and click ID to the signup form and saves them with the account. With the visitor's consent, your server reports signups and first payments through each platform's conversion API.

The agent lists any access tokens you'll need to add to your server settings. If you can't change the server code, it uses link tags and the platform's browser tag. This can miss some signups.

Give the agent your brand, the goal of the page, the project where it belongs and a reference URL. It calls `get_brand_design` with a consistent brand identifier such as `telos`. If there's no saved design, it checks the reference site at desktop and mobile sizes. It uses `save_brand_design` to record the URL, design patterns and anything it couldn't verify.

The Markdown file lives at `$XDG_CONFIG_HOME/campaign-mcp/brands/BRAND/DESIGN.md` (default `~/.config/campaign-mcp/brands/BRAND/DESIGN.md`). The `save_brand_design` tool won't overwrite an existing file. Edit the file directly to revise it.

### Add the page to an existing marketing site

Start with the closest campaign or marketing page in the project. Follow the project's instructions and routing or content configuration to choose the file location and URL. Check that the URL is free and follow the site's conventions for language, navigation and indexing. If the project doesn't make the site or URL clear, ask.

Reuse the site's layout, sections, design tokens, buttons and forms. Use its metadata and tracking helpers where needed. Run the project checks and open the new URL directly on desktop and mobile. Share the file location and preview URL for review. Once the user approves publication, follow the site's normal deployment process.

Try “Build a landing page for our MiniMax campaign in this project. Use brand `telos` and https://telosplatforms.com/ as the reference.”

## Distribution Factory research

Tell your agent “Track inference pricing and new model releases for campaigns” to save both topics alongside the ones you already track. You can save topics and read existing findings without an account or provider keys.

By default, the app keeps topics and findings in `~/.config/campaign-mcp/research.sqlite3`. To use another profile directory, set `XDG_CONFIG_HOME` to the same value for the MCP process and the worker.

### Monitor a website

Open **Website setup → Monitoring** or ask your agent during setup. Choose the checks for each website and turn monitoring on. The first report runs at the next scheduled time, either 11 AM or 4 PM Toronto time. The schedule follows daylight saving time.

**Run now** queues an extra check without moving the next one. **Pause** keeps your history. Saving topics, turning on daily discovery, using HARO or granting ad permissions won't start monitoring.

| Frequency | Evidence |
| --- | --- |
| Both reports | Research and social leads, comments with sources, open HARO requests that match your topics and their deadlines |
| Daily | Up to six competitor pages and pricing leads, AEO/GEO, twelve rotating publisher candidates for backlinks and article inclusion, ad performance |
| Weekly | Saved competitor ad signals, up to eight website pages for content briefs and basic HTML checks |

The first report gives you a baseline. Later reports show what's new, what carried over, how the sample changed and which checks failed or couldn't run. A change in search results or page text alone doesn't prove a price change. A missing or blocked link doesn't mean you've lost a backlink. The competitor worker refreshes eligible saved ads separately.

**ChatGPT Search**

Only answers you've observed count toward AI visibility. For automated checks, sign in to Telos in **Wallet** and authorize ChatGPT. Open **Monitoring → Edit checks → AEO/GEO → ChatGPT Search via Telos**. Review the recurring API cost before saving. Each batch checks up to three questions that are due. Each answer stays current for seven days.

Check **AEO/GEO → Engines** to see why a check paused. Open **History** for earlier answers. See [pricing and setup](VISIBILITY.md#optional-chatgpt-search-through-telos).

**HARO**

For local HARO checks, leave the board running with your feed connected and self-managed HARO enabled. The check records counts only. It won't scan your email, publish, send outreach, spend money or change ads.

**Open source**

You can check public pages and read saved evidence without keys. Leave the local board, MCP server or research worker running. An external scheduler can call `campaign-mcp research-due` with the same profile. If you miss several scheduled checks, the app catches up in one run. The app alone can check website reports. Standalone topic searches and daily discovery need the research worker.

Turn on live ad reports separately for each local platform. Reports include **all** connected accounts on that platform, grouped by currency. They don't assign account totals to a specific website.

**Optional AI search**

You can use one local Codex or Claude Code search per report for the web categories you select. The client must be on the worker's PATH, signed in to a subscription and able to search the web. It receives the public website, brand, topics, competitors, date and selected categories. Each search counts toward your plan limits.

If sign-in or search fails, the report shows a gap. The worker won't switch to a metered API. For standalone topic searches, use `set_campaign_research_topic(topic, source="codex")` or `source="claude"`. Each topic gets a separate search. Existing jobs keep their settings until you change them. The `providers` source uses the keys described below.

**Hosted Telos**

The hosted MCP worker keeps each owner's data separate in persistent storage. Choose `managed` to use Telos research credentials or `public` to use saved evidence and public sources alone. Operators can turn on the public HTTPS reader with `CAMPAIGN_MCP_MANAGED_PUBLIC_READS=1` and authorize [AI collectors](VISIBILITY.md) separately.

Server jobs never use your personal CLI login, inbox or ad permissions granted for an individual request. The older direct Telos research API handles topics only. Use the MCP endpoint with persistent storage for hosted website reports. Choosing Telos in a local board leaves that board's reports and credentials on your computer.

**Monitoring tools**

After Website setup, call `configure_monitoring(website, enabled=True)`. You can also specify `categories`, `source`, `engines`, local `platforms` and `run_now`.

Use `monitoring_report(website, limit=8)` to check settings, coverage, sources, actions and history. Each site keeps its latest 60 reports in the owner's workspace. You can retrieve up to 30 at a time. Without filters, `list_campaign_opportunities` also includes each website's latest report summary for the requested period.

### Run local searches with your own keys

Save each key in **Connectors → Open source → Other connectors**. The local worker reads them when it makes a request. You can also use a secret or service manager to pass `XAI_API_KEY` and `PERPLEXITY_API_KEY` as environment variables only to the trusted research process below.

Keep keys out of chat, the repository, the agent's MCP configuration and any shell you use to launch the coding agent. The worker sends your topic to both providers. Grok searches X and evaluates the evidence. Perplexity searches Reddit and news.

#### Start the worker with hidden prompts

On macOS or Linux, open a terminal outside Codex or Claude Code. Go to the repository where you ran `uv sync`. Paste the block below and enter each key when prompted.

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

The prompts hide your input and stop if they can't do so. Your shell history won't contain the keys. Only the worker receives them in its environment. The agent can still read findings from the shared Campaign profile.

Leave the computer awake for the **11 AM and 4 PM Eastern** runs. The worker can catch up after a missed run. Press Ctrl+C to stop it.

For a single run, replace `research-worker` with `research-now` in the block above. To search just one saved topic, use `research-now --topic "inference pricing"`.

A separate terminal limits which processes inherit the keys. If your agent has shell access under the same OS user, isolate the worker, its executable code and its secrets from that user for stronger protection. To let your agent start searches while the keys stay on the server, use [Telos-managed research over browser OAuth](#instinct-with-telos-managed-storage).

### Persistent sandbox storage

Set `CAMPAIGN_MCP_SANDBOX_FILE` to an absolute path on your persistent sandbox disk. Use the same path for `serve`, draft commands and research. This SQLite file holds topics, findings, brand references, drafts and their images. Leave the setting unset to use the usual profile files.

Schedule `campaign-mcp research-due` with the same setting at 11 AM and 4 PM in `America/Toronto`. The command searches topics that are due and skips any already running. An external scheduler can wake the sandbox before calling it. Website checks can run without provider keys. Live web searches need an active research source.

### Instinct with Telos-managed storage

Instinct and other MCP clients connect to Telos over OAuth. Local and hosted installations share a tool catalog. The hosted endpoint lists only the tools your account and environment can use.

The first Campaign request calls `setup_campaign` to create or open your private SQLite file. Saving a topic schedules the first search. The worker checks that file at 11 AM and 4 PM in `America/Toronto` and runs searches even when your chat is closed.

Ask Instinct to run research now to queue every saved topic, or name just one. The worker saves results in the same file, tracks the status of each manual run and leaves the daily schedule unchanged.

Telos identifies your account to the private worker. The worker uses a persistent Railway volume and Telos's xAI and Perplexity credentials. Your client can check the schedule and status and read saved topics and opportunities through the same gateway.

### Optional Telos hosting

For a coding agent, connect to the [hosted Distribution Factory over OAuth](#shared-distribution-factory-in-galileo-instinct-and-claude). Use the settings below only if a trusted local MCP process needs to call the Telos research API directly.

Set `CAMPAIGN_MCP_RESEARCH_BACKEND=telos` in the MCP process to use your Telos account's topics, storage and schedule. Your CLI sign-in needs `automations:read` to read data and `automations:write` to make changes. You can also supply `CAMPAIGN_MCP_TELOS_API_KEY` with those permissions through the process's secret store.

Set `CAMPAIGN_MCP_TELOS_URL` if you use a different Telos origin. Each backend keeps its own topics and findings.

## Shared Distribution Factory in Galileo, Instinct, and Claude

Use the same Telos Distribution Factory URL and Telos account in each client.

- In Galileo, choose the **Distribution Factory** connector.
- In Instinct, connect to the remote MCP directly or run `campaign-mcp serve-instinct`. Set `CAMPAIGN_MCP_INSTINCT_MCP_URL` to the endpoint and `CAMPAIGN_MCP_INSTINCT_TOKEN_FILE` to the path to your token file.
- In local Claude, add the Telos URL as an HTTP MCP connection and approve access in your browser.

The full connection grants `campaign:read`, `campaign:research`, `campaign:preview` and `campaign:ads`. If you previously granted read-only access, you'll need to approve the new permissions.

Find an existing draft with `list_ad_drafts`, create a proposal with `prepare_ad` or save a Reddit copy with `reddit_ads_preview_paused_copy`. Open the returned `review_url` in Telos to check the creative and approve the exact revision for the platforms you select.

You can then ask any connected client to create the approved paused ad on Google, LinkedIn or Reddit. The ad provider asks for write access separately. The standalone stdio profile still uses local storage.

### Private service

Run `campaign-mcp serve-http` to serve the shared catalog at `/mcp`. The Dockerfile uses the same entry point.

- Set `RAILWAY_VOLUME_MOUNT_PATH` to the persistent volume mount. Each Telos user gets a private file there.
- Configure `PORT` (default 8000) and a random `CAMPAIGN_REPORTING_SERVICE_KEY` of at least 32 characters.
- Set `GOOGLE_ADS_DEVELOPER_TOKEN` if your Google Ads deployment requires it.

Run this service on a private network behind a trusted gateway. The gateway authenticates users, verifies access and sends the service key as a bearer credential.

For a reporting request, send only the provider grants that user needs in `X-Campaign-Grants`. Encode a JSON object keyed by provider as URL-safe base64. Each entry contains `access_token`, `expires_at` (Unix seconds) and `scopes` (a list of strings). The service uses these values only for the current request.

Use HTTPS or encrypted private networking. Keep credential headers out of request logs. The local stdio entry point continues to use your local profile.

## License

Distribution Factory uses the [MIT License](LICENSE). The creative board includes Lato under the [SIL Open Font License](src/campaign_mcp/board/fonts/OFL.txt).
