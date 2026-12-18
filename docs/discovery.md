[Distribution Factory](../README.md) / [Guides](README.md)

# Website audits and buyer questions

[AI answers](#answer-visibility-aeo-and-geo) · [Buyer intent](#buyer-intent) · [Backlinks](#article-inclusion-and-link-monitoring) · [HARO](#website-discovery-and-optional-haro)

## Answer visibility (AEO and GEO)

Start with the [offline walkthrough](../VISIBILITY.md) or ask for an answer visibility audit during setup. Give the agent snapshots of your public pages, your topics and a list of competitors. It uses them to draft content briefs and questions to test. This part is free and needs no API key or subscription.

In **AEO/GEO**, choose **Run once** for pay-per-use research. Only scheduled checks require a monthly spending cap. You can compare engines and decide which cited pages to check for backlinks. The report keeps local model tests separate and leaves missing measurements unknown.

Telos preselects ChatGPT and Gemini for optional AI monitoring. Each cited answer costs up to US$0.02 per engine. Three questions on both cost up to US$0.12. [Set up your wallet](../VISIBILITY.md#optional-ai-monitoring-through-telos) to opt in. If you already run a local setup, see [local tools](../VISIBILITY.md#live-ai-browser-adapters). Page audits, question generation and saved reports remain free.

### Buyer intent

A buyer who needs to rent an H100 today and a student writing a report might both ask for the cheapest GPU. The rest of the question helps your model judge who’s ready to buy.

The dashboard identifies research, provider selection and comparison questions automatically. Saved model scores and their reasoning appear inline when available. See [scoring and data sources](../VISIBILITY.md#buyer-intent-scoring).

## Article inclusion and link monitoring

Use the [editorial workflow](../EDITORIAL.md) to see which articles AI cites and where competitors get links. You can draft a comparison entry with sources, record the owner's decision and track changes to the link. The local reader is optional. You don't need a subscription or a service for sending messages.

## Website discovery and optional HARO

Give the agent your marketing website. After the audit, it uses public topics and competitor names to look for directories, articles and mentions. Ask for a backlink report to review the leads. A link counts only after someone checks the referring page. You can start without an ad account, a connected inbox or a journalist subscription.

- **Skip HARO** is the default. You can add it later.
- **Set up HARO** opens [source signup](https://www.helpareporter.com/). Use your own account to receive digests and submit answers. If you already subscribe, tell the assistant. You don't need to share a password, forward email or use a shared subscription or submission service.
- **Open the [private HARO inbox](../HARO.md)** from the Campaigns sidebar in `campaign-mcp board`, or run `campaign-mcp haro example.com`. Connect your free Connectively account to read open questions. Filter by topic and deadline, write your answer and open the source to submit it. You can also import a digest or allow read-only mailbox checks. The [Connectively MCP extension](https://www.connectively.us/mcp) works on the free plan.
- **Review my HARO requests** uses your authorized Gmail or Outlook connector only when you ask. Keep private requests out of the public queue.

**Enable daily discovery** is a separate choice for each site. For a local subscription, set `daily=True` and `daily_source="codex"` or `"claude"` in `distribution_setup`. Keep the local app or worker running. One search per day sends the public profile and a rotating query to that client and uses plan limits. The default `providers` option requires the research worker and a Perplexity key. A failed client search never switches to a paid API. On Telos, the scheduler uses the signed-in owner's database. Turn off daily discovery to stop future searches. The worker never reads your inbox or submits a response.

Pass a domain to `distribution_setup` to see the saved plan, daily discovery status and HARO preference. Set `haro` to `signup`, `self_managed` or `off`. You confirm your own signup status. Skipping or disabling HARO leaves public discovery and saved work intact. Each website has separate settings under your local OS profile or your hosted Telos account.
