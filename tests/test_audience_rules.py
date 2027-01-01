import pytest
from campaign_mcp import audience_rules, boards, drafts


@pytest.mark.parametrize("placement, filters, expected", [
    ("linkedin_post", {"age_min":18}, "18+"),
    ("linkedin_post", {"countries":["DE"]}, "US and Canada"),
    ("linkedin_post", {"language":"French"}, "English"),
    ("linkedin_post", {"terms":"Job titles: CEO\nSeniority: VP"}, "either"),
    ("linkedin_post", {"terms":"Company sizes: 1-500"}, "range"),
    ("x_post", {"age_min":22}, "minimum age"),
    ("x_post", {"language":"en,fr"}, "one language"),
    ("google_display", {"terms":"cloud"}, "keywords"),
    ("chatgpt_card", {"language":"en"}, "language"),
    ("instagram_post", {"language":"English"}, "locale"),
    ("facebook_post", {"terms":"software"}, "interest"),
    ("instagram_carousel", {"terms":"12"}, "countries"),
])
def test_invalid_targeting(placement, filters, expected):
    assert expected in audience_rules.issue(dict(placement=placement, targeting=filters))


@pytest.mark.parametrize("placement, filters", [
    ("linkedin_post", {"terms":"Job titles: Chief Financial Officer, CEO\nCompany sizes: 51-200, 201-500"}),
    ("chatgpt_card", {"terms":"software"}),
    ("x_post", {"age_min":18, "language":"English"}),
    ("google_display", {"countries":["US"]}),
    ("instagram_post", {"language":"6","terms":"32, 23"}),
    ("facebook_post", {"age_min":18}),
    ("instagram_carousel", {"age_min":18}),
    ("reddit_post", {"terms":"software"}),
])
def test_valid_or_manual(placement, filters):
    assert not audience_rules.issue(dict(placement=placement, targeting=filters))


def test_approval_atomic(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    data = boards.save_creative_board(boards.Board(brand="Example", name="Trial", items=[
        dict(placement="x_post", hook="discount"),
        dict(placement="linkedin_post", hook="discount", targeting={"countries":["CA"],"age_min":18}),
    ]))
    ident,rev = data["board_id"],data["revision"]
    a,b = [row["id"] for row in data["board"]["items"]]
    assert list(data["targeting_issues"]) == [b]
    for selection in ([b],[a,b]):
        with pytest.raises(drafts.DraftError, match="18"):
            boards.decide(ident, rev, selection, "approved")
        current = boards.get_creative_board(ident)
        assert current["revision"] == rev
        assert all(item["status"]=="proposed" for item in current["board"]["items"])
    saved = boards.edit_item(ident,b,rev,targeting=boards.AudiencePlan(countries=["CA"]))
    assert not saved.get("targeting_issues")
    result = boards.decide(ident,saved["revision"],[a,b],"approved")
    assert all(item["status"]=="approved" for item in result["board"]["items"])
