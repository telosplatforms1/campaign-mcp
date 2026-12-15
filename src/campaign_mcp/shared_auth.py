"""Ad platforms Distribution Factory connects to, and scopes shared across modules."""

from typing import Literal, get_args

Provider = Literal["reddit", "linkedin", "google", "x", "meta", "openai", "tiktok"]
PROVIDERS: tuple[Provider, ...] = get_args(Provider)

GOOGLE_SCOPE = "https://www.googleapis.com/auth/adwords"
LINKEDIN_REPORTING_SCOPE = "r_ads_reporting"
