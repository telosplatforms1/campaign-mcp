import asyncio
import json

import pytest

from campaign_mcp import linkedin_ads as li, targeting_options as api
from campaign_mcp.drafts import DraftError


def test_linkedin_read_and_launch(monkeypatch):
    monkeypatch.setattr(li.oauth, "load_grant", lambda *_: None)
    monkeypatch.setattr(li, "_headers", lambda _: {})
    def find(client, path, query):
        if path == "audienceCounts":
            assert "q=targetingCriteriaV2" in query
            assert "101174742" in query and "en_US" in query and "seniority%3A8" in query
            yield {"total": 5000}
        elif "staffCountRanges" in query:
            yield {"name": "51–200", "urn": "urn:li:staffCountRange:(51,200)"}
        else:
            assert "seniorities" in query and "q=adTargetingFacet" in query
            yield {"name": "CXO", "urn": "urn:li:seniority:8"}
    monkeypatch.setattr(li, "_find", find)
    assert li.targeting_options("staffCountRanges")["options"][0]["value"] == "51-200"
    assert li.targeting_options("seniorities")["options"][0]["label"] == "CXO"
    assert li.estimate_audience(["CA"], "Seniority: CXO") == {"count":5000}
    with pytest.raises(li.LinkedInAdsError):
        li.filters("Job titles: CFO\nSeniority: CXO")
    with pytest.raises(li.LinkedInAdsError):
        li.targeting_options("../accounts")


def test_unknown_facet_cannot_call_provider(monkeypatch):
    async def fail(*args):
        pytest.fail("unexpected call")
    monkeypatch.setattr(api.ig, "_call", fail)
    for placement in ("apple_search", "other", "x_post", "linkedin_post", "google_display"):
        with pytest.raises(DraftError):
            asyncio.run(api.lookup(api.Lookup(placement=placement,facet="create_campaign"),object()))


@pytest.mark.parametrize("placement,facet,value", [
    ("instagram_post","terms","77"), ("facebook_post","language","6"),
    ("x_post","language","fr"), ("youtube_short","countries","CA"), ("google_search","terms","AI"),
    ("bing_search","language","French"), ("chatgpt_card","terms","AI"), ("reddit_post","terms","finance"),
    ("tiktok_video","language","fr"), ("linkedin_post","titles","Chief Financial Officer"),
])
def test_read_adapter(monkeypatch, placement, facet, value):
    async def read(grant, name, args):
        if name=="meta_ads_call_tool":
            if args["name"]=="ads_get_ad_accounts":
                return {"ad_accounts":[{"ad_account_id":"1"}]}
            assert args["name"]=="ads_get_ad_entities"
            return {"ad_entities":json.dumps([{"targeting":{"locales":[6],"flexible_spec":[
                {"interests":[{"id":"77","name":"Finance"}]}]}}])}
        if name=="x_ads_call_tool":
            return {"data":[{"name":"French","targeting_value":"fr"}]}
        if name=="google_ads_auth_status":
            return {"accounts":["customers/1"]}
        if name=="google_ads_search":
            return {"results":[{"geoTargetConstant":{"name":"Canada","countryCode":"CA"},
                                "adGroupCriterion":{"keyword":{"text":"AI"}}}]}
        if name=="microsoft_ads_report":
            return {"Entities":[{"AdvertiserAccount":{"Id":1,"ParentCustomerId":2},
                                 "Campaign":{"Languages":["French"]}}]}
        if name=="openai_ads_list_inventory":
            return {"data":[{"context_hints":["AI"]}]}
        if name=="tiktok_ads_list_tools":
            return {"tools":[{"name":"get_languages","input_schema":{}}]}
        if name=="tiktok_ads_call_tool":
            return {"languages":[{"name":"French","code":"fr"}]}
        assert name in ("reddit_ads_targeting_communities","linkedin_ads_targeting_options")
        return {"options":[dict(value=value,label=value)]}
    monkeypatch.setattr(api.ig,"_call",read)
    result=asyncio.run(api.lookup(api.Lookup(placement=placement, facet=facet,query="finance"),object()))
    assert result["options"][0]["value"]==value


@pytest.mark.parametrize("response", [TimeoutError(), DraftError("unavailable"), ValueError(), {}, {"options":[]}])
def test_company_sizes_survive_lookup_failure(response):
    async def read(*args, **kwargs):
        if isinstance(response, Exception):
            raise response
        return response
    req = api.Lookup(placement="linkedin_post", facet="staffCountRanges")
    data = asyncio.run(api.linkedin(req, read, False))
    assert data["fallback"]
    values = [row["value"] for row in data["options"]]
    assert values[3:6] == ["51-200", "201-500", "501-1000"]
    assert li._resolve(None, {"staffCountRanges": values})


def test_company_sizes_prefer_live():
    async def read(*args, **kwargs):
        return {"options":[{"label":"51 to 200", "value":"51-200"}]}
    req = api.Lookup(placement="linkedin_post", facet="staffCountRanges")
    assert asyncio.run(api.linkedin(req,read,True)) == api.options([("51 to 200","51-200")],"LinkedIn")
