# Distribution Factory

Use Codex or Claude Code to find out what buyers ask, see which brands AI recommends and preview ads before you spend money.

<picture>
  <source media="(max-width: 640px)" srcset="docs/images/feature-map-mobile.svg">
  <img src="docs/images/feature-map.svg" alt="Distribution Factory groups campaigns and ad performance under Advertising, AI visibility and buyer intent under Research, and landing pages, backlinks and HARO under Content and PR. Website setup, connectors and the wallet are shared.">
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

Open a new chat and replace the example URL with yours.

> Audit https://example.com. Which buyer questions does my site leave unanswered? Pick one and draft an ad for it.

Run `uv run campaign-mcp board` to review your work in a browser. You approve publishing and ad spend separately.

## What to try next

| Ask your agent | Guide |
| --- | --- |
| Which questions suggest someone is ready to buy? | [Buyer intent](docs/discovery.md#buyer-intent) |
| Which ads are my competitors still running? | [Competitor research](docs/competitors.md) |
| How will this ad look on a phone? | [Campaign previews](docs/campaigns.md#your-campaigns) |
| Which campaigns led to sales? | [Ad performance](docs/reporting.md) |

[All guides](docs/README.md) · [Setup](docs/getting-started.md) · [Connect ad accounts](docs/ad-accounts.md) · [Monitoring and costs](docs/monitoring.md#monitor-a-website) · [MIT license](LICENSE) · [Lato license](src/campaign_mcp/board/fonts/OFL.txt)
