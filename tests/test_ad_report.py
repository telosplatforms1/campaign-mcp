from unittest.mock import Mock

from campaign_mcp import ad_report as ads

URL = "https://adstransparency.google.com/advertiser/AR123/creative/CR456"


def test_all_cards_survive_missing_or_unrelated_metadata():
    card = dict(source_url=URL, advertiser="Agency", ocr_text="Try now")
    cards = list(ads.collected_previews("vendor.example", {"google_ads": [
        card, card, {}, dict(source_url="javascript:alert(1)", ocr_text="Unlinked")
    ]}))
    assert len(cards) == 4
    assert cards[0]["source_url"] == URL and cards[0]["text"] == "Try now"
    assert cards[2]["text"] == ""
    assert cards[3]["text"] == "Unlinked" and not cards[3]["source_url"]


def run(monkeypatch, assess, cards):
    candidates = [dict(domain=f"vendor{i}.example") for i in range(15)]
    monkeypatch.setattr(ads.market, "discover_candidates", lambda *a, **kw: (candidates, []))
    lookup = Mock(return_value=[cards] + [[] for _ in candidates[1:]])
    result = ads.generate("brand.example", dict(read=1, pages=[dict(title="Brand", excerpt="Hosting")]),
                          ask=None, search=None, assess=assess, lookup_many=lookup)
    lookup.assert_called_once_with([c["domain"] for c in candidates])
    assert len(result["breakdown"]) == 15
    assert result["breakdown"][0]["ads"] == cards
    return result


def test_free_text_needs_no_ids_status_quotes_or_length_limit(monkeypatch):
    text = "A promise of simpler deployments. " * 20
    assess = Mock(return_value=text + "\nHistory: Seen across periods.")
    result = run(monkeypatch, assess, [dict(advertiser="Agency", text="Ship", windows=[7, 365])])
    assess.assert_called_once()
    assert "Agency" in assess.call_args.args[0] and "Ship" in assess.call_args.args[0]
    assert result["summary"] == text.strip() and result["history"] == "Seen across periods."


def test_optional_history(monkeypatch):
    result = run(monkeypatch, Mock(return_value="Only prose."), [dict(text="Ship")])
    assert result["summary"] == "Only prose." and result["history"] == ""


def test_timeout_leaves_sources_available(monkeypatch):
    assess = Mock(side_effect=TimeoutError())
    assert run(monkeypatch, assess, [dict(text="Ship")])["summary"] == ""
    assess.assert_called_once()


def test_empty_sample(monkeypatch):
    assess = Mock()
    assert run(monkeypatch, assess, [])["summary"] == ""
    assess.assert_not_called()
