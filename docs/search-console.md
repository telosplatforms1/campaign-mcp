# Google Search Console

Distribution Factory's local MCP works with a verified domain such as
`sc-domain:example.com` or an HTTPS URL-prefix property. Use the property
string exactly as Google lists it. One profile has one selected property.
This connector is independent of ad permissions and is unavailable to hosted HTTP clients.

## Connect once on the device

1. Verify the property in [Search Console](https://search.google.com/search-console).
   Enable the [Search Console API](https://console.cloud.google.com/apis/library/searchconsole.googleapis.com)
   in your Google Cloud project. Configure your [Desktop OAuth client](https://console.cloud.google.com/auth/clients)
   and add the Google account as a test user if required.
2. Save the downloaded Desktop app definition privately in
   `$XDG_CONFIG_HOME/campaign-mcp/search-console-client.json`
   (default `~/.config/campaign-mcp/search-console-client.json`). If absent, setup can
   reuse the desktop client ID and client secret from the profile's
   `google-ads-adc.json`. It never uses the Ads refresh token. Keep credentials out of chat.
3. Call `search_console_connect` with `authorize=true` and `site`, or use
   `campaign-mcp search-console connect --site sc-domain:example.com`.
   Approve the browser prompt on the same device. The state-checked PKCE callback
   uses a temporary loopback port and the path /callback. Consent times out after
   three minutes. The OS credential store holds the refresh token. The default
   Google scope is webmasters.readonly. For sitemap submission, explicitly opt
   into the broader webmasters scope with `allow_sitemaps=true` or `--allow-sitemaps`.
4. Call `search_console_connect` without authorization to verify. If you omitted
   site at consent, select a listed property by supplying its site string.
   Reauthorize to change an existing selection. Revoke the app in your Google
   account to terminate access. A shared OAuth client may affect other grants.

## Daily article review

Run `review_preflight` without ad platforms on the production review connector.
Use the following read tools with the selected site.

| Tool | Additional arguments | Result |
| --- | --- | --- |
| search_console_performance | prefix, optional end_date and limit | Two seven-day Web totals, changes, pages, queries and the report link |
| search_console_keywords | prefix, optional end_date and limit | Query comparison by impression volume |
| search_console_opportunities | prefix, optional end_date and min_impressions | Heuristics for rankings, CTR and declining clicks |
| search_console_inspect_url | url | Stored index verdict, crawl information and canonical URL |
| search_console_sitemap_status | sitemap | Last read, processing, errors and warnings |

The default end is the most recent Pacific date with finalized property data
in the past 28 days. A low-volume property can have gaps. Totals are queried
independently. Never sum query rows to reconstruct totals. Google can suppress
queries and returns top rows. The connector compares up to 25,000 rows per
dimension per week, showing the top 25 by default. Null means unknown.
CTR is in percent and its delta is in percentage points. A negative position
change means better average ranking. Inspect the comparison period before
attributing a change to a newly published page.

The interactive local MCP additionally offers `search_console_submit_sitemap`
with site, sitemap and confirm=true. A scheduled review server has no write
tools. An approved local job can instead use the production-pinned CLI.
Use one submission per changed batch. After a timeout, check the submission
history before considering another write. Individual article indexing requests
still require the Search Console interface.

For example, to use the production ledger independently of the interactive MCP,
run the installed CLI with the original production configuration.

```sh
campaign-mcp search-console performance --production --site sc-domain:example.com --url https://example.com/blog/
campaign-mcp search-console inspect --production --site sc-domain:example.com --url https://example.com/blog/post
campaign-mcp search-console sitemap --production --site sc-domain:example.com --url https://example.com/sitemap.xml
```

Check the returned status before using any numbers. Reconnect interactively if
consent has expired. Check the project and permissions for API-disabled or
access-denied errors. Defer rate-limited work. Keep the previous good snapshot
if a report is unavailable. See the [Google API reference](https://developers.google.com/webmaster-tools/v1/api_reference_index).
