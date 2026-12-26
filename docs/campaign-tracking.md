[Distribution Factory](../README.md) / [Autopilot](autopilot.md)

# Check campaign tracking

Open **Campaigns**, select the campaign and choose **Check tracking**. You can also ask your assistant to run `check_campaign_tracking` with the website, campaign ID and latest `autopilot_status` version. This works with scheduling off.

| Result | What to do |
| --- | --- |
| **Broken** | Fix the first failed step, such as lost click attribution, a duplicate payment or a mismatched account. Check again. |
| **Unverified** | Open **View all checks** if available. Supply missing setup or wait for the provider's evidence. Simulations and previews cannot verify delivery. |
| **Verified** | The current live destination, account and test flow passed. Review the ad and budget separately. |

You can review copy and pause a live Google Search ad while tracking is unresolved. Autopilot checks again before validation, submission, launch or resume. Changing the draft invalidates its result. Verification expires after one hour. A passing check never authorizes an ad or changes a budget.

With scheduling enabled, the worker revisits prepared campaigns about hourly. It follows submitted non-Search campaigns for seven days. Only Google Search supports automatic pauses. Attribution failures are advisory. They neither stop approved campaigns nor authorize more spending. The worker skips return-based optimization while revenue is unknown. If the provider cannot be reached, inspect the account directly.

## Creative boards

Select **Page & tracking kit** on a campaign for the preview and tracking files. The agent uses `campaign_landing_page` to obtain the files directly. A missing site project, provider integration or trusted test adapter leaves attribution unverified. Do not pass credentials through the board.

After approval and publication, save the live URL and run `check_board_attribution` with the board ID, revision, approved item ID and currency. Supply the Google customer ID and purchase action for Google. For other supported providers, attach the draft ID and revision prepared with the exact tagged item link. Refresh the board to see `landing.tracking` by item. Changes to that board or provider revision invalidate the result. This is a diagnostic, never an approval to spend.

## What the Factory checks

The Factory reads the live page, looks for a call to action and identifies familiar analytics scripts in its HTML. Scripts loaded later or server-side integrations may be invisible. The Factory compares the tagged URL and account with the prepared provider draft and reuses existing conversion reports where available.

| Platform | Click parameter | Additional evidence |
| --- | --- | --- |
| Google Search | `gclid` | Selected primary purchase action with activity in the last seven days |
| LinkedIn | `li_fat_id` | Account conversion setup |
| Reddit | `rdt_cid` | Pixel events and the original ad's click URL |
| ChatGPT Ads | `click_id` | Account conversion setup. The parameter is a local test correlation key. |
| Meta, TikTok, X | `fbclid`, `ttclid`, `twclid` respectively | The saved action must expose one top-level account and destination. The site adapter supplies provider evidence. |

All seven need a trusted test of the site's signup and first payment. The Factory cannot infer individual receipts from account totals. A platform without suitable test evidence stays unverified. Standalone paused drafts do not authorize delivery.

### Instagram carousel launches

A carousel launch asks Meta directly, so it needs no site test. One active pixel on the ad account must have received a visit to the ad's landing site and a `Purchase` event in the last seven days. The Factory checks before it prepares the launch review and again before it turns on the campaign, ad set and ad. This confirms that the pixel records sales. It does not prove that a sale came from the ad.

## Connect the site's test flow

For Telos, the default diagnostic opens the tagged marketing page and signup link in a fresh Chromium context. It allows only GET requests to the two pages and their static assets, blocks vendor requests and checks consent. It passes only the observed synthetic tags to the Telos measurement service in disposable SQLite and retries a simulated USD payment. This never counts as provider verification. The backend defaults to `~/Documents/Codex/Telos/apiBackEnd`. Set `DF_TELOS_BACKEND` to another trusted absolute checkout with `venv/bin/python` and the measurement test script if needed.

For provider verification, configure `DF_PROVIDER_TEST_HOSTS` with comma-separated exact marketing hosts, `DF_PROVIDER_TEST_URL` with a trusted HTTPS sandbox service base URL and `DF_PROVIDER_TEST_TOKEN` with its test-only bearer token. The adapter sends the request below with `mode=provider_test` to `POST /test-runs`. The service must return the same challenge, restrict accounts and destinations to its test tenant and make the observed trace below available at `GET /test-runs/{challenge}`. The client refuses redirects. A pending job or unavailable service leaves verification incomplete. No live conversion endpoint is used. A built-in provider sandbox service or credentials are not bundled.

For an existing custom adapter, the local operator sets `CAMPAIGN_MCP_TRACKING_PROBE` to the absolute path of a trusted executable in the board, MCP server and worker environments. Restart those processes after changing it. The program runs with local privileges. Keep it outside untrusted projects, allowlist sites and accounts, and keep secrets out of chat and output. Tool callers cannot choose the program or send results.

For a first diagnostic, activate the project environment, install Playwright Chromium and use [the preview example](../examples/tracking_preview.py) from the repository root.

```sh
export CAMPAIGN_MCP_TRACKING_PROBE="$PWD/examples/tracking_preview.py"
export CAMPAIGN_MCP_PREVIEW_PAGE="http://127.0.0.1:4176/products/example"
export CAMPAIGN_MCP_SIGNUP_SELECTOR="#signup-link"
uv run campaign-mcp board
```

Use the exact local preview route without query parameters and a selector for its signup link. The helper observes the tagged page and outgoing link in an isolated browser. It blocks external requests and prevents navigation to signup. This example only diagnoses the first two steps.

## Adapter contract

Read one JSON object on stdin. Return one JSON object on stdout within 45 seconds and 64 KiB. The request includes `campaign_id`, `platform`, `account`, `purchase_action`, `currency`, `url`, `preview`, `tags`, a random `challenge` and a campaign `revision`. Use `tracking_browser.tagged_visit(request)` to construct the test URL.

Use a test tenant and sandbox checkout. Never create a real account, charge a customer or send fabricated conversions to a live ad account. Use `mode = "simulation"` for mock responses. Only use `mode = "provider_test"` when the adapter has checked authentic provider test acknowledgements. The adapter is responsible for authenticating those acknowledgements.

- Echo `challenge` and `revision`. Set `destination` to the tested campaign URL before adding the test click ID.
- Report `before_consent` as the observed list of advertising events on the declined path. It must be empty. Set `consent_granted` and `click_capture` from the opted-in run.
- Return `events` with one observed `kind` each for `landing`, `cta`, `signup` and `purchase`. Each must include its observed `tags` through redirects and persistence. Exercise reloads and retries. Report duplicates. Use distinct `event_id` values for signup and first payment. Include a positive `value` and matching `currency` on the payment.
- Return `receipts` with one independently observed acknowledgement per signup and purchase. Include `kind`, `event_id`, unique `receipt_id`, `status` of `accepted`, `platform`, `account`, `campaign_id` and `click_id` matching the test challenge. Include the purchase value, currency and Google's selected `action_id` where applicable.

Omit missing evidence. Never copy expected tags into results without observing them. The Factory saves the outcome, issues, script labels, timestamp and revision fingerprint. It discards the raw trace.
