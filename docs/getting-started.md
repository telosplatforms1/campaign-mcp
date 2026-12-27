[Distribution Factory](../README.md) / [Guides](README.md)

# Getting started

[Install](#install-locally) · [Connect your client](#add-the-mcp-server) · [Local board](#local-app) · [Optional credentials](#credentials-and-tools-for-optional-features)

Use Distribution Factory with Codex or Claude Code to research competitors, plan campaigns and preview ads. Once a campaign runs, you can ask how it performed. You can also check which brands AI recommends when buyers compare products like yours.

[Install the open-source MCP server](#install-locally) on your computer. Codex and Claude Code run it locally over stdio. Your brand files and drafts stay local. You don't need a Telos account.

When you're ready to [connect ad accounts](ad-accounts.md#two-ways-to-connect-ad-accounts), use your own developer apps or sign in through Telos for free. Telos handles the developer apps and keys for you, except for ChatGPT Ads, which requires your own API key.

## What the website audit reads

When you enter your website during onboarding, the assistant starts a free one-time audit without another confirmation. You can ask to skip browsing. Paid checks and monitoring stay off unless you enable them. The assistant calls `audit_website`
to check the homepage, navigation, footer, sitemaps and links inside product pages.
It samples up to 24 pages, prioritizing products, audiences, pricing, customers,
comparisons and documentation. The reader uses HTTPS, stays on the same host or
its www alias, respects robots.txt and skips sign-in pages. It reads static HTML.
JavaScript-only pages may need browser review.

`get_brand_profile` includes the dated sources, text excerpts, duplicates and
gaps in `WEBSITE.md`. A homepage alone cannot complete the audit if other pages
were discovered. Ask for a refresh to repeat discovery. A failed refresh keeps
the last successful report. In the local app, use **Website setup** to read a new
site, skip reading, or refresh an existing site. Hosted reads require
`CAMPAIGN_MCP_MANAGED_PUBLIC_READS=1` on the host.

## Ad research during onboarding

The first audit includes two reviews by default. You can skip either one or request setup only.

- **Previous ad performance** covers the last 30 completed days unless you specify another period. The assistant uses saved results, exports and existing reporting access for your brand. It labels older data and flags missing accounts. You can finish onboarding without signing in.
- **Competitor ads** covers current and past ads from up to three close competitors. The assistant separates saved examples from public library findings and reports any gaps. Public ads alone cannot establish profitability.

Neither review changes ads, spends money or schedules recurring checks.

## Install locally

Already installed? [Enable automatic worker updates for Claude Code and Codex](worker-updates.md).

You'll need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and either Codex or Claude Code. If you don't have Python 3.11 or later, uv can download it for you.

```sh
git clone https://github.com/telosplatforms1/campaign-mcp.git
cd campaign-mcp
uv sync
```

To look up competitors' Google ads, Distribution Factory opens a fresh browser session that leaves your personal profile alone. If you have Chrome, you're ready. Otherwise, run `uv run python -m playwright install chromium` in the repository. On Linux, use `uv run python -m playwright install --with-deps chromium` to install the system libraries too.

### Add the MCP server

From the repository directory, run the command for your client. `$PWD` gives your client the full path so it can launch Distribution Factory from any project.

**Codex**

```sh
codex mcp add distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
```

**Claude Code**

```sh
claude mcp add --scope user --transport stdio distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
```

Open a new chat and ask **“Audit my website https://example.com.”** You can also run the **Get started** prompt (`/mcp__distribution-factory__get_started` in Claude Code).

The assistant reads your public site with its web tools. It saves notes on your product, audience, competitors and brand, records design details and flags anything it couldn't verify.

If you know which setup you want, mention **Telos** or **Open source** in your first message. The assistant remembers that preference for this website. To change it, ask the assistant or open **Website setup → Edit → Connector preference**. This only changes the setup instructions. Your sign-ins, permissions and research backend stay the same.

The first review covers how your site appears in AI answers, what to write next and where competitors get mentioned. It also covers research signals, potential backlinks, article inclusion and optional HARO requests. You'll see how private campaigns, drafts, ad performance and Connectors work, along with one improvement to try. You don't need an ad account or paid subscription for this review.

The agent turns your website topics into questions and content briefs. Only topics you ask it to monitor appear in **Research signals**. Daily discovery and HARO start out turned off.

A page audit alone can't tell you whether AI engines mention your brand. Use Wallet if you want to pay for live ChatGPT checks. The welcome message lists the status of the local competitor worker separately. While the app runs, that worker can refresh eligible ads you've saved.

For an ad campaign, you can connect accounts, share an export or skip sign-in. The assistant can [review past campaigns](reporting.md#learn-from-past-ads) and suggest [a test](campaigns.md#find-and-test-wedges). You still decide whether to publish, contact anyone or spend money.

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

## Local app

After installation, run `uv run campaign-mcp board`. In **Website setup**, enter your brand's public name, topics and competitors. Use the site picker to switch websites. If you change a research profile, the app starts a new series of visibility measurements so you can still review the earlier results separately.

The onboarding report includes an **Open Distribution Factory dashboard** link. It opens Campaigns on this computer. Use the sidebar to see Ad performance, Competitor research and Website setup. The link works while the server is running. After a restart, ask for a fresh dashboard link.

- **AEO/GEO** shows which questions you've checked, which engines answered and what they cited. When you record an answer, its external citations appear in **Backlinks**. Results from local models stay separate. Use **Monitoring** to schedule ChatGPT Search.
- **Wallet** shows your Telos balance and recent transactions. **Add credits** opens the same checkout and auto-reload settings you use in Telos.
- **Backlinks** separates potential links from verified ones. In **Article inclusion**, you can review publisher evidence or paste public HTML for analysis.
- **Content** turns topics into briefs and checks saved copies of public pages offline. **Competitor research** lets you compare which answers mention each brand, revisit audited pages and open saved competitor ads.
- **Ad drafts**, **Ad performance** and **Research signals** show saved work. Drafts, past campaigns, competitor ad boards and research signals are available across your local profile. The app matches ad results by brand.
- **HARO inbox** is optional. Opening a report won't read your mail, query an engine, publish anything, contact anyone or start a schedule.

## Credentials and tools for optional features

| Feature | What you need |
| --- | --- |
| Reddit inventory, reporting, and paused ad copies | A [Reddit Ads developer app](ad-accounts.md#connect-reddit-ads), its client ID and secret, and access to the ad account. Request write access for paused copies. |
| LinkedIn inventory | A [LinkedIn Advertising API app with native OAuth and PKCE](ad-accounts.md#connect-linkedin), its client ID, and access to the ad account. |
| LinkedIn performance reporting | `r_ads_reporting`, requested by default locally and through the [hosted Distribution Factory](hosting.md#shared-distribution-factory-in-galileo-instinct-and-claude). |
| New LinkedIn Single Image Ads | `rw_ads` and `w_organization_social`, requested by default locally and through the [hosted Distribution Factory](hosting.md#shared-distribution-factory-in-galileo-instinct-and-claude), as a LinkedIn member with the required Page role. |
| Google Ads inventory, reporting, and paused ad creation | A desktop OAuth client in an enabled Cloud project, or [Google Application Default Credentials](ad-accounts.md#connect-google-ads) with the optional `google` dependency. |
| ChatGPT Ads inventory, reporting and paused ad creation | An [Advertiser API key](ad-accounts.md#connect-chatgpt-ads) for the ad account. Use a read-only key for reporting or a key with write access for creating ads. |
| X Ads and Meta Ads through their own Ads MCP servers | [Browser consent for the ad account](ad-accounts.md#connect-x-ads-and-meta-ads). X needs your own X app in `X_ADS_CLIENT_ID`. Meta needs your own Meta app in `META_ADS_CLIENT_ID`. |
| Fetching new research or running the local research worker | Your own xAI and Perplexity keys in Connectors or the [research process environment](monitoring.md#run-local-searches-with-your-own-keys). |
| Loading the landing-page design skill | GitHub CLI (`gh`) and network access for the [first Impeccable download](campaigns.md#build-a-landing-page-from-a-reference-site). The verified copy is cached locally. |
| Ad accounts [through Telos](ad-accounts.md#two-ways-to-connect-ad-accounts) | A Telos account, plus access to the ad accounts you connect. |
| Research through the hosted Distribution Factory | A [Telos account and browser OAuth](hosting.md#instinct-with-telos-managed-storage). The hosted worker uses Telos's provider keys. |
| Direct access to the Telos research API from a trusted local process | A [Telos account API key](hosting.md#optional-telos-hosting) with `automations:read` and `automations:write`. |
