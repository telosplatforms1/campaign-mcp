"""Public setup directions shared by the board and both Distribution Factory MCP catalogs."""

from typing import Any, Literal
from urllib.parse import urlsplit

from . import ads_mcp, connector_store, reddit, telos_sign_in

Approach = Literal["open_source", "telos"]
INSTRUCTIONS = (
    "For connector setup, key requests or connection errors call connector_setup_guide directly. Skip unrelated onboarding. "
    "Honor the explicit approach, otherwise reuse distribution_setup(website).approach if known. "
    "Ask only if still unknown. Never repeat the setup choice after an error. "
    "Give only the selected guide's direct links, ordered steps, access, callback, costs, verification and recovery. "
    "For a private Connectors link call open_creative_board(approach=the selected mode) if available. "
    "Open source: Connectors → Open source → provider row → Setup for credentials, or Connect for browser consent. "
    "Select the mode BEFORE Setup guides. Keep app secrets, keys, tokens and authorization codes out of chat. "
    "Users enter credentials in the app and approve consent. Never give local developer instructions for Telos. "
    "For Telos ad sign-in use connect_ad_accounts for the requested platforms with read_only=true unless ad access "
    "was explicitly requested. Share the fresh sign-in link only. After Telos login, request the platform link "
    "with the same scope or return to Connectors → Telos before selecting the provider. Accounts update automatically "
    "after Telos login and after provider consent. Never send reporting users to the hosted "
    "Ad Connections management page. Respect setup_required as unavailable. Verify only after the user finishes."
)
NAMES = {
    "ad_export": "PostHog ad clicks", "wordpress": "WordPress publishing",
    "search_console": "Google Search Console",
    "reddit": "Reddit Ads", "linkedin": "LinkedIn Ads", "google": "Google Ads", "x": "X Ads",
    "meta": "Meta Ads", "openai": "ChatGPT Ads", "tiktok": "TikTok Ads", "microsoft": "Microsoft Advertising",
    "github": "GitHub", "posthog": "PostHog", "research": "Research signals", "xai": "xAI",
    "exa": "Exa", "parallel": "Parallel",
    "perplexity": "Perplexity", "dataforseo": "DataForSEO", "ai_search": "AI search", "haro": "HARO", "connectively": "Connectively",
    "email": "Email digests", "x_library": "X Ads Repository", "reddit_data": "Reddit Data API",
}
FIELD_LABELS = {
    "EXA_API_KEY": "Search API key", "PARALLEL_API_KEY": "Search API key",
    "REDDIT_DATA_TOKEN": "Data API OAuth access token (read)",
    "REDDIT_DATA_USER_AGENT": "Registered user agent",
    "REDDIT_DATA_APPROVAL": "Written approval reference",
    "DF_WP_SITE": "Website domain", "DF_WP_USER": "WordPress username",
    "DF_WP_APP_PASSWORD": "Application password (without spaces)",
    "DF_POSTHOG_SITE": "Website domain", "DF_AD_ACCOUNTS": "Ad accounts (JSON)",
    "DF_POSTHOG_REGION": "Project region (us or eu)", "DF_POSTHOG_PROJECT_KEY": "Project ingestion key",
    "CAMPAIGN_MCP_X_LIBRARY_TOKEN": "App bearer token",
    "DATAFORSEO_LOGIN": "API login", "DATAFORSEO_PASSWORD": "API password",
    "META_ADS_CLIENT_ID": "App ID", "GOOGLE_ADS_CLIENT_ID": "Desktop client ID",
    "GOOGLE_ADS_CLIENT_SECRET": "Client secret", "REDDIT_ADS_CLIENT_SECRET": "Client secret",
    "OPENAI_ADS_API_KEY": "Advertiser API key", "XAI_API_KEY": "API key", "PERPLEXITY_API_KEY": "API key",
}
AD_COST = "Connecting does not launch ads. Provider access terms and ad spend are separate."
CONSENT = ("The Connect dialog opens automatically after saving. Only if it is closed, click Connect. "
           "For reports choose Reporting only, then Continue. Approve access in the browser. Access is verified automatically.")
KEY_COST = "Optional. Live API requests may use paid credits. Saved reports remain available without a key."
ADS_KEY = ("Ads Manager", "https://ads.openai.com/")
ADS_KEY_DOCS = ("Advertiser API", "https://developers.openai.com/ads/api-overview")
XAI = ("xAI API keys", "https://console.x.ai/team/default/api-keys")
PPLX = ("Perplexity console", "https://console.perplexity.ai/")
HARO = ("HARO signup", "https://www.helpareporter.com/")
FEED = ("Connectively MCP", "https://www.connectively.us/mcp")
GITHUB = ("GitHub", "https://github.com/")
POSTHOG = ("PostHog projects", "https://posthog.com/docs/settings/projects")


def _entry(links, steps, access, fix, cost=AD_COST, callback=None):
    return {"links": [{"label": label, "url": url} for label, url in links],
            "steps": steps, "access": access, "cost": cost, "troubleshooting": fix, "callback": callback}


def _local():
    return {
        "wordpress": _entry([("Application passwords", "https://wordpress.org/documentation/article/users-your-profile-screen/")],
            ["Create an application password in your WordPress user profile.",
             "Enter the exact domain without https://, username and application password.",
             "Review each queued article before approving its category and publication time."],
            "Use a dedicated author account on this domain.", "Verify the site and application password.",
            "Only approved posts are eligible for the publication queue."),
        "ad_export": _entry([POSTHOG],
            ["Choose the project and enter the exact website domain, project region and ingestion key.",
             'Use one account per provider, for example [{"platform":"google","account_id":"123","timezone":"UTC"}].',
             "Preview with sync_ad_clicks before approving recurring exports."],
            "Read-only ad access through Telos and a PostHog project ingestion key.",
            "Check the account IDs, time zones, project and region.", "PostHog usage limits apply."),
        "reddit": _entry(
            [("Reddit Developer Portal", "https://ads.reddit.com/business/developer-applications"),
             ("Reddit setup help", "https://ads-api.reddit.com/docs/v3/guides/quick-start/create-dev-app")],
            ["Sign in as a verified business admin. Under Business → Developer Portal, choose Add Apps → Create an app.",
             "Add a name, website and admin contact. Register the exact redirect URL below and create the app.",
             "Copy the app ID into Client ID and the secret into Client secret. Select Save credentials.", CONSENT],
            "Reddit Ads account access with adsread. Request adsedit only for approved changes.",
            "Check the business, admin role and exact redirect URL. Reconnect when the short-lived grant expires.",
            callback=f"http://127.0.0.1:{reddit.CALLBACK_PORT}{reddit.CALLBACK_PATH}"),
        "linkedin": _entry(
            [("LinkedIn Developer Portal", "https://www.linkedin.com/developers/apps"),
             ("Native OAuth", "https://learn.microsoft.com/en-us/linkedin/shared/authentication/authorization-code-flow-native")],
            ["Select or create an app and verify its associated LinkedIn Page.",
             "Under Products, request Advertising API access. Confirm that LinkedIn has enabled native OAuth with PKCE.",
             "Open Auth, copy the Client ID into Setup and save. The desktop app handles the loopback redirect.", CONSENT],
            "Reporting uses r_ads and r_ads_reporting. Ads require rw_ads and w_organization_social with a suitable Page role.",
            "If authorization fails, check product approval, native OAuth support and the ad accounts allowed for the app."),
        "google": _entry(
            [("Google Ads API access", "https://console.cloud.google.com/google/ads-apis/overview"),
             ("OAuth clients", "https://console.cloud.google.com/auth/clients"),
             ("Access levels", "https://developers.google.com/google-ads/api/docs/api-policy/developer-token")],
            ["Select your Google Cloud project and enable the Google Ads API. Request production access for real accounts.",
             "Configure the consent screen and add test users if required. In Clients, create a Desktop app OAuth client.",
             "Enter its client ID and client secret. Select Continue to Google and approve the Ads scope.",
             "Return to Connectors and confirm the intended Ads account."],
            "Google requests the full adwords scope. Ad changes still require separate approval. No developer token is required.",
            "Use the same Cloud project for API access and OAuth. Check production approval, test users and ad account roles."),
        "x": _entry(
            [("X Developer Console", "https://console.x.com/"), ("X app settings", "https://docs.x.com/fundamentals/developer-portal")],
            ["Create or select an app with Ads API access. Open its user authentication settings.",
             "Enable OAuth 2.0 for a public Native App. Save the exact callback below.",
             "Copy the OAuth 2.0 Client ID into Setup and save. Keep the client secret private.", CONSENT],
            "Reporting uses ads.read and offline.access. Campaign edits use ads.write. Media uploads use media.",
            "Check Ads API eligibility and the callback. Reconnect if a different installation rotated the token.",
            "X may charge for API usage. Check your developer plan before connecting.",
            f"http://127.0.0.1:{ads_mcp.CALLBACK_PORT}/x/callback"),
        "meta": _entry(
            [("Meta app dashboard", "https://developers.facebook.com/apps/"),
             ("Meta developer docs", "https://developers.facebook.com/docs/")],
            ["Create or select your Meta app. Enable the Ads MCP server use case for managing ads.",
             "Register the exact OAuth callback below and save the app settings.",
             "Copy the App ID from the dashboard into Setup and save. No app secret is needed.", CONSENT],
            "Reporting uses ads_mcp_management and ads_read. Management needs additional permissions and asset access.",
            "Check your app role and business asset permissions. External users may require App Review. Reconnect after expiry.",
            callback=f"http://127.0.0.1:{ads_mcp.CALLBACK_PORT}/meta/callback"),
        "tiktok": _entry(
            [("TikTok Ads Manager", "https://ads.tiktok.com/"),
             ("TikTok Business MCP", "https://business-api.tiktok.com/portal/docs/discover-authorization-servers/v1.3")],
            ["Choose Connect on TikTok Ads. The app registers a public client automatically.",
             "Only if you already have a registered MCP client, use Setup to save its client ID with the callback below.",
             "Sign in to TikTok for Business, select the advertiser and approve access. Return to Connectors."],
            "TikTok uses one MCP scope. Choose Reporting only to restrict changes in Distribution Factory.",
            "Check advertiser membership and the registered callback. Retry Connect after an expired consent.",
            callback=f"http://127.0.0.1:{ads_mcp.CALLBACK_PORT}/tiktok/callback"),
        "openai": _entry(
            [ADS_KEY, ADS_KEY_DOCS],
            ["Open Ads Manager and select the ad account you want to report on.",
             "In Settings, generate an Advertiser API key with the access you need. Copy it when shown.",
             "Enter it in Advertiser API key, select Save credentials."],
            "Use an account-specific read-only advertiser key for reports. A model API key cannot access ads.",
            "If key creation is missing, check Ads Manager access with the account admin. Replace revoked keys in Manage."),
        "x_library": _entry(
            [("X Developer Console", "https://console.x.com/"),
             ("Ads Repository API", "https://help.x.com/en/business-and-advertising/ads-transparency")],
            ["Choose an X developer app with access to user lookup, post lookup and the Ads Repository.",
             "Copy the app bearer token into this form and save it on this device.",
             "In Competitor ads, enter a website and check the X handle before confirming."],
            "Reads public X accounts, promoted posts and EU ad reports.",
            "Check the app token, API access and available credits. X Ads account sign-in is separate.",
            "X user and post lookups can use paid API credits. Review your X spending limit before connecting."),
        "xai": _entry(
            [XAI, ("xAI quickstart", "https://docs.x.ai/docs/tutorial")],
            ["Select your team in the xAI console and review its API credits.",
             "In API Keys, create a key for the research worker with access to the configured Grok model and X search.",
             "Save the key under xAI. Add Perplexity for combined research, then run a topic and check Research signals."],
            "Use the team that owns the research budget. No X Ads app is required.",
            "Complete any browser check yourself. Check API credits, model access and the worker’s device profile.", KEY_COST),
        "dataforseo": _entry(
            [("API Access", "https://app.dataforseo.com/api-access"),
             ("Authentication", "https://docs.dataforseo.com/v3/auth/")],
            ["Open API Access and find the API login and API password.",
             "Save both under DataForSEO on this device.",
             "Ask your agent to preview Google rankings for your website before approving research."],
            "Use the account that funds Google keyword and ranking checks.",
            "Check API credentials and available DataForSEO credit. A website password will not work.", KEY_COST),
        **{
            key: _entry(
                [(NAMES[key] + " dashboard", dashboard), ("Search documentation", docs)],
                ["Use public search in Reddit discovery settings for a limited trial without a key.",
                 "For API access, open the dashboard, check the project budget and obtain a search key.",
                 "Save it here, then select the provider and API keys in Community Answers → Reddit only."],
                "Search receives public queries and audience context. Obtain the required rights for commercial use.",
                "Check search credits and rate limits. A successful search may return no indexed Reddit URLs.",
                "Public access has rate limits. Selecting API keys can use paid credits for each search.")
            for key, dashboard, docs in (
                ("exa", "https://dashboard.exa.ai/", "https://exa.ai/docs/search/quickstart"),
                ("parallel", "https://platform.parallel.ai/", "https://docs.parallel.ai/resources/source-policy"),
            )
        },
        "reddit_data": _entry(
            [("Reddit approval policy", "https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy"),
             ("Data API requirements", "https://support.reddithelp.com/hc/en-us/articles/16160319875092-Reddit-Data-API-Wiki")],
            ["Obtain Reddit’s written approval for your commercial use, including analysis by your selected client.",
             "Use the approved app’s read token, registered user agent and approval reference.",
             "In Community Answers choose Reddit only and select Reddit Data API."],
            "Read access to public discussions. Only use this with a grant covering the intended analysis and storage.",
            "Replace expired tokens with your approved app’s current access token. Check the grant and rate limits.",
            "Commercial terms depend on the agreement with Reddit."),
        "perplexity": _entry(
            [PPLX, ("API key help", "https://docs.perplexity.ai/getting-started/quickstart")],
            ["Choose a project in the API Console and check its billing and credits.",
             "Open API Keys, choose Generate API Key and copy the key before leaving.",
             "Save it under Perplexity. Add xAI for combined research, run a topic and check Research signals."],
            "Use a project key with Search API access for news and Reddit searches.",
            "Check the project, available credits and Search access. Generate a replacement if the key was lost.", KEY_COST),
        "github": _entry(
            [GITHUB, ("Clone a repository", "https://docs.github.com/en/repositories/creating-and-managing-repositories/cloning-a-repository")],
            ["Open your existing checkout or download a repository you can access.",
             "Open that folder in your agent and allow it as the project root. Share only the files needed.",
             "Ask Distribution Factory to identify the project and confirm the domain before reviewing sales tracking."],
            "Local files need no GitHub key. A private repository needs read access to download.",
            "Check the selected workspace folder and domain. For several projects, open the intended checkout.",
            "An existing local folder works offline."),
        "posthog": _entry(
            [POSTHOG, ("PostHog", "https://posthog.com/")],
            ["Select the correct analytics project or open an existing billing report.",
             "Export just the ad IDs, dates, currency, spend and attributed revenue you can verify.",
             "Share the sanitized report with your Distribution Factory agent. Check the matched IDs and reporting period."],
            "Read or export access is enough. Remove identifiers for individual customers. No key is saved here.",
            "Match campaign IDs, time zones and currencies. Leave unavailable revenue unknown.",
            "Importing your own report requires no analytics subscription in Distribution Factory."),
        "research": _entry(
            [XAI, PPLX],
            ["Open Research signals to review saved topics. Live searches are optional.",
             "For live research, use Setup on xAI and Perplexity to save both project keys.",
             "Ask Distribution Factory to run a topic, then check Research signals for new results."],
            "The local worker needs both keys in the same device profile. Live queries send topic text to the providers.",
            "Confirm the local research backend, worker profile, topic and API credits.", KEY_COST),
    }


# Hosted sign-in only requires the advertiser's account, except for ChatGPT Ads.
_HOSTED_ADS = {
    "reddit": ("Reddit Ads", "https://ads.reddit.com/", "Choose a Reddit identity with access to the advertiser’s business."),
    "linkedin": ("Campaign Manager", "https://www.linkedin.com/campaignmanager/", "Use a member with ad account access and a Page role for publishing."),
    "google": ("Google Ads", "https://ads.google.com/", "Choose the Google identity linked to the correct Ads customer. Google requests its full Ads scope."),
    "x": ("X Ads", "https://ads.x.com/", "Sign in with the advertiser’s X identity. Complete any browser check yourself and check your Ads role."),
    "meta": ("Meta Ads Manager", "https://adsmanager.facebook.com/", "Select the correct business and allow the requested ad account and Page assets."),
    "tiktok": ("TikTok Ads Manager", "https://ads.tiktok.com/", "Select the advertiser in TikTok for Business. TikTok uses one MCP scope."),
    "microsoft": ("Microsoft Advertising", "https://ads.microsoft.com/", "Select the Microsoft account and tenant assigned to the advertiser. Review the requested management scope."),
}


def _hosted(origin):
    directory = ("Telos connectors", origin + "/platform/connectors")
    start = ("In Distribution Factory choose Connectors → Telos. For reports choose Reporting only. To create ads choose Reporting and ads or Enable ad management. "
             "If signed out select Sign in to Telos, approve access and return. Accounts load automatically. Refresh the page if the list is stale.")
    finish = "Return to Connectors, confirm the platform and access level."
    guides = {}
    for key, (label, url, permission) in _HOSTED_ADS.items():
        guides[key] = _entry([(label, url)], [
            start, f"After sign-in return to Connectors → Telos to load your accounts. For reports on the "
                   f"{NAMES[key]} row choose Connect → Reporting only → Continue.",
            f"{permission} Review the provider’s permissions and approve in its sign-in window.", finish],
            "Choose reporting access for reports. Telos manages the developer app. Ad changes require separate approval.",
            f"If {NAMES[key]} is unavailable in Telos, skip it. For a missing account, check the provider role. Reconnect an expired sign-in.")
    guides.update({
        "openai": _entry([ADS_KEY, ADS_KEY_DOCS], [
            start, "In Ads Manager, select your ad account. Open Settings and create an Advertiser API key.",
            "On the ChatGPT Ads row in Connectors choose Connect → Continue. Enter the key only on the signed-in Telos page and submit it.", finish],
            "This connection needs an ad account key even with Telos. Choose read-only access for reports.",
            "Check key permissions and the selected ad account. If unavailable on Telos, skip this platform."),
        "github": _entry([("Connect GitHub", origin + "/distribution-factory/connect?setup=github"),
                          ("GitHub app access", "https://github.com/settings/installations")], [
            "Open Connect GitHub and sign in to your Telos workspace.", "Authorize GitHub and choose the correct organization.",
            "Choose only the required repositories. Return to Telos and confirm the repository list."],
            "Read access is enough for review. Only approve write access for requested changes.",
            "Ask an organization owner to approve the installation or add the missing repository.",
            "GitHub plan limits apply to your organization."),
        "posthog": _entry([("Connect PostHog", origin + "/distribution-factory/connect?setup=posthog"),
                           ("Connected applications", "https://posthog.com/docs/settings/account-settings")], [
            "Open Connect PostHog in the right Telos workspace.", "Sign in to PostHog, choose the organization and review project access.",
            "Approve the connection. Return to Telos Connectors and confirm it appears."],
            "Use read access for analytics. No personal API key is needed for this browser flow.",
            "Check the PostHog region and project role. Reauthorize if the app was revoked.",
            "Your PostHog account’s usage limits apply."),
        "research": _entry([directory, ("Telos API keys", origin + "/platform/api-keys")], [
            "Choose the intended Telos workspace and ask the hosted Distribution Factory agent to save a research topic.",
            "Approve research access if prompted. The hosted worker supplies its own provider keys.",
            "Run a topic and review Research signals. Switching the Connectors tab does not change your research backend."],
            "Only a separately configured direct research client needs a Telos key with automations:read and automations:write.",
            "Check workspace membership and research access. Ad sign-in is independent.",
            "Check workspace usage limits before scheduling searches."),
    })
    return guides


def _common():
    return {
        "search_console": _entry([
            ("Enable Search Console API", "https://console.cloud.google.com/apis/library/searchconsole.googleapis.com"),
            ("Desktop OAuth clients", "https://console.cloud.google.com/auth/clients"),
            ("Verified properties", "https://search.google.com/search-console")], [
            "Use local Distribution Factory. Enable Search Console API in your Google Cloud project.",
            "Use your local Google Desktop client or save its downloaded JSON privately as search-console-client.json in the campaign-mcp config directory.",
            "Run search_console_connect with authorize=true and the verified property. Approve in your browser. Only enable allow_sitemaps for sitemap submission.",
            "Verify with search_console_connect without authorization. The callback is http://127.0.0.1 on a temporary port at /callback."],
            "webmasters.readonly for reports or webmasters for sitemap submission. Google Ads consent is separate.",
            "Check property access, API enablement and the device credential store. Reconnect after revocation.",
            "Subject to Google Search Console quotas."),
        "ai_search": _entry([("Telos billing", "https://app.telosplatforms.com/platform/billing"),
                              ("OpenAI pricing", "https://developers.openai.com/api/docs/pricing/")], [
            "Open Wallet, sign in to Telos to see your existing credit balance.",
            "Add credits in Telos if needed. Choose Authorize AI checks in Wallet, then refresh.",
            "Open AEO/GEO, choose Run once and review the question, engines and maximum charge. Scheduling is optional."],
            "Pay per use. Telos charges up to US$0.02 per cited answer, or $0.04 for one question on both default engines. No personal API key is needed.",
            "If collection stops, check Wallet and the last report before resuming. Saved results and page audits remain free.",
            "Wallet charges up to US$0.02 per cited answer per engine. No automatic paid fallback."),
        "haro": _entry([HARO, FEED], [
            "Register as a source using your own email, then confirm your subscription.",
            "Open HARO inbox and choose Topics. Connect Connectively for the feed or choose Import digest for email.",
            "Review the original request and deadline. Write and submit your own response through the indicated channel."],
            "HARO is optional and independent of ad sign-in. Follow each reporter’s rules, including restrictions on AI.",
            "Check spam and subscription confirmation. If a request appears twice, reply only once.",
            "Digest import requires no paid connector."),
        "connectively": _entry([FEED, ("Connectively", "https://www.connectively.us/")], [
            "Open HARO inbox and choose Sign in with Connectively.",
            "Sign in with your own account and approve the request. Use Continue sign-in if the popup is blocked.",
            "Questions update automatically. Check the topic filters. Open the original to respond."],
            "The optional feed uses browser consent. Your own account handles submissions.",
            "If the extension is missing, import a digest. Sign in again after restarting the inbox server.",
            "The free feed can be used without a paid subscription."),
        "email": _entry([HARO, ("Gmail", "https://mail.google.com/"), ("Outlook", "https://outlook.office.com/mail/")], [
            "Confirm your HARO source subscription. Open the digest in your usual mailbox.",
            "Select Import digest in HARO inbox and paste the digest or import the email file. On macOS you can choose Check Apple Mail.",
            "Confirm the publication and deadline against the original email. Reply yourself in your mail app."],
            "Import requires no mailbox password. Approve Apple Mail access only if you want a local mailbox check.",
            "If nothing matches, check Topics and the original sender. Import the digest manually if mailbox access is denied.",
            "No paid mailbox connector is needed."),
    }


def catalog(approach: Approach) -> dict:
    if approach == "telos":
        url = urlsplit(telos_sign_in.connections_page())
        origin = f"{url.scheme}://{url.netloc}"
        if (not url.hostname or url.username is not None or url.password is not None or "\\" in origin or
                not (url.scheme == "https" or url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1"))):
            # An invalid managed origin must not break independent setup or produce an unsafe link.
            guides = _hosted("")
            for guide in guides.values():
                guide["links"] = [link for link in guide["links"] if link["url"].startswith("https://")]
                guide["steps"].insert(0, "Ask your administrator to correct the Telos address before signing in.")
        else:
            guides = _hosted(origin)
    else:
        guides = _local()
    guides.update(_common())
    for key, guide in guides.items():
        fields = connector_store.FIELDS.get(key, ()) if approach == "open_source" else ()
        if approach == "open_source" and fields and key not in {"tiktok", "search_console"}:
            guide["steps"].insert(0, f"In Connectors → Open source find {NAMES[key]} and select Setup, or Manage for saved credentials.")
        guide.update(provider=key, name=NAMES[key], approach=approach,
                     fields={k: FIELD_LABELS.get(k, "Client ID") for k in fields})
    return guides


def connector_setup_guide(provider: str = "", approach: Approach | None = None) -> dict[str, Any]:
    """Get public, step-by-step connector instructions, direct portal links, access, costs and fixes.
    Use for every connector setup question. Pass the provider ID or display name and the chosen
    approach (open_source or telos). Omit provider to list options. Never pass a credential.
    This lookup does not create a sign-in session or request access.
    """
    modes = [approach] if approach else ["open_source", "telos"]
    choices = {mode: catalog(mode) for mode in modes}
    query = provider.strip().casefold()
    key = next((k for k, v in NAMES.items() if query in (k, v.casefold())), None)
    if not key:
        return {"providers": {mode: {k: g["name"] for k, g in rows.items()} for mode, rows in choices.items()},
                "next": "Choose a listed provider and approach for its instructions."}
    guides = [rows[key] for rows in choices.values() if key in rows]
    if not guides and key == "x_library":
        return {"available": False, "provider": key, "alternative": "open_source",
                "message": "Set up X Ads Repository under Open source on this device."}
    if not guides:
        return {"available": False, "provider": key,
                "message": "Microsoft Advertising is available through Telos only." if key == "microsoft"
                else "Telos supplies hosted research keys. See the Research signals guide.",
                "alternative": "telos" if key == "microsoft" else "research"}
    return {"guides": guides, "instructions": INSTRUCTIONS}
