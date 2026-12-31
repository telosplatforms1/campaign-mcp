import unittest
from unittest.mock import Mock, patch

from campaign_mcp import linkedin_ads


class LinkedinSponsoredImageTests(unittest.TestCase):
    def test_creative_for_review_has_no_organic_distribution(self):
        campaign = "urn:li:sponsoredCampaign:123"
        owner = "urn:li:organization:456"
        account = "urn:li:sponsoredAccount:789"
        variant = {"description": "Example copy", "headline": "Example headline",
                   "destination_url": "https://example.com/offer"}
        fields = linkedin_ads._creative_fields("Example", campaign, variant, owner, account, "urn:li:image:test")
        creative = fields["creative"]
        post = creative["inlineContent"]["post"]
        self.assertEqual(creative["intendedStatus"], "ACTIVE")
        self.assertEqual(post["distribution"]["feedDistribution"], "NONE")
        self.assertEqual(post["adContext"]["dscAdAccount"], account)
        self.assertEqual(post["author"], owner)
        self.assertEqual(post["contentLandingPage"], variant["destination_url"])

    def test_reuses_the_page_owned_asset_and_ignores_ad_account_owned_assets(self):
        owner = "urn:li:organization:456"
        account = "urn:li:sponsoredAccount:789"
        library = {"associatedAccount": account, "assetName": "Campaign image", "mediaLibraryStatus": "ACTIVE"}
        response = Mock()
        response.json.return_value = {"elements": [
            {"id": "urn:li:image:account", "owner": account, "mediaLibraryMetadata": library},
            {"id": "urn:li:image:page", "owner": owner, "mediaLibraryMetadata": library},
        ]}
        with patch.object(linkedin_ads, "_request", return_value=response):
            self.assertEqual(
                linkedin_ads._library_image(Mock(), "Campaign image", account, owner)["id"], "urn:li:image:page"
            )


def test_approved_linkedin_audience_sections():
    industry = "Transportation, Logistics, Supply Chain and Storage"
    audience = linkedin_ads.filters(
        "Job titles: Founder, Co-Founder, CEO, COO, Managing Director, Owner, Director of Operations. "
        "Company sizes: 11–50 and 51–200 employees. Industries: Staffing and Recruiting, Real Estate, "
        f"Retail, {industry}, Construction. Audience expansion and LinkedIn Audience Network off."
    )
    assert len(audience["titles"]) == 7
    assert audience["staffCountRanges"] == ["11–50", "51–200 employees"]
    assert audience["industries"] == ["Staffing and Recruiting", "Real Estate", "Retail", industry, "Construction"]


def test_linkedin_paid_launch_from_paused_creative():
    launch = {"campaign": "urn:li:sponsoredCampaign:1", "ad": "urn:li:sponsoredCreative:2"}
    variant = {"placement": {}, "destination_url": "https://example.com"}
    creative = {"campaign": launch["campaign"], "id": launch["ad"], "isServing": False,
                "metadata": {"landingPage": variant["destination_url"]}, "intendedStatus": "PAUSED"}
    campaign = {"id": "1", "status": "PAUSED"}
    writes = []

    def request(client, method, path, **kwargs):
        obj = creative if path.startswith("ads/") else campaign
        if method == "POST":
            obj.update(kwargs["json"]["patch"]["$set"])
            writes.append(obj["id"])
        return Mock(**{"json.return_value": obj.copy()})

    with patch.object(linkedin_ads, "_request", request), patch.object(linkedin_ads, "_verify_campaign") as verify:
        result = linkedin_ads._enable(None, "campaigns", "ads", campaign, {"status":"PAUSED"},
                                      launch, variant, lambda: writes.append("claim"))
    assert result["active"]
    assert writes == ["claim", launch["ad"], "1"]
    assert verify.call_args.args[1]["status"] == "ACTIVE"


def test_company_size_urn_and_industry_lookup():
    labels = linkedin_ads.filters("Company sizes: 11–50 and 51–200 employees. Industries: Staffing and Recruiting.")
    with patch.object(linkedin_ads,"_find",return_value=[{"name":"Staffing and Recruiting","urn":"urn:li:industry:104"}]) as lookup:
        clauses = linkedin_ads._resolve(None,labels)
    assert clauses[0]["or"]["urn:li:adTargetingFacet:staffCountRanges"] == [
        "urn:li:staffCountRange:(11,50)", "urn:li:staffCountRange:(51,200)"]
    assert lookup.call_count == 1 and "q=typeahead" in lookup.call_args.args[2]
