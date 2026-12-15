"""Common dates and derived metrics for ad platform reports."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator


class Traffic(BaseModel):
    impressions: int | None = Field(None, ge=0)
    clicks: int | None = Field(None, ge=0, description="Reported ad clicks, including clicks without a page load.")
    landing_page_views: int | None = Field(None, ge=0, description=(
        "Distinct clicks on this ad with a verified website landing-page load in this period. "
        "Count once per click. Exclude reloads, view-throughs, subsequent pages and unattributed traffic. "
        "Omit when unmeasured. Never substitute raw clicks or pixel event totals."))
    completed_sales: int | None = Field(None, ge=0, description=(
        "Confirmed completed purchases for the reporting period. Use zero only when verified. "
        "Omit if unknown. Never count signups or generic conversions as sales."))

    @model_validator(mode="after")
    def check_traffic(self):
        if self.landing_page_views is not None:
            if self.impressions is None or self.landing_page_views > self.impressions:
                raise ValueError("Verified landing-page views require matching impressions")
            if self.clicks is not None and self.landing_page_views > self.clicks:
                raise ValueError("Count at most one landing-page view per ad click")
            if (getattr(self, "destination", None) or "").casefold() == "platform":
                raise ValueError("On-platform ads cannot have website landing-page views")
        if self.completed_sales == 0 and (getattr(self, "revenue", None) or getattr(self, "payments", None)):
            raise ValueError("Zero completed sales conflicts with recorded payments")
        return self


def sales_status(rows):
    """Keep an unlinked checkout or missing tracking distinct from a measured zero."""
    if any(row.revenue or row.completed_sales or getattr(row, "payments", None) for row in rows):
        return "recorded"
    if rows and all(row.completed_sales == 0 or row.revenue == 0 for row in rows):
        return "confirmed_zero"
    return "unverified"


def traffic_rates(impressions, clicks, landing_page_views):
    return {
        "ctr_pct": ratio(clicks, impressions, 100),
        "landing_page_ctr_pct": ratio(landing_page_views, impressions, 100),
        "click_to_load_pct": ratio(landing_page_views, clicks, 100),
    }


def date_range(start_date: str, end_date: str) -> tuple[date, date]:
    try:
        start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    except ValueError:
        raise ValueError("Use YYYY-MM-DD dates.") from None
    if end < start:
        raise ValueError("The end date must be on or after the start date.")
    return start, end


def ratio(numerator, denominator, scale=1):
    if numerator is None or denominator is None or not Decimal(str(denominator)):
        return None
    return float(Decimal(str(numerator)) * scale / Decimal(str(denominator)))


def delivery_metrics(spend, impressions, clicks) -> dict:
    return {
        "spend": float(spend) if spend is not None else None,
        "impressions": int(impressions) if impressions is not None else None,
        "clicks": int(clicks) if clicks is not None else None,
        "ctr_pct": ratio(clicks, impressions, 100),
        "ecpm": ratio(spend, impressions, 1000),
        "cpc": ratio(spend, clicks),
    }


def metrics(spend, impressions, clicks, conversions, conversion_value) -> dict:
    return {
        **delivery_metrics(spend, impressions, clicks),
        "conversions": float(conversions) if conversions is not None else None,
        "conversion_value": float(conversion_value) if conversion_value is not None else None,
        "cpa": ratio(spend, conversions),
        "roas": ratio(conversion_value, spend),
    }
