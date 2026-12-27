<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="src/campaign_mcp/board/brand/horizontal-on-dark.svg">
    <img src="src/campaign_mcp/board/brand/horizontal-on-light.svg" width="464" alt="Distribution Factory by TelosPlatforms">
  </picture>
</h1>

Use Codex or Claude Code to find out what buyers ask and which brands AI recommends. Draft ads and build landing pages that match your site.

<picture>
  <source media="(max-width: 640px)" srcset="docs/images/feature-map-mobile-v2.svg">
  <img src="docs/images/feature-map-v2.svg" alt="Distribution Factory covers advertising, buyer and competitor research, content and PR, and landing pages. Build pages in your brand’s style, test them on phones and desktops, and track signups and first payments. All four areas share website setup, connectors and a wallet.">
</picture>

Distribution Factory is an open-source MCP server that runs on your computer. You can audit a website and draft a campaign without a Telos account or an ad account.

## Quick start

Already installed? [Enable automatic worker updates for Claude Code and Codex](docs/worker-updates.md).

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git, then run these commands in a terminal. uv can install Python 3.11 or later for you.

```sh
git clone https://github.com/telosplatforms1/campaign-mcp.git
cd campaign-mcp
uv sync
```

From the same directory, run the command for your client.

**Codex**

```sh
codex mcp add distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
```

**Claude Code**

```sh
claude mcp add --scope user --transport stdio distribution-factory -- uv --directory "$PWD" run campaign-mcp serve
```

## Start Distribution Factory

Open a new chat and paste this prompt.

```text
Start Distribution Factory
```

Claude Desktop and Codex open the private setup page in your default browser. If the browser stays closed, use the link in chat on the same computer.

- **Sign in with Telos** starts read-only access. Choose each account separately in Connectors. If you're signed in, choose **Continue with Telos**.
- **Set up apps locally** opens the open-source setup guides for your own developer apps and API keys. If Telos is active, sign out in Connectors before using local credentials.

Enter your website in the onboarding chat to start a free one-time audit immediately. The audit includes past ad performance from available brand data and public ads from your three closest competitors. You can skip either review or ask to skip browsing. Paid checks and recurring monitoring require separate approval.

Return to chat after choosing. The assistant checks for your choice for up to two minutes. If it stops waiting, reply that you're ready.

Run `uv run campaign-mcp board` to review your work in a browser. You approve publishing and ad spend separately.

## What to try next

| Ask your agent | Guide |
| --- | --- |
| Start Distribution Factory Autopilot | [Autopilot and budgets](docs/autopilot.md) |
| Which questions suggest someone is ready to buy? | [Buyer intent](docs/discovery.md#buyer-intent) |
| Which ads are my competitors still running? | [Competitor research](docs/competitors.md) |
| How will this ad look on a phone? | [Campaign previews](docs/campaigns.md#your-campaigns) |
| Build a page in my site's style for this ad. Test the signup button on mobile and desktop. | [Landing pages](docs/campaigns.md#build-a-landing-page-from-a-reference-site) |
| Which campaigns led to sales? | [Ad performance](docs/reporting.md) |

[All guides](docs/README.md) · [Setup](docs/getting-started.md) · [Connect ad accounts](docs/ad-accounts.md) · [Automations](docs/automations.md) · [Monitoring and costs](docs/monitoring.md#monitor-a-website) · [MIT license](LICENSE) · [Lato license](src/campaign_mcp/board/fonts/OFL.txt)

## Test onboarding from scratch

Ask the local Distribution Factory server to “reset df” or run
`uv run campaign-mcp reset` from the same installation. Each reset selects
a new empty profile shared by local clients using that Python environment.
The stdio connection stays open while its worker changes. Old setup links expire
and pending calls can be interrupted. Finish any live operations first.
Servers running a version from before this feature need one reconnect.

Ask to “Start Distribution Factory” in a new chat to exclude earlier messages.
After Telos sign-in the new profile stores a private, expiring read token for
connector setup. The local server only uses it to list connector status, begin
consent and check completion. Previous campaign history, wallet access and
remote research remain unavailable. Choose **Connect** for hosted OAuth,
or use the Telos key form for ChatGPT Ads. Provider approvals are real.
Choose **Open source** only for local app credentials.

Use `uv run campaign-mcp reset --status` to check the selection and
`uv run campaign-mcp reset --restore` to return to each client's usual setup.
Previous profiles are retained. Standalone boards pick up the selection at
launch. Separate hosted connectors, browser sessions and chat memory are
outside the local profile.
