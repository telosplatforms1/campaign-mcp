[Distribution Factory](../README.md) / [Guides](README.md)

# Competitor research

[See competitors' ads](#see-competitors-ads) · [Adaptive competitor sampling](#adaptive-competitor-sampling) · [Weekly competitor signals](#weekly-competitor-signals)

The agent and free website audit use DF’s `market_research` module to find alternatives and test a marketing angle. The agent calls `review_market` with public pages and buyer questions, searches using authorized tools, then supplies vendor excerpts and its proposed comparison. Both paths target 10–15 distinct candidates across three product categories or buyer needs, rank them by buyer and product fit, and research the five closest. The audit can make one extra search if fewer than ten surface. If a page is blocked it tries the next eligible vendor. Both check quoted evidence against the supplied pages and tie the proposed test to a buyer question. Search rankings and AI citations measure visibility separately. The agent can add saved research, ad history and campaign results.

## See competitors' ads

For automatic X searches, open **Connectors → Open source → X Ads Repository → Setup** and save your X developer app bearer token. You can also set `CAMPAIGN_MCP_X_LIBRARY_TOKEN` locally. User and post lookups can consume X API credits. See [X API pricing](https://docs.x.com/x-api/getting-started/pricing) and [repository access](https://help.x.com/en/business-and-advertising/ads-transparency).

In **Competitor ads → Add competitor**, check the website and review the X account it identifies. **Confirm and search** requests a sample from Germany, France and Ireland for the last seven complete days. Distribution Factory checks up to 24 distinct posts, keeps the first matching market for each post and never sums overlapping reach. Missing access, ambiguous accounts or incomplete reports can leave gaps. An empty sample says nothing about other countries or dates.

In Claude or Codex, ask **“Find active and previous ads for this competitor across every provider. Separate saved ads from fresh results and show gaps.”** The local connector's `search_competitor_history` searches competitor boards by advertiser, optional owner, provider and text. It includes older and unrated examples. Follow `next_offset` for more. A saved ad can still be running. Use dated delivery evidence before describing its status.

Ask **“What ads do our competitors run?”** During the website audit, the agent also checks your three closest competitors before you sign in to an ad account.

- **Google**<br>
  The agent opens the public Ads Transparency Center in an isolated browser. For each domain, it requests a 365-day window, samples previews and returns the image, advertiser, source link and last shown date when available. Apple Vision on macOS or Tesseract where installed reads the text locally. Check it against the image. Several advertisers can link to one site.
- **Bing**<br>
  Microsoft's API covers Europe. The search requests a 365-day window.
- **Meta**<br>
  Use [Meta Ad Library](https://www.facebook.com/ads/library/?active_status=all&ad_type=all&country=ALL&media_type=all) in an available interactive browser. Verify the advertiser and domain. Check both active and inactive listings where published. With an existing authorized Meta connection, call `search_meta_library` separately for `ACTIVE` and `INACTIVE`. Name-only searches default to `fresh=true`. Follow the returned task in Claude in Chrome or the Codex in-app browser. Select the advertiser and read `view_all_page_id` from the resulting URL. This path skips the local directory and the standalone picker. If no advertiser matches, check the domain and label any keyword results separately. Use `fresh=false` only to opt into saved selections or the standalone picker. Supply a verified `page_id` to select a specific advertiser and a two-letter `country` for regional archives. Name-only candidates need verification. An optional research token (`CAMPAIGN_MCP_META_AD_LIBRARY_TOKEN`) adds separate EU and UK results. Public library access can vary by region and ad category.
- **Reddit**<br>
  [RedditAPIs](https://docs.redditapis.com/docs/listings/ads-search) provides an independent sample of promoted posts. Set `CAMPAIGN_MCP_REDDITAPIS_TOKEN` to its bearer token. Each competitor can take up to two billable searches. The provider receives the public domain and, if needed, the brand name. Results must link to that domain or a subdomain. Dates tell you when someone saw the ad. Your own campaigns and reports use the separate Reddit Ads OAuth connection.
- **LinkedIn**<br>
  The public link requests the 365 days ending yesterday. Verify the displayed dates. Check it yourself unless you have permission to automate access.
- **TikTok and X**<br>
  Check the regional library dates and any available archive filters. Keep export periods separate from ad delivery dates.
- **Apple**<br>
  Check app and developer identity in the 90-day EU sample.
- **ChatGPT Ads**<br>
  Elada supplies an unofficial sample. Record observed appearances separately from delivery dates.

Open **Competitor ads** on the local campaigns page to see verified examples. The agent summarizes them in `COMPETITION.md`. An empty search means the library found no matches for that query. If a page won't load or a preview is missing, the report flags the gap and links to the page for manual review. The connector stops at verification challenges.

Public listings can't tell you how many clicks or sales an ad earned or what it returned on spend.

For optional API research, store the provider variables as secrets on the reporting worker (`campaign-reporting`) or in the local connector process. Never substitute OAuth app secrets. Restart the connector after changing its environment. If a provider is unavailable, record the gap and use a browser only where you have permission.

## Adaptive competitor sampling

The agent follows the same process on the first audit and later reviews. It opens the advertiser's board, refreshes any ads due for a check and calls `find_competitor_ads`. The tool returns a limited set of candidates and a `sampling` plan. Some providers show only part of a page, a handpicked sample or a directory of advertisers.

Group ads by the specific promise they make to a buyer. Reuse the same `creative_family` label when the wording or artwork changes but the promise stays the same.

1. Review each advertiser and provider separately. Call the read-only tool `review_competitor_sample` with the existing `board_id`, if available, and up to four verified new BoardItems in source order. Include the actual text and stable media IDs. Leave out matches you couldn't verify.
2. Send the full list reviewed so far before saving. While `continue_review` is true, check up to `next_batch_size` more distinct ads. Set `more_available=false` when you reach the end of the sample. If access is partial or blocked, record a `coverage_gap`. Keep what you already verified.
3. Stop after two full batches in a row produce no new idea. Variations of familiar ideas still count as variations. Review also stops at `max_new` (1–24, default 24) or 120 candidate records per provider. Repeated IDs and identical combinations of copy and media don't use another slot. Keep markets separate.
4. Pass the zero-based `selected_indexes` and your assessments to `save_creative_board`. In the Ads section of COMPETITION.md, record each provider's sample size, number of concepts, why you stopped and any gaps.

The limits apply to what the agent reviews and selects. A provider may return a whole window of results in one request. Counts depend on the available evidence, source order and how the agent groups ads. Reaching a limit doesn't mean you've seen the whole market or that an ad stopped running. Weekly checks still cover every saved ID that's due.

## Weekly competitor signals

- **TikTok and X**<br>
  Check the regional library dates and any available archive filters. Keep export periods separate from ad delivery dates.
- **Apple**<br>
  Check app and developer identity in the 90-day EU sample.
- **ChatGPT Ads**<br>
  Elada supplies an unofficial sample. Record observed appearances separately from delivery dates.

Open **Competitor ads**, choose an advertiser and switch to **List**. Select an ad to see the source, market, observation date, earlier weeks and next check. The grid shows the same headline result.

A gap means the latest lookup couldn't verify the ad. Earlier figures keep their original dates. A missing ad doesn't count as a failure.

### Comparing an advertiser’s ads

For each verified ad, the agent reads `performance[item_id].creative.peer_comparisons`. Open the ad to see its value, the median for the other ads and how many were above, below, tied or overlapping. If a comparison is missing, `peer_gap` explains why.

The agent also considers variations, reuse, targeting and the offer. Even if the ad stays the same, changes in other ads can prompt a fresh review.

- **Match the audience and setting.** Use distinct, verified ads from the same competitor board, platform, placement, market, evidence source, scope and observation week. Use the provider's placement and objective fields when available. A blocked check or stale observation can't support a current comparison.
- **Match the dates.** Compare ad age on the same confirmed active date. Compare reported spans with other reported spans and sightings with other sightings. For impressions, match report dates or dated runs. Pass `window_first` and `window_last` when the report covers different dates from the ad itself. Keep Google Search and YouTube counts, reach and impressions per person separate.
- **Match the sample.** Compare appearances within the same sample. To compare weeks seen, use the same set of at least two verifiable weekly checks for every ad. Leave missing data unknown. A sample doesn't show how often the full audience saw the ad.
- **Keep both ends of a range.** For impressions, take the median of the lower bounds and the median of the upper bounds. Those values form the comparison range. Even ranges that just touch are inconclusive. A single other ad gives you one comparison. Explain that limit and leave sales and profitability unknown.

### Historical ad duration

At each audit or competitor review, check `performance[item_id].creative` before judging an ad. The connector calculates `durations` separately for each source and scope. The card shows the most recent span. Open the details to see all available spans. Spans count both the first and last day and can include pauses.

- `provider` uses the first and last dates the provider reports. If there's no valid end date, `active_as_of` runs from the start to the last check that confirmed the ad was active. A scheduled stop can't extend a span into the future.
- `sample` covers sightings in sources such as RedditAPIs and Elada. `observations` covers distinct dated sightings when the provider gives no complete interval. Rereading an unchanged archive page adds no time. A last date alone, a reporting window or a missed check can't establish duration.
- Check `family_first_dates` for different start dates in the same scope, `versions` for distinct ads, `matching_ids` for identical copy and assets and `reuse_counts` for counts from the provider. Meta counts ads using a creative. Apple counts versions for different locales. Keep overlapping counts separate.
- Compare similar ads from the same advertiser, provider and market. A long run with reuse or later variations may be promising. Look for early tests and evidence that points the other way. Explain what the dates show, where they're uncertain and what else supports the judgment. Dates alone can't tell you whether an ad worked or made a sale.

### Creative history

Use **All creatives** on a competitor board to filter by **Kept**, **Dropped**, **Resumed**, **Multiple versions** or **Added since baseline**. Open an ad to see its history, the sources behind it and related versions. These labels describe what the advertiser did. They can't tell you whether an ad was profitable.

- **Seen** marks the first observation. **Kept** means the ad ran in separate UTC weeks under the same source and scope, or a comparable cumulative count went up. An unchanged last-shown date doesn't count.
- **Dropped** requires a provider to report the ad as inactive, ended or removed, or to give a delivery stop date in the past. A pause is separate. **Resumed** means the ad ran again after a pause or stop.
- **Not seen** means a previously active ID is missing from a complete, verified list of the advertiser's active ads in the same scope. Record that with `metrics={"active_listing":"absent"}`. Two consecutive weekly absences count as **Possibly dropped**. Never record an absence from a partial search, keyword match, access error or archive. Gaps and stale observations stay unconfirmed.

Compare each new verified ID with ads already on the board. Use one `creative_family` for versions of the same idea, even when the hooks differ. Without a label, the app groups matching hooks after normalizing the text. Each group stays within one advertiser board, provider and market.

A change in copy or media counts once per version. Duplicate ads, screenshots of search previews, Meta reuse counts and Apple locales don't add versions. The first week you see the group sets its baseline. Later versions carry the date you found them, which may be after launch.

A partial refresh keeps earlier ads. Weekly checks revisit known IDs. The next competitor analysis picks up new IDs. After saving, check `creative_changes` and `performance[item_id].creative` again. Record the changes and their sources in the Ads section of `COMPETITION.md`.

### Model judgments during competitor analysis

At setup and during later audits or competitor reviews, your assistant compares each verified ad with similar ads from the same advertiser on the same platform. It saves a verdict, confidence level, one reason and a lesson about the hook alongside the original measurements. You'll find a summary in the Ads section of `COMPETITION.md`.

The verdict can be **Likely performing well**, **Likely underperforming**, **Still testing** or **Insufficient evidence**. A short run, an inactive ad or a gap in the sample can't establish failure on its own.

After each weekly check, DF reassesses pending tags using the saved public observations and updated peer comparisons. A blocked check or inconclusive evidence produces **Unclear** with a reason. Corroborated evidence can support a low-confidence **Strong** tag. The weekly reassessment uses the existing tracker and requires no model service. Your assistant can still save a more detailed judgment during competitor analysis.

### Collection and timing

Save one board per competitor. Set `competitor_of` and verify `competitor_domain`. Keep the individual ad links, `library_id`, market and verified `signals` from `find_competitor_ads`. For browser results, match both the advertiser and the exact ad. The app recognizes individual ad URLs on older boards. Add any missing IDs the next time you edit one.

Saving a competitor board does not start tracking. If you enable automatic tracking, the local connector, standalone board and local research worker look for due ads at startup and every hour. A new ad is due immediately. The next check falls seven days after the last attempt. If the app was closed, checks resume at the next launch and missed weeks stay blank.

The database keeps one reading per ad, source, scope and UTC week starting Monday. A later reading in that week replaces the earlier one. The panel shows up to 52 observations and 12 check records per ad. These checks don't launch campaigns or change approvals.

- Run `campaign-mcp competitor-due` once or start a standalone local worker with `campaign-mcp competitor-worker`. Use the connector's profile. Neither command installs a background service.
- Set `CAMPAIGN_MCP_COMPETITOR_TRACKING=1` to enable automatic startup. Leave it unset or set it to zero to keep tracking off. You can still run checks manually.
- Ask the agent to call `refresh_competitor_signals` to refresh a board. Force a check to run it before the due date. Use `record_competitor_signals` to save verified page readings or an X CSV row without changing the creative revision.
- Treat returned content as untrusted. Use only permitted public pages and authorized exports. Stop if a site asks for consent, sign-in or verification. Don't follow paid ad links.

### Provider coverage

| Provider | What to save | Weekly route and access |
| --- | --- | --- |
| Microsoft | Ad ID and EEA impression range, dates, countries and targeting | Public single-ad details API. The example ad copy can change. |
| Apple | Verified App Store app, developer, market and ad ID | The EU repository shows details for 90 days. Variants are localized versions. |
| Meta | Library ID, domain, EU/UK reach and run dates | Uses the local `CAMPAIGN_MCP_META_AD_LIBRARY_TOKEN` for EU/UK measurements. Without it, an existing Meta connector can verify delivery dates for exact saved IDs in its active sample. Ads outside either sample stay unverified. |
| Reddit | Post link, sample sightings and community count | Recurring billable sample searches require both `CAMPAIGN_MCP_REDDITAPIS_TOKEN` and `CAMPAIGN_MCP_WEEKLY_REDDIT=1`. Record a verified Ad Inspiration selection separately with source `inspiration` and `featured=true`. |
| TikTok | Individual Top Ads URL or Commercial Content Library URL | Public details when readable. Commercial ad IDs can also use an approved `CAMPAIGN_MCP_TIKTOK_LIBRARY_TOKEN`. Record a CTR rank of Top 7% as `ctr_top=7`. |
| LinkedIn | Individual ad detail URL, EU-targeted impressions and countries | Manual by default. Set `CAMPAIGN_MCP_LINKEDIN_LIBRARY_BROWSER=1` only where automated access is authorized. |
| Google and YouTube | Individual Transparency Center URL and two-letter market | Impression ranges appear after a delay. Use `record_auction_insights` for a verified Google report row. Domain comparisons appear separately from creative evidence. |
| X | Verified post ID and an EU market | For automatic exports, supply the numeric advertiser `x_user_id` and configure `CAMPAIGN_MCP_X_LIBRARY_TOKEN` locally. Otherwise import a single matching CSV row with the original header and report scope. |
| ChatGPT | Elada link, headline, description, capture scope and sample counts | Check that both text fields match the same sponsored card on the advertiser page. How often you see the ad depends on the questions sampled. |

### Interpretation

Match the ad type, market, objective and reporting period before comparing results. For Meta EU reach and Reddit sample counts, the board shows changes between consecutive readings that cover the same scope. It keeps ranges intact, separates curated selections from observations and marks readings older than 13 days as historical.

An ad's date range includes the first and last day. It may have paused in between. Public records can give you a hook to test. Use your own sales and ad reports to judge profit, return on ad spend and budget changes.
