[Distribution Factory](../README.md) / [Guides](README.md)

# Ad performance and sales

[List ads and report performance](#list-ads-and-report-performance) · [Learn from past ads](#learn-from-past-ads)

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

## Learn from past ads

Ask **“Which hook should we repeat, on which platform, and what would change that recommendation?”** The agent can read the accounts you select or use a structured export. Open **Past campaigns** to see earlier ads. The historical analysis compares hooks using the ad copy alone.

### Choosing a creative before the first attributed sale

Before the first sale, use landing-page click-through rate (CTR) to choose what to test next. Count ad clicks that led to a confirmed first pageview, divide by impressions and multiply by 100.

For example, 60 clicks from 1,000 impressions give a raw CTR of 6%. If only 45 clicks loaded the page, 75% of clicks reached the site and the landing-page CTR was 4.5%.

Save `impressions`, `clicks` and `landing_page_views` for each ad and period.
Match click IDs to page loads in authorized analytics or use an equivalent
deduplicated ad report. Count each click once. Exclude refreshes, additional
pages, on-platform interactions, view-throughs and unrelated visits. Leave
unmeasured loads blank. Use `completed_sales=0` only for confirmed zero sales.

Check `traffic_guidance` in the results from `discovery_report` for counts, rates and gaps in tracking. Compare ads with similar audiences, dates, offers and tracking. Small samples and unverified sales make the recommendation tentative.

Once you can attribute a completed purchase to an ad, stop using landing-page CTR as a fallback. A recommendation to spend more requires independent evidence of paid returns.

### How Distribution Factory finds missing sales

If your report lacks verified sales, the local connector checks your app's source code before asking you about payments. In `sales_sources`, each clue points to a file and line where the scanner found a likely billing provider, payment handler, database, analytics tool or attribution field.

The agent follows those clues through the backend and checks the read-only connections you've authorized for paid transactions. If it still can't verify a sale, it asks for the specific access or evidence it needs.

The local tool `discover_sales_sources` checks the project your MCP client shares. If the client doesn't support project roots, it checks the server's working directory.

- In an isolated workspace, put a checkout in `<workspace>/<brand>/app`.
- For a separate backend, set `CAMPAIGN_MCP_APP_ROOTS` in the local connector's environment to a JSON map such as `{"store.example":"/projects/store-backend"}`. Only the listed brands can then use the scanner. Restart the connector after changing its environment.

If several projects might match, the agent checks authorized repository tools. Hosted servers never scan their own filesystems.

The scanner reads a limited set of source files and dependency manifests. It skips hidden files, symlinks, common credential files and installed dependencies. It returns labels and file locations without code excerpts.

An incomplete scan or inaccessible project leaves sales unknown. To attribute revenue, the agent needs verified payments and a reliable link to the ad. If the founder has already confirmed there are no paying customers, the agent skips the billing question and checks whether tracking is ready.

### Evidence workflow

1. **Choose periods that don't overlap.** Pull ads with `google_ad_history`, `reddit_ad_history`, `linkedin_ad_history` or `openai_ad_history`. These read-only tools return candidates for review. Today's ad may differ from what ran then. Confirm every version in the rotation. Match LinkedIn ads to their post copy and check whether ChatGPT Ads returned the text. For other platforms, supply an export with stable ad IDs.
2. **Save complete records.** Call `save_discovery_history` with the provider, account, campaign, ad, period, time zone, currency, spend, measured paid revenue, attribution rule and number of days the revenue has had to mature. Include the offer, audience, acquisition type and destination.

   Leave out personal information. For optional billing rows, use pseudonymous buyer and transaction keys. Give the same purchase the same transaction key across providers and reconcile duplicates before import. To correct a record, send the entire row with `replace=true`.

   If you sell several products, include `product_family` and `product` in every verified snapshot. Keep the offer separate. Supply a brand-specific `product_catalog` such as `[{"product_family":"AI inference","product":"GPT-6.3 Astra","aliases":["Astra 6.3"]}]`. Omit the catalog to keep the saved one. It makes a first pass at grouping ads by copy. Verify the product against the destination or inventory before making a decision. Comparisons exclude mixed and unconfirmed products.
3. **Label hooks before looking at results.** Use `review_hook_text` to see the copy and supporting phrases. The local rules identify English patterns and recurring phrases. Your model can group similar meanings in a separate text-only review and save them with `save_hook_labels`. The founder's corrections take priority. If results cover several rotating messages, only traits they all share receive credit.
4. **Check returns by product.** Run `discovery_report` with the founder's business costs and targets. Each brand and owner has separate inputs, locked comparisons and decision IDs. Use `compare_ad_results` to describe older `save_ad_results` snapshots. Match them to account IDs and periods before importing them for validation.

   Use `product_groups` to distinguish a promise that appears in several ads from results measured for one product. If a hook works independently for several models in a family, try testing it on another model. That model still needs its own sales and validation evidence. Single-product histories without a catalog keep their existing matching rules.
5. **Test uncertain results.** Call `propose_hook_experiment` with two distinct hooks for the same family and product. Specify the audience, offer, window, payback days, dates, currency, spending cap and shortlist of buyers who fit. Use realistic purchase assumptions or matched billing records. The sample estimate uses a normal approximation and simulations to check how sensitive it is to those assumptions. It can't guarantee statistical significance. A pilot alone can't establish a winner.

   Before delivery, use `read_hook_experiment` to assign a separate ad ID to each version. Refresh the history and check results once the payback window has passed. These tools never launch or edit ads.

### Decision rules and operational controls

Distribution Factory matches similar campaigns on the same platform and holds back later campaigns for validation. It excludes repeated messages and buyers, then checks whether the gain holds up after removing an ad, a campaign or the largest known buyer. Confidence falls when individual purchase records are missing.

The analysis calculates observed return on ad spend (ROAS) from totals. For up to 2,000 independent blocks, it uses an exact sign test to estimate conservative one-sided bounds on median gains and returns across paired campaigns. It adjusts for the comparisons you shortlisted, different contexts and repeated checks. There may be too little data to calculate a bound.

These comparisons show associations. Targeting bias, overlapping credit and audience saturation can still affect future returns.

When margins and spend are equal, divide the cost of switching by the amount of spend you expect to move, then divide by the contribution margin. That's the required gain in ROAS. The founder can override the gain. The target and payback floor still apply.

If a correction invalidates a comparison, `reserve_new_validation` archives the affected account's campaign splits. You'll need fresh campaigns to validate a revised finding.

Only `scale_limited` supports a modest spending increase. Review it after the payback period. For comparisons without spending advice, set `CAMPAIGN_DISCOVERY_SCALING=0` and restart the server.

Back up the owner's file before migrating. The SQLite migration only adds tables. To roll back, restore the previous application and keep the database. You don't need to change provider permissions or spend.

Before drafting hooks, the agent uses `load_writing_skill` to read the full [Ad Creative](https://github.com/coreyhaines31/marketingskills/tree/64d38bd2457a813a7c8db1f2f7d0a0cd87bdecb1/skills/ad-creative) skill and its hook system. It then applies the full [Humanizer](https://github.com/blader/humanizer/blob/a7d8ee075f06e624024beac0d4485b179a5e16ab/SKILL.md) skill to the batch. For example, it checks whether every ad starts with a short setup followed by a question or command. Approved lines stay as you wrote them unless you ask for edits. Both skills come with the server. See the [license notices](../src/campaign_mcp/hook-writing-notices.txt).

Ask **“Which hooks have we used?”** to see how each ad opens. A hook might lead with a discount, show proof or highlight ease of use. The agent saves the same label in the campaign, the draft and the ad results.

Ask **“Which taglines worked?”** to compare observed paid revenue divided by spend. Confirmed zero revenue on positive spend gives 0×. Missing revenue stays unknown. Before the first sale, use landing-page CTR to pick the next test. Clicks, signups and assigned lead values alone can't tell you which ad sold more. The agent saves supported findings in `BRAND.md` and ideas to test in `HYPOTHESIS.md`.
