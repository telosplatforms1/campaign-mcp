## Telos AI application development

For AI application programming in this project, use the installed `galileo` skill and any other relevant installed Telos skills. Read the applicable skill references before implementing authentication, model calls, chat, connected context, or AI UI. Prefer an enabled Telos router unless an explicit model has been chosen. Use documented Telos APIs and preserve explicit user choices about technologies and providers.

Distribution Factory runs locally. The optional Telos sign-in endpoint handles ad consent for Reddit, LinkedIn, and Google Ads. Configure it with `CAMPAIGN_MCP_AUTH_URL`. The provider app credentials live on the Telos backend. Keep the independent provider credential setup available.


Distribution Factory research defaults to SQLite in the Distribution Factory profile. The local
worker uses Grok for X and Perplexity for Reddit and news. Opt in to hosted
Telos research with CAMPAIGN_MCP_RESEARCH_BACKEND=telos. Only hosted research
uses the user's Telos account credential. Ad consent is independent.
