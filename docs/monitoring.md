[Distribution Factory](../README.md) / [Guides](README.md)

# Research and monitoring

[Website reports](#monitor-a-website) · [Local search keys](#run-local-searches-with-your-own-keys) · [Start the worker](#start-the-worker-with-hidden-prompts)

## Distribution Factory research

Tell your agent “Track inference pricing and new model releases for campaigns” to save both topics alongside the ones you already track. You can save topics and read existing findings without an account or provider keys.

By default, the app keeps topics and findings in `~/.config/campaign-mcp/research.sqlite3`. To use another profile directory, set `XDG_CONFIG_HOME` to the same value for the MCP process and the worker.

### Scheduled chat reviews during testing

Use a dedicated local MCP entry named `campaign_reviews` for production reviews.
Run `campaign-mcp serve-reviews --config-home /absolute/path/to/config` with
`XDG_CONFIG_HOME` set to that same original directory and
`CAMPAIGN_MCP_RESEARCH_BACKEND=local`. The directory must already contain
`campaign-mcp/research.sqlite3`. Ad reporting uses the production Telos login.
The interactive `serve` entry continues to follow onboarding resets.

Start each scheduled review with `campaign_reviews.review_preflight`.
Pass only the required ad providers. Omit them for backlink reviews.
If the connector or ledger is unavailable, surface the problem and stop.
Never fall back to the interactive connector. Ask to reconnect affected
providers with a fresh read-only link, warn about expiring access and
continue with verified sources. After consent, verify access and repeat
the missed date range. Keep private links in chat and out of stored reports.

### Monitor a website

Saving or editing a website does not start research. In **Monitoring**, choose **Run report once** to check website health, content, competitors and backlinks using public pages and saved evidence. This leaves monitoring off.

For recurring reports, open **Website setup → Monitoring → Set up monitoring** or explicitly ask your agent to enable monitoring. Choose the checks for each website and turn monitoring on. The first report runs at the next scheduled time, either 11 AM or 4 PM Toronto time. The schedule follows daylight saving time.

**Pause** keeps your history. Saving topics, turning on daily discovery, using HARO or granting ad permissions won't start monitoring.

| Frequency | Evidence |
| --- | --- |
| Both reports | Research and social leads, comments with sources, open HARO requests that match your topics and their deadlines |
| Daily | Up to six competitor pages and pricing leads, AEO/GEO, twelve rotating publisher candidates for backlinks and article inclusion, ad performance |
| Weekly | Saved competitor ad signals, up to eight website pages for content briefs and basic HTML checks |

The first report gives you a baseline. Later reports show what's new, what carried over, how the sample changed and which checks failed or couldn't run. A change in search results or page text alone doesn't prove a price change. A missing or blocked link doesn't mean you've lost a backlink. Weekly competitor tracking requires a separate opt-in.

**Automatic AI visibility checks**

In **Wallet**, choose **Authorize AI checks**. For pay-per-use research, choose **AEO/GEO → Run once**. One question on ChatGPT and Gemini costs up to US$0.04. No schedule is required.

For optional recurring checks, open **AEO/GEO → Set up automatic AEO** and review the suggested ChatGPT and Gemini checks. Add other available models if you want them. Each cited API answer costs up to US$0.02. Three questions on both defaults cost up to $0.12. Approve one monthly budget across all engines and select daily or weekly checks. Each report can rotate through up to two due engines.

Check **AEO/GEO → Engines** to see why a check paused. Open **History** for earlier answers. See [pricing and setup](../VISIBILITY.md#optional-ai-monitoring-through-telos).

**HARO**

For local HARO checks, leave the board running with your feed connected and self-managed HARO enabled. The check records counts only. It won't scan your email, publish, send outreach, spend money or change ads.

**Open source**

You can check public pages and read saved evidence without keys. Leave the local board, MCP server or research worker running. An external scheduler can call `campaign-mcp research-due` with the same profile. If you miss several scheduled checks, the app catches up in one run. The local app also runs scheduled topic and discovery searches assigned to Codex or Claude. API-based searches still require the research worker.

Turn on live ad reports separately for each local platform. Reports include **all** connected accounts on that platform, grouped by currency. They don't assign account totals to a specific website.

**Optional AI search**

You can use one local Codex or Claude Code search per report for the web categories you select. The client must be on the worker's PATH, signed in to a subscription and able to search the web. It receives the public website, brand, topics, competitors, date and selected categories. Each search counts toward your plan limits.

If sign-in or search fails, the report shows a gap. The worker won't switch to a metered API. For standalone topic searches, use `set_campaign_research_topic(topic, source="codex")` or `source="claude"`. Each topic gets a separate search. Existing jobs keep their settings until you change them. The `providers` source uses the keys described below.

**Hosted Telos**

The hosted MCP worker keeps each owner's data separate in persistent storage. Choose `managed` to use Telos research credentials or `public` to use saved evidence and public sources alone. Operators can turn on the public HTTPS reader with `CAMPAIGN_MCP_MANAGED_PUBLIC_READS=1` and authorize [AI collectors](../VISIBILITY.md) separately.

Server jobs never use your personal CLI login, inbox or ad permissions granted for an individual request. The older direct Telos research API handles topics only. Use the MCP endpoint with persistent storage for hosted website reports. Choosing Telos in a local board leaves that board's reports and credentials on your computer.

**Monitoring tools**

After Website setup, call `configure_monitoring(website, enabled=True)`. You can also specify `categories`, `source`, `engines`, local `platforms` and `run_now`.

Use `monitoring_report(website, limit=8)` to check settings, coverage, sources, actions and history. Each site keeps its latest 60 reports in the owner's workspace. You can retrieve up to 30 at a time. Without filters, `list_campaign_opportunities` also includes each website's latest report summary for the requested period.

### Run local searches with your own keys

Save each key in **Connectors → Open source → Other connectors**. The local worker reads them when it makes a request. You can also use a secret or service manager to pass `XAI_API_KEY` and `PERPLEXITY_API_KEY` as environment variables only to the trusted research process below.

Keep keys out of chat, the repository, the agent's MCP configuration and any shell you use to launch the coding agent. The worker sends your topic to both providers. Grok searches X and evaluates the evidence. Perplexity searches Reddit and news.

#### Start the worker with hidden prompts

On macOS or Linux, open a terminal outside Codex or Claude Code. Go to the repository where you ran `uv sync`. Paste the block below and enter each key when prompted.

```sh
.venv/bin/python - <<'PY'
import getpass
import os
import warnings

warnings.simplefilter("error", getpass.GetPassWarning)
worker_env = os.environ.copy()
worker_env["XAI_API_KEY"] = getpass.getpass("xAI API key: ")
worker_env["PERPLEXITY_API_KEY"] = getpass.getpass("Perplexity API key: ")
worker = ".venv/bin/campaign-mcp"
os.execve(worker, [worker, "research-worker"], worker_env)
PY
```

The prompts hide your input and stop if they can't do so. Your shell history won't contain the keys. Only the worker receives them in its environment. The agent can still read findings from the shared Campaign profile.

Leave the computer awake for the **11 AM and 4 PM Eastern** runs. The worker can catch up after a missed run. Press Ctrl+C to stop it.

For a single run, replace `research-worker` with `research-now` in the block above. To search just one saved topic, use `research-now --topic "inference pricing"`.

A separate terminal limits which processes inherit the keys. If your agent has shell access under the same OS user, isolate the worker, its executable code and its secrets from that user for stronger protection. To let your agent start searches while the keys stay on the server, use [Telos-managed research over browser OAuth](hosting.md#instinct-with-telos-managed-storage).
