[Distribution Factory](../README.md) / [Guides](README.md)

# Ad account setup

[Account options](#two-ways-to-connect-ad-accounts) · [Google Ads](#connect-google-ads) · [ChatGPT Ads](#connect-chatgpt-ads) · [LinkedIn](#connect-linkedin) · [Reddit](#connect-reddit-ads) · [TikTok](#connect-tiktok-ads) · [X and Meta](#connect-x-ads-and-meta-ads)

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

Run `uv run campaign-mcp login --provider meta`. Add `--read-only` to skip ad management. Meta doesn't issue a refresh token, so sign in again when access expires. The [hosted Distribution Factory](hosting.md#shared-distribution-factory-in-galileo-instinct-and-claude) uses Telos's Meta app.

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

## Connect ChatGPT Ads

Create an Advertiser API key in Ads Manager settings. Each key belongs to one ad account. See [OpenAI Ads authentication](https://developers.openai.com/ads/api-reference/authentication).

**On your computer**, save the key in **Connectors → Open source → ChatGPT Ads → Setup**. If you're running a service, use your secret store to pass `OPENAI_ADS_API_KEY` to the trusted local Distribution Factory process.

Check the connection with `uv run campaign-mcp status --provider openai` in a process that has the same key, or call `openai_ads_auth_status` from your MCP client. Use `openai_ads_list_inventory` to list campaigns, ad groups and ads. Use `openai_ads_get_performance` to see how they ran. Once you add the key, ChatGPT Ads appears in the standard summary. Run `uv run campaign-mcp summary --platform openai` to see just that account.

If you use [hosted Distribution Factory](hosting.md#shared-distribution-factory-in-galileo-instinct-and-claude), ask your assistant to connect ChatGPT Ads. Open the link and enter the key on the signed-in Telos page. Never paste it into chat. Telos verifies the key with ChatGPT Ads, stores it encrypted under your account and passes it only to the hosted service. Creating a paused ad follows the same approval process as on other platforms.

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
