[Distribution Factory](../README.md) / [Guides](README.md)

# Hosted and sandbox setup

[Shared accounts](#shared-distribution-factory-in-galileo-instinct-and-claude) · [Instinct](#instinct-with-telos-managed-storage) · [Direct API access](#optional-telos-hosting) · [Sandbox storage](#persistent-sandbox-storage) · [Private service](#private-service)

## Shared Distribution Factory in Galileo, Instinct, and Claude

Use the same Telos Distribution Factory URL and Telos account in each client.

- In Galileo, choose the **Distribution Factory** connector.
- In Instinct, connect to the remote MCP directly or run `campaign-mcp serve-instinct`. Set `CAMPAIGN_MCP_INSTINCT_MCP_URL` to the endpoint and `CAMPAIGN_MCP_INSTINCT_TOKEN_FILE` to the path to your token file.
- In local Claude, add the Telos URL as an HTTP MCP connection and approve access in your browser.

The full connection grants `campaign:read`, `campaign:research`, `campaign:preview` and `campaign:ads`. If you previously granted read-only access, you'll need to approve the new permissions.

Find an existing draft with `list_ad_drafts`, create a proposal with `prepare_ad` or save a Reddit copy with `reddit_ads_preview_paused_copy`. Open the returned `review_url` in Telos to check the creative and approve the exact revision for the platforms you select.

You can then ask any connected client to create the approved paused ad on Google, LinkedIn or Reddit. The ad provider asks for write access separately. The standalone stdio profile still uses local storage.

## Instinct with Telos-managed storage

Instinct and other MCP clients connect to Telos over OAuth. Local and hosted installations share a tool catalog. The hosted endpoint lists only the tools your account and environment can use.

The first Campaign request calls `setup_campaign` to create or open your private SQLite file. Saving a topic schedules the first search. The worker checks that file at 11 AM and 4 PM in `America/Toronto` and runs searches even when your chat is closed.

Ask Instinct to run research now to queue every saved topic, or name just one. The worker saves results in the same file, tracks the status of each manual run and leaves the daily schedule unchanged.

Telos identifies your account to the private worker. The worker uses a persistent Railway volume and Telos's xAI and Perplexity credentials. Your client can check the schedule and status and read saved topics and opportunities through the same gateway.

## Optional Telos hosting

For a coding agent, connect to the [hosted Distribution Factory over OAuth](#shared-distribution-factory-in-galileo-instinct-and-claude). Use the settings below only if a trusted local MCP process needs to call the Telos research API directly.

Set `CAMPAIGN_MCP_RESEARCH_BACKEND=telos` in the MCP process to use your Telos account's topics, storage and schedule. Your CLI sign-in needs `automations:read` to read data and `automations:write` to make changes. You can also supply `CAMPAIGN_MCP_TELOS_API_KEY` with those permissions through the process's secret store.

Set `CAMPAIGN_MCP_TELOS_URL` if you use a different Telos origin. Each backend keeps its own topics and findings.

## Persistent sandbox storage

Set `CAMPAIGN_MCP_SANDBOX_FILE` to an absolute path on your persistent sandbox disk. Use the same path for `serve`, draft commands and research. This SQLite file holds topics, findings, brand references, drafts and their images. Leave the setting unset to use the usual profile files.

Schedule `campaign-mcp research-due` with the same setting at 11 AM and 4 PM in `America/Toronto`. The command searches topics that are due and skips any already running. An external scheduler can wake the sandbox before calling it. Website checks can run without provider keys. Live web searches need an active research source.

## Private service

Run `campaign-mcp serve-http` to serve the shared catalog at `/mcp`. The Dockerfile uses the same entry point.

- Set `RAILWAY_VOLUME_MOUNT_PATH` to the persistent volume mount. Each Telos user gets a private file there.
- Configure `PORT` (default 8000) and a random `CAMPAIGN_REPORTING_SERVICE_KEY` of at least 32 characters.
- Set `GOOGLE_ADS_DEVELOPER_TOKEN` if your Google Ads deployment requires it.

Run this service on a private network behind a trusted gateway. The gateway authenticates users, verifies access and sends the service key as a bearer credential.

For a reporting request, send only the provider grants that user needs in `X-Campaign-Grants`. Encode a JSON object keyed by provider as URL-safe base64. Each entry contains `access_token`, `expires_at` (Unix seconds) and `scopes` (a list of strings). The service uses these values only for the current request.

Use HTTPS or encrypted private networking. Keep credential headers out of request logs. The local stdio entry point continues to use your local profile.
