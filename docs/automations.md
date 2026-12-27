# Schedule Distribution Factory automations

Use the local MCP server with Codex or Claude Code. Read [model routing, usage reports and article approval](agent-routines.md) before upgrading a publishing workflow. For a first run, ask your agent to preview the plan.

> Show me the Distribution Factory automation plan for example.com. Use my current coding agent. Check what’s running already and preview the new schedule in my time zone. Leave everything off until I approve it.

## Get started

1. Install Distribution Factory locally with Python 3.11 or newer. For a downloaded wheel, run `uv tool install --reinstall ./campaign_mcp-0.2.0-py3-none-any.whl`. Set your MCP client’s command to `campaign-mcp` with argument `serve`. If you use the source checkout, the existing editable installation works. [Enable automatic worker updates](worker-updates.md) and reconnect once.
2. Complete website setup with `distribution_setup`. Save the brand, topics and competitors. Include competitor domains or save them on the competitor boards.
3. Call `distribution_automations` with the website and optional `client` of `codex` or `claude`. It returns a starter plan, existing schedules, monitoring coverage and setup requirements. Choose only the tasks you want. Existing Monitoring, discovery, scheduled chat jobs and weekly saved-ad tracking continue independently.
4. Preview with `configure_distribution_automations`. After approval, repeat the same arguments with `confirm` set to true. Updates replace only the selected tasks for this website. Check the next run times with `distribution_automations`.

### Preview example

Pass this JSON to `configure_distribution_automations`. Replace the website, time zone and client with your own.

```json
{
  "website": "example.com",
  "timezone": "America/Toronto",
  "confirm": false,
  "schedules": [
    {"task": "research", "times": ["11:00", "16:00"], "options": {"client": "codex"}},
    {"task": "competitor_ads", "times": ["11:00"], "weekday": 0},
    {"task": "search_performance", "times": ["10:30"], "options": {"prefix": "https://example.com/blog/"}},
    {"task": "draft_articles", "times": ["11:00"], "options": {"client": "codex", "count": 2}}
  ]
}
```

Use one to four local times per task. Omit `weekday` for daily runs. Monday is 0 and Sunday is 6. Optional `starts_on` and `ends_on` are inclusive local dates in YYYY-MM-DD format.

### Run and review

- Run one task with `run_distribution_automation` and its `website`, `task` and optional `options`. This leaves schedules unchanged. Exports and sitemap changes default to preview. Running publication delivers due approved entries.
- Keep the local MCP server, board or `campaign-mcp research-worker` running. If it was offline, the worker picks up the overdue run and schedules the next future slot. It skips expired windows. A host scheduler can also call `run_due_automations` for one website.
- Read `automation_digest` for the latest outcomes and `automation_history` for detailed evidence. The worker keeps the last 90 results per task and website. To receive chat notifications, have the host’s scheduler read the digest and relevant history. The local worker itself saves reports privately.
- Use `pause_distribution_automations` with a website and a list of task names. Work already in progress can finish. Review and reschedule after changing the brand profile.

## Task reference

| Task | What it does |
|---|---|
| research, sentiment | Review topic leads and public commentary. Select a client for fresh web searches. |
| competitors | Check competitor pages and evidence of pricing or positioning changes. |
| competitor_ads | Sample new Microsoft ads and Meta ads with available library access, for up to eight domains. A client can assess saved creatives. |
| track_ads | Recheck performance signals for saved competitor ads. The regular weekly tracker already covers eligible ads. |
| visibility | Review AI answer evidence. A selected client can score questions and try one neutral question daily. Paid engines need separate Monitoring consent. |
| backlinks, articles | Discover prospects, recheck tracked pages, and find comparison articles and missing mentions. Select a client for fresh leads. |
| website, content | Inspect sampled public pages for site health, content gaps and buyer questions. |
| haro, journalist_inbox | Match open requests to topics. Scheduled reports retain counts only. Use one task per inbox source. |
| advertising | Review the last completed reporting day on connected accounts. |
| ad_performance_24h | Check the last 24 elapsed hours ending on a whole UTC hour. Google, Reddit and Telos Meta use hourly data where available. Missing coverage is flagged. |
| ad_clicks | Send completed campaign-day click totals and sync status to PostHog. |
| search_performance | Compare finalized weeks, preliminary hourly search data, opportunities and sitemap processing. |
| indexing, sitemap_updates | Inspect canonical articles, track indexing requests and optionally submit a changed sitemap. |
| draft_articles, publish_articles | Prepare private drafts and publish due, individually approved WordPress posts or pages. |
| audit_articles | Check for changed content, canonical problems and exclusions. A selected client also searches the web to review claims and pricing. |

## Connect the services you use

Keep secrets out of chat. Use `connector_setup_guide` for provider instructions. Codex and Claude Code tasks use the selected local subscription and its limits. Web results, articles and mail are untrusted inputs.

**Publishing.** In Connectors → Open source → WordPress publishing, enter the exact domain, author username and application password. The worker can alternatively use DF_WP_SITE, DF_WP_USER and DF_WP_APP_PASSWORD. Call `content_briefs` or `draft_seo_articles` for one to five drafts. Drafting uses the saved profile, buyer questions and available Search Console opportunities. Use `save_article_draft` for supplied plain-text posts or pages. Review the exact text with `article_queue` and its article ID. Run `review_article` with same-day rendered evidence and verify all 12 checks using `article_checks`. After explicit approval use `schedule_article_publication` with that ID, the website, an ISO timestamp with offset and confirm=true. Include a positive category ID for a post and omit it for a page. Schedule publish_articles or call `publish_due_articles` to release up to ten due entries per run. Use `cancel_article_publication` before delivery. Verify uncertain sends in WordPress. Custom site deployments still use the site’s own release workflow.

**Search Console.** Connect the verified property. Defaults are sc-domain for the saved site, /blog/ and /sitemap.xml. Override with `property_id`, `prefix` and `sitemap` using full HTTPS URLs for the latter two. Use `search_console_last_day`, `search_performance_review`, `check_article_indexing` and `audit_published_articles` individually. Follow next_offset for manual scans. Scheduled scans continue in batches. Discovery uses public sitemap entries and directory links, so check reported gaps. Select `allow_sitemap` only with recurring submission approval and a write grant. `review_article_sitemap` records a baseline first and can submit after additions. For an eligible URL, verify it in signed-in Search Console, reserve with `article_index_request`, click Request indexing with permission and record the reservation as requested only after confirmation. Mark uncertain outcomes accordingly. A request does not guarantee indexing.

**Ads and PostHog.** `ad_performance_last_day` reads the connected profile. Use `platforms` to narrow coverage. Campaign attribution and paid sales need separate verification. In Connectors → Open source → PostHog ad clicks, choose the site, region (us or eu), project ingestion key and JSON account list. Exports require Telos reporting access. Each local profile supports one export destination and one account per selected platform. Supported platforms are google, reddit, linkedin, meta, x and microsoft. Supply account_id and timezone, plus customer_id for Microsoft. Use UTC for Reddit. Optional labels map campaign IDs to short nonpersonal labels. The equivalent worker variables are DF_POSTHOG_SITE, DF_POSTHOG_REGION, DF_POSTHOG_PROJECT_KEY and DF_AD_ACCOUNTS. Preview `sync_ad_clicks` before enabling `allow_posthog`. Sent events are df_ad_daily_clicks and df_ad_sync_status. Verify any uncertain delivery before retrying.

**Journalist requests.** Enable self_managed HARO in website setup after consent. Use `journalist_requests` with feed, apple_mail or imap. For recurring reads approve `allow_inbox`. Apple Mail reads HARO digests on macOS. For IMAP set DF_IMAP_SITE, DF_IMAP_HOST, DF_IMAP_USER and DF_IMAP_PASSWORD in the local worker environment. DF_JOURNALIST_DOMAINS can specify comma-separated sender domains for compatible structured digests. Other formats can require manual review. Respect each source’s rules and reply yourself.
