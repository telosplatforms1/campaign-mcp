"""One landing page workflow for campaign planning and Autopilot."""

from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StrictBool, model_validator

from . import backlinks, visibility


COPY_STYLE = (
    "Keep all marketing copy concise and specific to this buyer. Lead with the offer. "
    "Use a short landing page headline, one or two plain sentences and a brief action verb CTA. "
    "Cut hype, filler and repeated claims. Preserve verified facts and any user-approved wording."
)
COPY_INSTRUCTIONS = (
    "Call load_writing_skill for humanizer/SKILL.md and apply Humanizer to the ad and landing page "
    "before sharing or saving them. " + COPY_STYLE
)


LANDING_PAGE_MEASUREMENT = (
    "Measure the first successful landing-page view per consented ad click. Deduplicate reloads and repeated events "
    "and preserve the ad ID and click ID for attribution. "
    "Use discover_sales_sources to locate existing analytics, ad attribution and billing integrations when available. "
    "Every landing page must be able to count its signups. See what the site already does, reuse it, and add only what is missing. "
    "Carry the ad link's utm tags and the ad platform's click ID through every page and CTA link to the signup form, including "
    "onto another domain. Save them with the new account or lead when the visitor has given the consent the site asks for. Report the "
    "signup, and the first payment when the site takes payments, from the site's server through the conversion API of "
    "each platform the campaign uses. When the browser reports the same event, give both the same event ID so it counts once. "
    "Read each platform's current conversion API documentation before writing this. Send visitor data only with advertising consent, "
    "and contact details only hashed the way that platform asks. Keep access tokens in the site's server settings, never in code or chat. "
    "When there is no server code you can change, use the link tags and the platform's browser tag, and say what "
    "that will miss. Test it with stand-in credentials, then list the settings the user must add. "
)

LANDING_PAGE_GUIDANCE = (
    visibility.CONTENT + " " + COPY_INSTRUCTIONS + " "
    "Before designing, inspect the destination workspace for the existing marketing site. "
    "Read its project instructions and inspect a nearby campaign or marketing page, the route or "
    "content configuration, and the shared components. Use this evidence to choose the site, page "
    "location and public URL. If the site or route is ambiguous, ask a focused question before editing. "
    "When a marketing site exists, add the page through its established route or content entry. "
    "Check for URL collisions and follow the site's conventions for locales, navigation and indexing. "
    "Reuse its page shell, header and footer, sections, design tokens, CTA, form, and metadata or tracking "
    "helpers where applicable. Store campaign content and assets where the site keeps page-specific content. "
    "Use load_landing_page_skill and Impeccable when the connected client provides them. Follow "
    "the site's design system for implementation and the brand's DESIGN.md for campaign creative. Keep the "
    "copy concise and match the ad's promise. Ask before building if the audience, offer or CTA is unclear. "
    "Use exactly three content sections in order: a hero banner with the hook, a background image, "
    "and the primary CTA; one short section with the details visitors need; and a closing banner "
    "that repeats the same focused CTA. "
    f"{LANDING_PAGE_MEASUREMENT}"
    "Run the site's relevant checks and preview the new URL through "
    "its normal router or use the connected private landing-page preview tool. Check the shared layout, hero readability and working CTA on desktop and mobile. "
    "In the review, give the page location and preview URL. For approved publication, use the existing "
    "site's deployment workflow when available."
)

def destination(value: str, site: str | None = None) -> str:
    url = HttpUrl(value)
    if (url.scheme != "https" or url.username or url.password or url.port != 443
            or url.query is not None or url.fragment is not None):
        raise ValueError("Use a clean public HTTPS landing page URL.")
    if site and backlinks._host(str(url)) != site:
        raise ValueError("Use the selected website as the landing page destination.")
    return str(url)


class LandingInputs(BaseModel):
    """Copy for a private build. Supply the actual signup URL, never a guessed endpoint."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    site: str = Field(default="", max_length=253)
    signup_url: str = Field(default="", max_length=1500)
    page_title: str = Field(default="", max_length=180)
    page_body: str = Field(default="", max_length=900)
    cta: str = Field(default="", max_length=60)

    @model_validator(mode="after")
    def clean(self):
        if self.site:
            self.site = backlinks._host(self.site if "://" in self.site else "https://" + self.site)
        if self.signup_url:
            self.signup_url = destination(self.signup_url)
        return self


class SitePreview(BaseModel):
    """Agent checks for the current revision. Never fetch arbitrary preview URLs from the worker."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: str = Field(min_length=1, max_length=500, description="Route or content file relative to the marketing repo.")
    public_url: str = Field(max_length=1500)
    preview_url: HttpUrl
    shared_layout: StrictBool
    desktop_checked: StrictBool
    mobile_checked: StrictBool
    cta_and_attribution_checked: StrictBool

    @model_validator(mode="after")
    def validate_preview(self):
        path = PurePosixPath(self.source)
        if path.is_absolute() or ".." in path.parts or not path.name or ":" in self.source or "\\" in self.source:
            raise ValueError("Provide the route or content path inside the site project.")
        if not all((self.shared_layout, self.desktop_checked, self.mobile_checked, self.cta_and_attribution_checked)):
            raise ValueError("Check the shared layout, desktop, mobile, CTA and attribution before saving.")
        url = self.preview_url
        public = HttpUrl(self.public_url)
        local = url.host in ("localhost", "127.0.0.1", "[::1]")
        staging = url.scheme == "https" and url.port == 443 and url.host != public.host and backlinks._belongs(
            url.host, backlinks._host(str(public))
        )
        if (not (local or staging) or url.username or url.password or url.query is not None
                or url.fragment is not None or url.path != public.path):
            raise ValueError("Use the same route on localhost or the site's private staging host without query or fragment.")
        return self
