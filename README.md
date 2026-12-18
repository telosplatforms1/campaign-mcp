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

[All guides](docs/README.md) · [Setup](docs/getting-started.md) · [Connect ad accounts](docs/ad-accounts.md) · [Monitoring and costs](docs/monitoring.md#monitor-a-website) · [MIT license](LICENSE) · [Lato license](src/campaign_mcp/board/fonts/OFL.txt)
