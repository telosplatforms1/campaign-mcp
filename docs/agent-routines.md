# Distribution Factory automations for Claude Code and Codex

The local worker starts each AI request in a new temporary directory. Claude Code uses a nonpersistent session. Codex uses an ephemeral read-only session. Both use the selected signed-in subscription. An unavailable client or model produces a failure or partial result. The worker never retries on a more expensive model or changes providers.

## Before upgrading

**WordPress publication now requires same-day review evidence.** Existing drafts and approvals remain in the database. An item without a current pass will be held, including an article covered by Autopilot standing authority. A held publication schedule pauses. Review the article and select the schedule again when ready. Leave unrelated website deployment workflows in place.

Install the wheel in the local environment used by the MCP server and restart the worker and client connection. An editable source checkout needs only a restart after the changes are present. Keep the local server, board or research worker running. Do not create a second host schedule for a task that Distribution Factory already runs.

## Routing

Preview a schedule with `configure_distribution_automations`. Set the client to `claude` or `codex`. Confirm the proposed models, destination and times before enabling it. For example, the following preview selects a daily research run and a weekly draft.

```json
{
  "website": "example.org",
  "timezone": "America/Toronto",
  "confirm": false,
  "schedules": [
    {"task":"backlinks","times":["11:00"],"notify":"attention","options":{"client":"claude","model_policy":"auto"}},
    {"task":"draft_articles","weekday":1,"times":["10:00"],"notify":"all","options":{"client":"claude","count":1}}
  ]
}
```

| Policy | Claude Code | Codex |
| --- | --- | --- |
| economy | haiku | gpt-6-luna |
| balanced | sonnet | gpt-6.1-terra |
| default | Client default | Client default |

The default policy is `auto`. It selects balanced for research, competitors, article discovery, content analysis, article drafts, independent reviews and article audits. Local Autopilot and Monitoring also use balanced. Other AI-assisted routines, including backlink discovery and sentiment, use economy. Operations that only need scripts or connectors do not call a model. Overrides apply to the complete task, including its reviewer. A provider may change the version behind an alias. Check the actual results before assuming a cost reduction.

## Usage and alerts

Ask either client to call `automation_usage` with the website and a day count from 1 to 90. The report shows UTC daily totals by task, client and model. Filter by `task` or pass a `run_id` from `automation_digest` to inspect one run. `limit` controls the number of individual receipts returned. The default is 20. Existing history cannot be backfilled. Usage covers instrumented local website tasks, excluding unrelated host chats, standalone topic searches and provider API charges.

Each call shows the requested model and the reported model when available, its phase and token counters. Claude cache writes are included in uncached input. Codex cached input is subtracted from total input. Missing telemetry is flagged. Usage records exclude prompt text and model output. Receipts older than 90 days are pruned on the next recorded run for that website.

Set `notify` to `off` (default), `attention` (errors, partial results, holds and drafts), or `all`. The worker saves up to 500 alerts per website and attempts a generic desktop notification on macOS or Linux with notify-send. OS permissions apply. No private findings appear in the desktop alert. To deliver to chat, configure the host's scheduler to read `automation_notifications` for the website, summarize pending alerts using `automation_history`, then acknowledge only delivered run IDs with `acknowledge`. A disconnected host cannot receive a chat push. The inbox remains available even if the OS blocks notifications.

## Editorial workflow

1. Run `audit_published_articles` through the last batch to populate the comparison inventory. Review gaps in discovery. The originality test covers queued drafts and recently audited pages in the local database. It cannot compare pages it has never seen.
2. Run `draft_seo_articles` for one to five drafts. Each draft triggers a separate reviewer invocation. Use `article_queue` to retrieve the exact ID and text, and `article_checks` for findings. A private draft always starts on hold. For a supplied draft use `save_article_draft`. To revise an unscheduled draft, call `revise_article_draft` with the exact ID, edited plain text and client. A revision gets a new ID and requires a new review.
3. Render the exact text in its intended theme. Use a trusted static HTML export with inline assets. Never include authentication data, unpublished account information, access links or other secrets. The WordPress writer sends escaped plain text. Links, metadata, tracking, tables and schema must be produced by the actual theme or publishing integration. Do not add them to a mockup that the deployed page will lack.
4. From the installed Python environment run the following helper with an unused output directory. Omit `--channel chrome` to use Playwright Chromium. The helper disables page scripts and blocks external asset requests.

```sh
python -m campaign_mcp.article_preview candidate.html review-output \
  --url https://example.org/blog/guide --article-id "$ARTICLE_ID" --channel chrome
```

5. Open all four PNGs. Complete `preview.json` using real test results and review notes. Set `checked` to the date in UTC, or Toronto time for telosplatforms.com. Record the reviewer, per-width observations, inbound URLs, HTTPS response codes including inbound URLs, primary source evidence by URL, price comparison, calculation inputs, robots and sitemap checks, and article-specific conversion test results. A calculation uses `left`, `operation` (+, -, *, /), `right`, `expected` and `units_and_basis`. Use decimal strings. Include a calculator event test when applicable. Keep unresolved findings until corrected. Never mark unperformed checks as passing.
6. Pass the completed object as `preview` to `review_article` with website, article_id and client. The reviewer evaluates the supplied text and evidence in a fresh session. The host supplies the real screenshot inspection, link, source and conversion evidence. The model cannot inspect local files or execute live tests. A failed review invalidates the previous pass.
7. Verify `article_checks.eligible`. Schedule an exact approved item only after separate confirmation. Recheck on delivery day if scheduled in advance. Standing WordPress Autopilot permissions still require the configured topic, profile, category, daily cap and a current passing review. A new Autopilot candidate stays private until reviewed and an eligible later run can deliver it. Avoid duplicate scheduling.

| Check | Required evidence |
| --- | --- |
| Readiness | Matching title and body, canonical, description, direct answer, article metadata, date, internal and inbound links |
| Originality | At least 50 distinct seven-word phrases, less than 30% overlap, distinct title, independent intent review |
| Links | Successful checked HTTPS destinations, sitemap and robots confirmation |
| Tables | Caption, headers, cells, consistent row shape and meaningful units where present |
| Math | Reproducible decimal operations and review of units and assumptions |
| Freshness | Current date and source comparison |
| Layout | 320, 375, 768 and 1280 px with no clipping or overflow |
| Tracking | Verified conversion and applicable calculator test, using a mock event sink |
| Editorial | Separate reviewer, buyer intent, useful distinction, disclosure and trade-offs |
| Visual | Four distinct screenshot hashes and explicit visual inspection |
| Sources | Primary references linked from the rendered article with supporting evidence |
| Humanizer | Full bundled skill, current skill digest and independent copy review |

For Telos also supply `telos_evidence` containing exact `use_case`, `tradeoff` and `cta_context` quotations of at least five words, plus absolute `product_href` and `cta_href` URLs. The article must include the publisher disclosure, one “When to choose Telos” section, comparable evidence, matching FAQ schema, a product link and a contextual signup or calculator action.

For the native Telos website, continue running the repository's exact prepare, release and audit commands. Both clients can use `check_telos_release` to validate a release report against the exit code and an independently obtained slug-to-digest mapping for every changed page. A stale, incomplete, blocked or mismatched report cannot pass. The tool reads evidence only. It neither runs a customer repository's build scripts nor authorizes a deployment.
