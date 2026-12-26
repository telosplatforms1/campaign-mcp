# Campaign site integration

Read campaign.json first. A draft is private until the owner approves publication.
For build mode, adapt index.html to the site's layout and put the CSS and JS beside it.
Confirm the final route, wording and signup destination. An incomplete draft must stay private.
For reuse, keep the page and include tracking-snippet.html in its layout only if
equivalent tracking is missing. Serve campaign-attribution.js at the path shown
in the snippet. The configured signup URL matches links by HTTPS origin and path.
Use the tagged links for their respective ads. The provider appends its click ID.

1. Load campaign-attribution.js with defer. Mark only trusted signup links with
   data-df-signup. Use the site's consent manager to call window.dfAttribution?.consent(true)
   after advertising consent and consent(false) on denial or withdrawal. Replace the
   example controls when using the site's consent manager. Forward df_landing and df_cta
   from dataLayer or df:attribution once, using event_id to deduplicate.
2. On the signup domain, get consent from your own trusted consent state. Use capture
   from attribution-server.mjs on the incoming absolute URL. Keep the result with the
   authenticated signup session through redirects, then persist it with the new account.
   Never accept a browser assertion of payment or consent.
3. At successful signup call conversion with kind signup, the server account ID, stored
   tags, current consent and your transactional enqueue function. In your verified
   payment webhook pass kind purchase and the first settled payment from your ledger
   with first, settled, value in major units and currency. Recheck consent before dispatch.
   Use a unique event_id column and the same ID for retries and browser duplicates.
4. Connect the outbox to the site's existing provider conversion APIs. Resolve the
   provider account from trusted configuration. Store accepted receipt IDs. Keep keys
   server-side. This module never fabricates receipts or sends conversions by itself.
5. Exercise the site's trusted CAMPAIGN_MCP_TRACKING_PROBE with sandbox checkout
   and authentic test acknowledgements. Verify both consent paths and retries. Report unresolved attribution as a warning.
   Never send a live test conversion.
