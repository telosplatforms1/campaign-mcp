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

## Community Answers

### Reddit only

Choose **Reddit only** in Community Answers. Pick a saved business and a local
client. Under **Reddit discovery settings**, choose the source, review limits
and whether to prepare replies. Confirm affiliation for branded drafts. Leave
drafting off for a ranked shortlist. Neither mode posts, contacts anyone or
starts monitoring. Each run has a round limit. Existing saved threads are
preserved, including dismissed threads. A same-day retry with the same
provider can use the last run's search terms, unsuccessful thread IDs and
frequently restricted subreddit names. It does not reuse draft text or notes.

The signed-in board accepts this request at `POST /api/community` for a
saved domain. Replace the example site and only assert a real affiliation.

```json
{
  "action": "run",
  "platform": "reddit",
  "site": "example.org",
  "client": "codex",
  "affiliated": false,
  "max_rounds": 4,
  "discovery": {
    "provider": "client",
    "auto_discover_subreddits": true,
    "max_subreddits": 100,
    "generate_keywords": true,
    "search_posts": true,
    "analyze_comments": true,
    "include_competitor_queries": true,
    "include_adjacent_needs": true
  },
  "filters": {
    "max_age_days": 30,
    "max_comments": 50,
    "exclude_locked": true,
    "exclude_archived": true,
    "exclude_resolved": true,
    "require_product_fit": true,
    "respect_community_rules": true
  },
  "ranking": {
    "buyer_intent": 30,
    "product_fit": 30,
    "freshness": 15,
    "answer_gap": 15,
    "engagement": 10
  },
  "output": {
    "target_opportunities": 5,
    "max_per_subreddit": 1,
    "minimum_score": 80,
    "auto_draft": false,
    "auto_publish": false
  }
}
```

Poll with `{"action":"check","site":"example.org"}`. The result contains
the site's queue plus the last report. Use `report.selected` to identify this
run's shortlist and `report.drafted` for new drafts. Inspect `score_parts`,
`rule_evidence`, `timing_evidence` and `review.sources`. The board keeps the
latest search record and the saved queue in local SQLite. The result can
fall short if too few requests qualify. The board's separate Platform
control filters the saved queue.

**Sources**. The default `client` uses the selected client's live web
index. It can miss posts, dates, comments and rules. It does not use a
Reddit API grant. Use `reddit_api` for the read-only Reddit Data API adapter.
Only use it with Reddit's written approval covering this commercial use,
local storage and analysis by your chosen client. See [Reddit’s policy](https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy).
Use Connectors → Open source → Reddit Data API for an approved app's
current read token, registered user agent and approval reference. The
reference records your attestation. DF cannot validate the agreement itself.
The grant is separate from Reddit Ads. Replace expired tokens in Connectors.
DF never silently switches sources. Follow the applicable agreement for
deletion and retention. No background deletion sync runs here.

The adapter discovers communities, searches scoped posts, reads the new feed
and checks rules and comment trees. It requests up to two pages per search,
up to 80 comments per thread at depth six, and limits each query to 30
communities. Comment discovery is within candidate threads. The model gets
public text for review. OAuth credentials stay local. These sources do not
perform global comment search. Set `auto_discover_subreddits` to false and
supply `discovery.subreddits` to restrict communities, or disable
`generate_keywords` and supply comma-separated `topics` at the top level.
Competitor and adjacent-need switches guide query generation.

**Parallel and Exa**

Set `discovery.provider` to `parallel`, `exa` or `combined`. The default
`discovery.search_access` is `public`. It uses the official
[Parallel search tool](https://docs.parallel.ai/integrations/agent-frameworks)
and [Exa advanced search tool](https://exa.ai/mcp) without API keys. Each
chosen index receives public query terms. Parallel also receives the
audience, suggested communities and date objective. Exa uses a publication
date filter. DF checks the dates, thread state, replies and rules separately
through the selected local client. An index can omit Reddit entirely.
Search access does not grant permission for commercial reuse.

For direct API requests, set up each selected service in Connectors →
Open source or configure `PARALLEL_API_KEY` and/or `EXA_API_KEY` on the local
worker. Explicitly select **API keys** or set `discovery.search_access` to
`api`. This uses Parallel Fast and Exa Auto with Reddit domain and date
filters. Check provider credits first. With generated keywords each round
can use up to 12 Parallel calls and 36 Exa calls, each requesting ten
results. Custom terms can use up to four Parallel calls and ten Exa calls
per batch. Public search never switches to paid access.

Combined mode interleaves results, checks HTTPS Reddit thread URLs and
deduplicates by post ID. If one index hits its limit the other continues.
See `report.provider_calls` for each query, returned count, accepted IDs
and errors. Counts in `report.source_counts` include overlap. A provider
error differs from a successful search with no matches. The client can
prioritize likely purchases from titles before checking the full threads.
It cannot qualify or add threads at that step.

**Qualification**. Up to six search batches feed a round-robin review of
30 threads per round. If the target is still short, one final check covers
up to 20 additional or ambiguous threads from the same results. The app
keeps one candidate per Reddit post ID.
Age is 1–90 days. A numeric comment ceiling excludes unknown counts.
Use `null` to remove the ceiling. Hard exclusions stay active for every
request. Unknown promotion rules require review. The client assesses
intent, remaining need, current status and product evidence. Software
computes the score, orders each round and enforces thresholds and quotas.
Weights are normalized to 100. Supplier requests get full intent credit
and purchase comparisons get 85%. A direct match with evidence is required.
Freshness declines linearly with age. Unanswered needs get full gap credit
and partial answers get 75%. Engagement scales to five comments and gets
zero credit for missing counts. The score is a prioritization aid, not a
probability of purchase.

### Monitor communities with Parallel

In Community Answers select **Reddit only → Reddit discovery settings →
Parallel → Public search**. **Check once** runs one private pass. **Start
monitoring** saves a local schedule for the selected website. Confirm
Reddit’s written approval for ongoing commercial monitoring. Select a
signed-in local client and confirm affiliation if you enable drafts.
**Pause monitoring** cancels future checks and prevents pending writes.
It keeps saved answers. No action posts a reply.

The board and the local research worker check for due sites every 30 seconds.
Keep either running. The first check is due immediately. The next check
defaults to six hours after completion, configurable from 1 to 24 hours.
Missed checks resume when a worker starts. No paid search keys are used.
The selected client's plan limits and Parallel's public limits apply.

DF plans searches from verified website facts and uses Parallel to identify
subreddits. It can reuse names from same-day Parallel results for the same
site. It checks official rules and moderator guidance before searching for
buyers. An unknown rule, an unverified participation condition, or an
advertising or AI ban excludes the community. A thread-specific exception
applies only to buyer comments in that thread. The local client rechecks
permission, date, intent and the unresolved need before a recommendation
can qualify. Confirm the source and current rules before posting.

The monitor refreshes evidence and rechecks retained communities daily.
It rotates through up to 12 eligible communities per check. It searches
with Parallel and supplements sparse or undated results through the local
client within the same eligible subreddits. DF verifies at most 30 distinct
threads per check. Same-day checks suppress repeated threads except for
designated Q&A threads. The queue stores at most one answer per thread.
Use **Refresh results** to inspect exclusions and watch status.

The local board endpoint `POST /api/community` accepts the Reddit request
above with `discovery.provider` set to `parallel`, `search_access` set to
`public` and `eligible_first` set to true within `discovery`. Use action
`run` for one check, or `monitor` with top-level `interval_hours` and
`commercial_approval` set to true only with written permission. Use
`monitor_status` or `pause_monitor` with the same site. Each site stores
its own schedule. The latest report includes `policies`, `eligible`,
`reused_rules`, `outside_scope`, `duplicates` and `skipped`.

### Four Reddit workflows

Under **Reddit only → Reddit discovery settings**, choose public Parallel
search and select any combination of workflows. **Check once** runs privately
without a schedule. The same options work in the local community endpoint
with `platform: "reddit"` and the following discovery settings.

```json
{"provider":"parallel","search_access":"public","workflows":["demand","expert","reputation","visibility"]}
```

* Demand capture checks buyer intent, product and delivery fit, and the
  contribution a disclosed recommendation could make. Seller and AI rules
  appear separately on each private draft.
* Expert participation offers practical help without a brand mention.
* Reputation management answers an explicit brand question with disclosed,
  sourced support. It does not count towards recommendations.
* Search visibility requires an open evergreen question among the first ten
  results of a general Parallel search. The position is specific to that
  search. This workflow alone may exceed the age limit. Replies omit the brand.

These workflows replace the standard discovery pass when selected. Public
searches and local web research supply candidates. The client checks individual
threads, unanswered questions and community policies. Scoring measures intent
and fit for each workflow. Visibility uses search position for freshness.
The overall target includes all enabled workflows, with one record per thread
and a shared subreddit cap. Inspect `workflow_counts`, `recommendations`,
searches and exclusions in the run report. Recurring checks still require
written commercial approval. Nothing is published automatically.

### Demand capture only

Select **Demand capture** by itself to find buyers asking for recommendations.
For a private one-time check, use **Check once**.
The equivalent request fragment for `POST /api/community` follows. Supply
the saved site, local client and actual affiliation along with it.

```json
{
  "action":"run", "platform":"reddit", "max_rounds":3,
  "discovery":{"provider":"parallel","search_access":"public","workflows":["demand"]},
  "filters":{"max_age_days":30,"max_comments":null},
  "output":{"target_opportunities":5,"minimum_score":80,"max_per_subreddit":1}
}
```

DF derives markets, product categories and search phrases from the website.
The first round searches across markets, the second checks local communities,
and the third searches individual products across the selected date range.
The signed-in client uses local plan limits. A rate limit pauses further
Parallel calls for the run.

The default for `discovery.require_seller_permission` is false. DF checks the
buyer's request and the current catalog, writes a private example, then
checks subreddit rules separately. `reply_permissions` counts the resulting
statuses. Each demand row records `seller_policy`, `ai_policy`,
`reply_permission`, `rules_url` and `rule_evidence`. The buyer score is
independent of these fields. The board keeps restricted, conditional and
unverified examples private and hides the copy-and-open shortcut.
A failed rule lookup leaves the status unknown. An allowed label still
requires checking the rules and using a genuine affiliation.

For the stricter filter, select **Only match demand where seller replies are
permitted** or set `discovery.require_seller_permission` to true. This checks
for vendor invitations and applicable exceptions before drafting.

When a buyer's requirements need additional evidence, DF checks the site's
catalog again. A separately available component can qualify only if it
answers a requested part of the purchase and the buyer welcomes alternatives.
The draft must disclose the relationship and state the limits of the offer.
DF skips unsupported purchases even if the target is still short.
Only product recommendations and relevant comparisons count towards the
demand target. Nothing is published automatically.

### Automatic research and drafts

Open **Content & PR → Community Answers**, select a saved website and a
signed-in local Codex or Claude Code client, then click **Find & draft**.
Confirm your affiliation only if you work at that business. Without confirmation
the app writes educational replies. No topic list or saved product research is
required. You can leave this view while the board server runs.

The client researches the public website and generates search phrases from its
offerings. It searches Reddit and the public Quora index independently for
direct, related and broader questions. For automatic runs, Reddit posts
need a publication date within the last 90 days, even if the topic remains
relevant. Undated Reddit posts are skipped. Quora matches rely on indexed
titles and may include undated evergreen questions. An index restriction or a search error can leave a platform empty.
The optional paid Perplexity index receives up to three search queries per run.
The default uses the selected client's search and plan limits.

The app checks for completed purchases, resolved questions, elapsed dates,
uncertain deadlines and closed threads. It makes one further official-site
search for the remaining public needs and service areas. Requests for a
physical business require evidence of local presence. Delivery requires
evidence of coverage. The app saves at most ten replies, keeps existing edits
and closed items, and never posts. **Last run** records search limitations,
skips and draft counts. Review the original thread, dates, local requirements
and source links. Assessments and supporting evidence are model-selected.

### Find a target number of recommendations

For an affiliated author, check **Target recommendations**, set **Qualified
drafts** (1–10) and **Round limit** (1–8), then choose **Find & draft**. The
target is shared across both platforms. The default general run stays available.

**One draft per community** is on by default for targeted runs in the board.
API callers set `distinct_communities=true` alongside a positive `target`.
Each subreddit counts once, regardless of capitalization. Quora counts as
one community because the public index does not reliably identify topics.
Each round searches four Reddit audiences and the Quora index unless a Quora
reply is already saved in this run. Each search can return up to 12 candidates.
The app checks up to 20 Reddit threads per round, rotating through communities
before taking a second question from the same one. A failed draft leaves the
community available for a better match. Later rounds skip communities with a
saved draft or a known promotion restriction. The report records the candidates,
verification limits and communities that received drafts.

Quora searches can use exact titles and links found in public citations and
localized indexes. A citation date is insufficient. A targeted recommendation
requires a dated question within 90 days and evidence of active purchase intent.
The app does not bypass access restrictions or switch on paid search automatically.

With the community limit off, each round plans three batches using previous misses, questions
seen and the website's capabilities. It explores different use cases, markets,
competitors and purchase decisions. Recent sourced matches from the same site
can guide later searches in communities that allow recommendations. The planner
uses public needs and community names and excludes the text of saved drafts.
Quora batches mix buyer phrases with alternatives and related needs. After two empty Quora batches the remaining
searches focus on Reddit. Each batch can include multiple queries. The limit
is measured in rounds, not tokens or dollars. The selected client also handles
planning, product research, verification and drafting. Paid Perplexity is optional
and uses at most one index request per targeted round.

In this three-batch mode, if the target is still short, the app rechecks up to 15 ambiguous Reddit
threads in three batches or fewer. It looks for timing evidence and replies
from the original author using only already discovered thread links.
New links cannot enter during verification.

The counter advances only for new saved comparisons or recommendations with
a disclosure and official sources. Resolved, expired, restricted, undated or
unconfirmed requests and educational replies do not count. Review the original
thread before posting. Promotion rules may be unknown. The last report
shows progress, search limitations and the reason the run ended. If there
are too few matches, you get the actual number with no filler.

### Individual searches and replies

Pick a website or use custom topics.
Add a Reddit or Quora question by link, or choose a signed-in local Codex or
Claude Code client and select **Find questions**. Search sends the site and
topics to that client. Public search can miss discussions, especially on Quora.
Reddit and Quora run separate searches. Quora entries use indexed titles only.
You can opt into paid Perplexity search for Quora using the existing research
connector. It receives the topics and sends results to the selected client for
ranking. The default minimum score is 75. Lower it to 0 to see all saved matches.
Scores estimate fit (30%), buyer intent (25%), visibility (20%), gaps in existing
answers (15%) and recent activity (10%). Indexed questions get zero for unknown activity and answer gaps. They appear
below the threshold by default unless you clear the inclusion checkbox.
Manually added questions are unscored.

For questions asking for a provider, run **Research product**, select
**Search for product recommendations**, then choose **Find questions**.
This sends today's product facts to your selected client. Each match shows
the requested capability and official sources. Check unknown promotion rules
and review indexed titles against the original page. **Product matches only**
filters the saved queue. Searching again preserves drafts and closed items.

For a saved site, **Research product** searches official pages and stores
claims, sources and the date locally. Check the source links and confirm
your affiliation if you work there. **Auto** chooses an educational answer,
a comparison or a recommendation. Brand mentions require today's research,
a supporting source and a disclosure. Without those inputs Auto defaults to
educational writing. Review the strategy and sources before saving. Sources
are selected by the model and need human verification.

Read the original discussion and check its rules. Write an answer or share
the site, question, summary and your notes with the selected client for a draft.
Verify claims and disclose your affiliation. **Save draft** keeps your edits
in the local research database. **Copy & open** opens the discussion for you
to post. Add the reply link if available and select **Mark answered** to keep
a record. This status is self-reported. Searches run on demand.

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
