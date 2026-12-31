import pytest
from campaign_mcp import boards, manual_launch, conversion_tracking

URL = "https://example.org/calculator?utm_source=x&utm_medium=paid&utm_campaign=savings&utm_content=discount-1234"


@pytest.fixture
def placement(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    monkeypatch.delenv("CAMPAIGN_MCP_TRACKING_PROBE", raising=False)
    monkeypatch.setattr(conversion_tracking, "check_landing_page", lambda url: [])
    record = boards.save_creative_board(boards.Board(
        brand="example.org", name="Savings", destination_url=URL, landing_page=dict(site="example.org"),
        text={"primary_text":"Original"}, items=[dict(placement="x_post", hook="discount",
        text={"primary_text":"Edited"})]))
    return record["board_id"], record["revision"], record["board"]["items"][0]["id"]


def test_one_time_review_without_scheduling(placement):
    board, rev, item = placement
    command = manual_launch.Review(item_id=item, expected_revision=rev)
    with pytest.raises(boards.DraftError, match="Approve"):
        manual_launch.review(board, command)
    updated = boards.decide(board, rev, [item], "approved")
    with pytest.raises(boards.BoardChanged):
        manual_launch.review(board, command)
    command.expected_revision = updated["revision"]
    result = manual_launch.review(board, command)
    assert result["copy"] == {"Post":"Edited"}
    assert result["manager_url"] == "https://ads.x.com/"
    assert result["destination"] == URL
    assert result["delivery_authorized"] is False
    assert boards.get_creative_board(board)["board"]["items"][0]["status"] == "approved"


@pytest.mark.parametrize("url", [
    URL + "&utm_source=x", URL + "&twclid=fake", URL + "#bad", URL.replace("source=x", "source=meta"),
    URL.replace("example.org","wrong.org"), URL.replace("https:", "http:")])
def test_reject_unreviewable_destinations(placement, url):
    board, rev, item = placement
    data = boards.get_creative_board(board)["board"]
    data["destination_url"] = url
    assert manual_launch.campaign_pages.describe(board, data)["mode"] == "build"


def test_read_only(placement, monkeypatch):
    board, rev, item = placement
    monkeypatch.setenv("CAMPAIGN_MCP_REPORTING_ONLY", "1")
    with pytest.raises(boards.DraftError, match="reporting-only"):
        manual_launch.review(board, manual_launch.Review(item_id=item, expected_revision=rev))
