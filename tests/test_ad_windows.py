from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest

from campaign_mcp import ad_windows as w, ad_report


def test_windows_are_disjoint_and_cover_year():
    ranges = list(w.windows(date(2026, 12, 20)))
    assert ranges[0] == (7, "2026-12-14", "2026-12-20")
    assert ranges[-1][1] == "2025-12-21"
    assert [(date.fromisoformat(b)-date.fromisoformat(a)).days+1 for _, a, b in ranges] == [7,23,60,90,185]
    for earlier, later in zip(ranges, ranges[1:]):
        assert (date.fromisoformat(earlier[1])-date.fromisoformat(later[2])).days == 1


def test_regional_distinguishes_frequency_reach_and_delay():
    body = ("Shown in Germany\nTimes shown\nA range of the number of times this ad was shown "
            "in the selected location from May 14, 2026 to Sep 21, 2026.\n"
            "A user may have been shown the ad more than once.\n0 – 1K\ninfo\nAudience selection")
    row = w.regional_metrics(body, "DE", "link")
    assert row["impressions"] == "0 – 1K" and "reach" not in row
    assert row["period"] == "May 14, 2026 to Sep 21, 2026"
    assert w.regional_metrics(body, "IE", "link") is None
    delayed = w.regional_metrics("Shown in France\nTimes shown\nData starting on Feb 8, 2027.", "FR", "link")
    assert delayed["available_on"] == "Feb 8, 2027" and "impressions" not in delayed
    assert w.regional_metrics("Shown in Ireland\nTotal number of recipients: 300", "IE", "link")["reach"] == "300"


def test_collects_five_bands_without_fabricating_last_date(monkeypatch):
    import asyncio
    path = "/advertiser/AR12/creative/CR34"
    page = MagicMock()
    image = page.locator.return_value.first.locator.return_value.first
    image.count = AsyncMock(return_value=1)
    image.screenshot = AsyncMock(return_value=b"image")
    monkeypatch.setattr(w.library, "_recognize", lambda _: "Try us")
    listing = AsyncMock(side_effect=[{path:"Vendor"}, {}, {path:"Vendor"}, {}, {}, {path:"Vendor"}, {}, {}])
    monkeypatch.setattr(w, "listing", listing)
    ads, result = [], {}
    asyncio.run(w.collect_listings(page,"vendor.example",ads,[],result,12,date(2026,12,20)))
    assert result["windows_checked"] == [7,30,90,180,365]
    assert result["markets_checked"] == ["DE","FR","IE"]
    assert len(ads) == 1
    row, = ad_report.collected_previews("vendor.example", {"google_ads": ads})
    assert row["windows"] == [7,90] and row["markets"] == ["DE"]
    assert not row.get("last_shown") and row["text"] == "Try us"


