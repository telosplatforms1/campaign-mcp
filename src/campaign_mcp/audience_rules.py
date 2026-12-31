"""Offline checks for the filters each direct delivery connector can send."""
import re

from . import linkedin_ads

DIRECT = frozenset({"linkedin_post", "google_display", "chatgpt_card", "x_post",
                    "facebook_post", "instagram_post"})
X_AGES = (18, 21, 25, 35, 50)


def values(text):
    return list(dict.fromkeys(part.strip() for part in re.split(r"[,\n]", text or "") if part.strip()))


def issue(item):
    placement = item["placement"]
    plan = item.get("targeting") or {}
    age = plan.get("age_min")
    language = (plan.get("language") or "").strip()
    terms = (plan.get("terms") or "").strip()
    countries = plan.get("countries") or []
    if placement == "instagram_carousel":
        return "Use only countries and minimum age for Instagram carousels." if language or terms else ""
    if placement not in DIRECT:
        # Manual placements have no direct connector to validate against.
        return ""
    if terms and not values(terms):
        return "Enter audience terms or clear the field."
    if placement in {"linkedin_post", "google_display", "chatgpt_card"}:
        problems = []
        if age:
            problems.append(f"Remove the {age}+ minimum age.")
        if language and (placement != "linkedin_post" or language.lower() not in ("en", "english", "en_us")):
            problems.append("Choose English." if placement == "linkedin_post" else "Clear the language filter.")
        if placement == "google_display" and terms:
            problems.append("Remove keywords for Google Display.")
        if placement == "linkedin_post":
            if set(countries) - linkedin_ads.GEO.keys():
                problems.append("Choose only the US and Canada for LinkedIn.")
            try:
                filters = linkedin_ads.filters(terms)
                for label in filters.get("staffCountRanges", []):
                    linkedin_ads.staff_range(label)
            except linkedin_ads.LinkedInAdsError as exc:
                problems.append(str(exc))
        return " ".join(problems)
    if placement == "x_post":
        if age and age not in X_AGES:
            return "Choose Any or a minimum age of 18, 21, 25, 35 or 50 for X."
        if language and len(values(language)) != 1:
            return "Choose one language for X."
        if len(values(terms)) + len(countries) + bool(age) + bool(language) > 500:
            return "Choose up to 500 X targeting criteria."
    if placement in {"facebook_post", "instagram_post"}:
        for raw, label in ((language, "locale"), (terms, "interest")):
            ids = values(raw)
            if raw and (not ids or any(not re.fullmatch("[1-9][0-9]{0,19}", v) for v in ids)):
                return f"Use numeric Meta {label} IDs separated by commas, or clear that filter."
    return ""
