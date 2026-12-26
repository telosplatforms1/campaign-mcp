from types import SimpleNamespace

import anyio
import pytest

from campaign_mcp import board_returns as returns


def _report():
    day = dict(date="2026-12-17", currency="CAD", spend=10, roas=5)
    campaign = dict(id="c", currency="CAD", spend=10, roas=5)
    account = dict(id="a", daily=[day], campaigns=[campaign])
    return dict(day=day["date"], end=day["date"], providers=[dict(platform="meta", accounts=[account])])


def test_stripe_takes_priority_with_refunds_and_no_double_count(monkeypatch):
    report = _report()
    monkeypatch.setenv("DF_STRIPE_SITE", "example.org")
    monkeypatch.setenv("DF_STRIPE_READ_KEY", "rk_live_fixture")
    charge = dict(id="one", status="succeeded", captured=True, disputed=False, livemode=True,
                  currency="cad", amount_captured=2500, amount_refunded=500, created=1797465600,
                  metadata=dict(ad_platform="meta", ad_account_id="a", campaign_id="c"))
    charges = [SimpleNamespace(**{**charge, **change}) for change in [
        {}, {}, dict(id="two", livemode=False), dict(id="three", disputed=True),
        dict(id="four", currency="usd"), dict(id="five", metadata={}), dict(id="six", status="failed")]]
    monkeypatch.setattr(returns, "_stripe_read", lambda *args: returns._stripe_totals(charges))
    account = report["providers"][0]["accounts"][0]
    anyio.run(returns.apply_stripe, report, "other.org")
    assert account["daily"][0]["roas"] == 5
    anyio.run(returns.apply_stripe, report, "example.org")
    for target in (account["daily"][0], account["campaigns"][0]):
        assert target["roas_source"] == "Stripe"
        assert target["roas"] == 2
    charges[0].amount_refunded = 2500
    anyio.run(returns.apply_stripe, report, "example.org")
    assert account["daily"][0]["roas"] == 0


@pytest.mark.parametrize("platform", ["google", "reddit", "meta"])
def test_provider_fallback_on_stripe_error(monkeypatch, platform):
    report = _report()
    account = report["providers"][0]["accounts"][0]
    day = report["day"]

    async def read(name, local, **args):
        if platform == "google":
            return {"results": [dict(segments=dict(date=day, conversionActionCategory=category),
                                     campaign=dict(id="c"), metrics=dict(allConversionsValue=value))
                                for category, value in [("SIGNUP", 200), ("PURCHASE", 15)]]}
        return {"data": [dict(campaign_id="c", date=day, spend=10000000, conversion_roas=1.5)]}

    async def entities(call, args):
        yield dict(id="a" if args["level"] == "ad_account" else "c",
                   date_start=day, date_stop=day, purchase_roas={"value": "1.5"})

    def unavailable(*args):
        raise TimeoutError()

    anyio.run(returns.apply_provider, platform, read, None, entities, day, day, account)
    monkeypatch.setenv("DF_STRIPE_SITE", "example.org")
    monkeypatch.setenv("DF_STRIPE_READ_KEY", "rk_live_fixture")
    monkeypatch.setattr(returns, "_stripe_read", unavailable)
    anyio.run(returns.apply_stripe, report, "example.org")
    for target in (account["daily"][0], account["campaigns"][0]):
        assert target["roas"] == 1.5
        assert target["roas_source"] == platform.title() + " Ads"
