"""Choose the first action from the current owner's saved brand files."""
from dataclasses import dataclass
from urllib.parse import urlsplit

AUDIT = ("PRODUCT.md", "CLIENTS.md", "COMPETITION.md", "BRAND.md", "DESIGN.md")
COMPLETE_AUDIT = "# Website audit\n\nCoverage: complete\n"
AD_DEFAULTS = (
    "New and incomplete onboarding includes previous ad performance and competitor ad research by default. "
    "Use existing authorized brand data and free public sources only. Respect setup-only requests and research opt-outs. "
)
AD_HISTORY = (
    "Review previous ad performance once the brand is identified. Call discovery_report and compare_ad_results "
    "for this brand and check supplied exports. For the last 30 completed days unless another range was specified, use existing "
    "read-only reporting access for accounts already selected for this brand. Use google_ad_history, reddit_ad_history, "
    "linkedin_ad_history, openai_ad_history or equivalent authorized connector reports, including paused ads. "
    "Use ads_summary only when all included accounts belong to this brand. Deduplicate overlapping sources. "
    "Report dates, spend by currency, impressions, clicks and raw CTR. Check conversion tracking before reporting ROAS "
    "and use only verified attributed paid revenue. Keep verified landing-page CTR separate from raw CTR. "
    "Label older saved results by date. If access or attribution is missing or ambiguous, report the gap and continue "
    "without sign-in. Never treat missing results as zero or use sample data. "
    "Continue competitor research even without first-party ad history. Skip live browsing when declined. "
)
PUBLIC_SITE = (
    "During new or incomplete onboarding, as soon as the user supplies their website, even as a bare domain "
    "in reply to the URL question, call audit_website immediately with the supplied URL without asking for confirmation. "
    "Skip browsing if the user declines browsing or requests setup only. Reuse complete WEBSITE.md unless a refresh "
    "was requested. Finish the missing product, customer, competitor, positioning and design research in the same turn. "
    + AD_DEFAULTS
)


def brand_key(value: str) -> str:
    value = value.strip().lower()
    if "://" in value:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
            raise ValueError("Use a public website URL without credentials.")
        value = url.hostname
    value = value.removesuffix(".")
    if not value or len(value) > 100 or any(not part for part in value.split(".")) or not all(
        c.isascii() and (c.isalnum() or c in "-_.") for c in value
    ):
        raise ValueError("Use a website domain, or a name containing letters, numbers, hyphens or underscores.")
    return value


def website_in(topic: str) -> str:
    sites = {}
    for word in topic.split():
        word = word.strip("()[]<>,.!?\"'")
        if "." not in word or "@" in word:
            continue
        try:
            host = brand_key(word if "://" in word else "https://" + word)
        except ValueError:
            continue
        if "." in host and host.split(".")[-1].isalpha() and not host.endswith(".md"):
            sites[host] = word
    return next(iter(sites.values())) if len(sites) == 1 else ""


@dataclass(frozen=True)
class Start:
    brand: str
    missing: tuple[str, ...]
    action: str
    legacy: bool = False

    @property
    def review_ads(self) -> bool:
        return self.action in ("new", "partial") and "." in self.brand

    def instructions(self):
        if self.action == "choose_brand":
            return "Ask which saved brand to continue or whether this is a new website. Wait for the answer."
        if self.action == "resume":
            backfill = (" For an explicitly requested audit, call audit_website once to add missing WEBSITE.md "
                        "unless browsing was declined. Preserve saved work." if self.legacy else "")
            return f"Resume {self.brand}. Read PROGRESS.md if present. Do not repeat onboarding." + backfill
        if not self.brand:
            return "Welcome the new user. Ask only for the marketing website URL. " + PUBLIC_SITE
        first = "Welcome the new user." if self.action == "new" else "Continue the partial audit without repeating saved work."
        return (f"{first} Brand key: {self.brand}. Missing: {', '.join(self.missing)}. "
                f"{PUBLIC_SITE if '.' in self.brand else 'Ask only for the marketing website URL.'} "
                "Do not ask for a design file, screenshots, landing page or campaign brief up front.")


def select(website, brands):
    if website:
        key = brand_key(website if "://" in website or "/" not in website else "https://" + website)
        # Prefer an exact existing key, then a single www alias. Never combine two existing profiles.
        alias = key.removeprefix("www.") if key.startswith("www.") else "www." + key
        if key in brands:
            return key
        if alias in brands:
            return alias
        return key.removeprefix("www.") if key.count(".") > 1 else key
    return brands[0] if len(brands) == 1 else ""


def resolve(website, brands, documents, has_design):
    key = select(website, brands)
    if not key and brands:
        return Start("", AUDIT, "choose_brand")
    missing = tuple(name for name in AUDIT if not (has_design if name == "DESIGN.md" else
                    documents.get(name, {}).get("content", "").strip()))
    coverage = documents.get("WEBSITE.md", {}).get("content", "")
    if coverage and not coverage.startswith(COMPLETE_AUDIT):
        missing += ("WEBSITE.md",)
    return Start(key, missing, "resume" if not missing else "partial" if key in brands else "new", legacy=not coverage and "." in key)


def current(website=""):
    from . import designs
    brands = designs._saved_brands()
    key = select(website, brands)
    documents = designs.get_brand_profile(key)["documents"] if key in brands else {}
    design = designs.get_brand_design(key) if key in brands else {}
    return resolve(website, brands, documents, bool(design.get("content", "").strip()))
