# Ad Performance ROAS

The private board can read Stripe charges on refresh. Configure the process that starts the board with two environment variables using your secret manager.

- Set `DF_STRIPE_SITE` to the exact saved site, such as `telosplatforms.com`.
- Set `DF_STRIPE_READ_KEY` to a restricted live Stripe key with Charges read permission only. Keep the key out of chat, browser settings and source control.

Use the site's own Stripe account. A chat connector sign-in does not configure the local server. Restart the board after changing its environment.

For each attributed charge, the payment integration must supply the following charge metadata, using the exact IDs shown in the campaign URL.

| Metadata key | Value |
| --- | --- |
| `ad_platform` | Platform identifier such as `meta`, `google` or `reddit` |
| `ad_account_id` | Advertising account ID |
| `campaign_id` | Advertising campaign ID |

The board uses the charge creation date in UTC. It sums successful captured charges minus refunds, excludes disputed charges, and counts each charge ID once. It matches currencies without conversion and supports CAD, USD, EUR, GBP, AUD, NZD and CHF. Each daily account point and each campaign total uses one source. A matched fully refunded charge counts as zero. A missing match leaves the fallback in place. Partial tagging can understate returns.

Priority is matched Stripe charges, saved verified billing, live provider purchase reporting, then saved purchase observations. The live reports use Google Ads purchase-category conversion value, Meta purchase ROAS and Reddit purchase ROAS. Provider attribution windows and reporting dates may differ from Stripe. A provider zero describes what that platform reported, even if its tracking is incomplete. A dash or gap means no usable value or no spend.

Hover a daily point or campaign ROAS to inspect its source. Confirm that an attributed payment appears under Stripe after refresh before relying on billing attribution.
