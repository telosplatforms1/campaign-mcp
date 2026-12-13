# Distribution Factory

An open-source (MIT) MCP server for campaign planning, ad previews, research,
and ad-platform reporting. Codex and Claude Code launch it locally over stdio.
It needs no Telos account: your brand files, drafts and ad platform sign-ins
stay on your machine. [Telos hosting](#two-ways-to-connect-ad-accounts) is an
optional shortcut that skips registering your own platform developer apps.

## Install locally

Install Git, [uv](https://docs.astral.sh/uv/getting-started/installation/), and
either Codex or Claude Code. Distribution Factory requires Python 3.11 or later. uv can
download a compatible Python if you need one.

```sh
git clone https://github.com/telosplatforms1/campaign-mcp.git
cd campaign-mcp
uv sync
```

### Add the MCP server

From the checkout, run the line for your client. `$PWD` supplies the absolute
path so the client can launch Distribution Factory from any project.

```sh
codex mcp add distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
claude mcp add --transport stdio distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
```

Open a new chat and start with a brand audit: run the **Get started** prompt
(`/mcp__distribution-factory__get_started` in Claude Code) or ask **“Audit my website
https://example.com.”** With your permission, the assistant reads the site with
its own web tools and saves five documents for the brand: `PRODUCT.md` (what it
does and its features), `CLIENTS.md` (who it sells to), `COMPETITION.md`
(competitors and a feature comparison table), `BRAND.md` (brand type, tone,
topics and themes) and `RESEARCH.md` (suggested topics to track). It also saves
a `DESIGN.md` if the brand has none. After the audit it proposes a wedge, the one
buyer, problem and offer to win first, or asks you for one when the site does
not make it clear. Once you agree, it is saved in `HYPOTHESIS.md` as [a test](#find-and-test-wedges) and guides later
campaigns. It then suggests topics that fit the wedge, asks which to track, saves your picks as [research topics](#distribution-factory-research)
and marks them in `RESEARCH.md`. Saving topics needs no keys; fetching results
needs your own `XAI_API_KEY` and `PERPLEXITY_API_KEY`. If you have run ads
before, paste their results or share an export to see [which taglines
worked](#learn-from-past-ads). It then asks you to connect your ad accounts
with your own platform apps, and mentions Telos as an optional shortcut. The
audit itself needs no ad accounts, only an assistant that can browse the web.

### Pick up where you left off

Open a new chat and say **“Let's continue with Distribution Factory.”** It looks up
your saved brands, says what is done and offers the next step, without asking for
your website again. With several brands, it asks which one. It notes each choice in the brand's `PROGRESS.md`,
including a half-finished campaign, and keeps a wedge you are still discussing as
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
| Google Ads inventory, reporting, and paused ad creation | The optional `google` dependency, [Google Application Default Credentials with the Ads scope](#connect-google-ads), and access to the ad account. |
| ChatGPT Ads inventory, reporting and paused ad creation | An [Advertiser API key](#connect-chatgpt-ads) for the ad account. Use a read-only key for reporting or a key with write access for creating ads. |
| X Ads and Meta Ads through their own Ads MCP servers | [Browser consent for the ad account](#connect-x-ads-and-meta-ads). X needs your own X app in `X_ADS_CLIENT_ID`. Meta needs your own Meta app in `META_ADS_CLIENT_ID`. |
| Fetching new research or running the local research worker | Your own `XAI_API_KEY` and `PERPLEXITY_API_KEY` in the [research process environment](#run-local-searches-with-your-own-keys). |
| Loading the landing-page design skill | GitHub CLI (`gh`) and network access for the [first Impeccable download](#build-a-landing-page-from-a-reference-site). The verified copy is cached locally. |
| Browser sign-in links from `connect_ad_accounts` | A Telos account and the [hosted Distribution Factory](#shared-distribution-factory-in-galileo-instinct-and-claude), plus access to the ad accounts you connect. |
| Research through the hosted Distribution Factory | A [Telos account and browser OAuth](#instinct-with-telos-managed-storage). The hosted worker uses Telos's provider keys. |
| Direct access to the Telos research API from a trusted local process | A [Telos account API key](#optional-telos-hosting) with `automations:read` and `automations:write`. |

## Two ways to connect ad accounts

A local install connects with your own platform apps and keys. Ask your
assistant to connect ad accounts and `connect_ad_accounts` returns the steps
for each platform, such as `campaign-mcp login` or Application Default
Credentials. Grants stay in your local profile.

Optionally, the [hosted Distribution Factory over OAuth](#shared-distribution-factory-in-galileo-instinct-and-claude)
connects through Telos's platform apps instead, so you skip registering your
own. You sign in to Telos, approve
access at each platform, and the grants stay on Telos's servers for your Telos
account. Telos never hands those grants to a local install.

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
Distribution Factory does not install pixels or send conversions.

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

Create an Advertiser API key in Ads Manager settings and inject it as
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

For direct Google Ads access, install the optional Google dependency from the
checkout.

```sh
uv sync --extra google
```

Enable the Google Ads API in a Google Cloud project and configure Application
Default Credentials with the `https://www.googleapis.com/auth/adwords` scope.
For a production ad account, the project needs Explorer access or higher.
Make the credentials available to the MCP process and call
`google_ads_auth_status` to check the connection. [Google Ads credential
setup](https://developers.google.com/google-ads/api/docs/developer-toolkit/mcp-server)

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
   taglines based on `BRAND.md`. Pick one, edit it or write your own.
2. Choose one or more ad platforms. For slides, the agent shows a storyboard
   for your approval first. It makes one picture for the tagline, and once you
   accept it, makes the remaining graphics and opens a
   [creative board](#see-graphics-in-every-placement) so you can see, edit and
   approve each one as its platform would show it.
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

Paste results or share an export from any ad platform, and the agent saves each
ad's tagline, views, clicks, spend and conversions in a local SQLite table. The
table is created on first use and needs no keys, ad account or Telos account.
If an ad account is already connected, the agent offers to read past ads from
it. When a platform returns only an ad's name, the agent asks you for the
headline people saw.

Ask **“Which taglines worked?”** to rank them by tagline, hook, picture or wedge.
Distribution Factory does the ranking itself, separately for each platform, and
marks entries without enough data instead of naming a winner. A hook, picture or wedge
counts as better or worse only if that holds without any single ad. Lessons it can
support go in the What worked section of `BRAND.md`, which later campaigns use.

## See graphics in every placement

A creative board is a web page on your computer that draws each graphic in its
placement: reels, shorts and TikTok videos, stories, feed posts, slides, a Google
search result, display ads and a ChatGPT card. It needs no Telos account.

During a campaign the agent saves the board and gives you its link. On the page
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

To use Telos, set `CAMPAIGN_MCP_TELOS_API_KEY` in the environment that runs
Distribution Factory to a Telos key with the `inference:write` permission. The
agent shows the estimated cost and asks before it makes a set. Jobs are charged
to your Telos balance, and finished files are saved on your computer.

To add files or open the page yourself:

```sh
uv run campaign-mcp import-ad-image /path/to/post.png
uv run campaign-mcp import-ad-video /path/to/reel.mp4
uv run campaign-mcp board
```

Videos can be MP4, MOV or WebM up to 200 MiB. Images, videos and boards stay in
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
cannot provide it, ask whether to create it from their website and request the
website URL if needed. Continue with ads once both references are ready.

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

### Run local searches with your own keys

Store `XAI_API_KEY` and `PERPLEXITY_API_KEY` in your secret manager or service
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
runs outside the sandbox can wake it before invoking the command. The command
still needs a configured research provider connection to collect findings.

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
to use the Telos account's topics, storage, and scheduler. Set
`CAMPAIGN_MCP_TELOS_API_KEY` through that process's secret store using an
account key with `automations:read` and `automations:write`. Use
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
