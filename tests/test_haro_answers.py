"""No real clients, credentials or publisher calls."""
import json
from unittest.mock import Mock, patch

import pytest
from mcp.types import CallToolResult, TextContent
from campaign_mcp import haro, subscription

provider = pytest.importorskip("distribution_connectively")
ROW = dict(featuredQuestionId=9, isHaroQuery=True, source="Journal", rejectsAi=False,
           question="How do you test a gateway?", closeDate="2099-01-01T12:00:00Z",
           publicLink="https://www.connectively.us/questions/test")
ANSWER = "I compare the same request on each route and record latency. I repeat the test at peak traffic to check for timeouts."


def result(value):
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(value))])


def setup_inbox(**changes):
    feed = Mock(status="connected", name="Connectively")
    feed.fetch.side_effect = lambda: provider.normalize(result([dict(ROW, **changes)]))
    feed.profiles.return_value = [{"id": 2, "name": "Writer"}]
    feed.submit.return_value = "sent"
    inbox = haro.Inbox({}, feed=feed)
    def post(path, **data):
        return inbox.post("/" + path, json.dumps(data).encode(), "")
    item = post("feed/refresh")[1]["items"][0]
    post("answers/profiles")
    return feed, post, dict(id=item["id"], revision=item["revision"])


def test_reviewed_answer():
    feed, post, item = setup_inbox()
    with patch.object(subscription, "structured", return_value={"answer": ANSWER, "missing": ""}) as client:
        assert post("answers/draft", **item, client="codex")[0] == 400
        client.assert_not_called()
        assert post("answers/draft", **item, client="codex", share=True, notes="peak traffic") == (200, {"answer": ANSWER})
        prompt = client.call_args.args[1]
        assert ROW["question"] in prompt and "peak traffic" in prompt and "# Humanizer" in prompt
    edited = ANSWER.replace("peak traffic", "noon")
    args = dict(**item, profile=2, answer=edited)
    assert post("answers/submit", **args)[0] == 409
    assert post("answers/submit", **dict(args, profile=3), approved=True)[0] == 409
    assert post("answers/submit", **dict(args, answer="short"), approved=True)[0] == 400
    feed.submit.assert_not_called()
    assert post("answers/submit", **args, approved=True) == (200, {"delivery": "sent"})
    assert post("answers/submit", **args, approved=True)[0] == 409
    feed.submit.assert_called_once_with(9, 2, edited)


@pytest.mark.parametrize("changes", [dict(rejectsAi=True), dict(rejectsAi=None), dict(question="No AI answers"),
                                     dict(closeDate="2001-01-01T00:00:00Z"), dict(closeDate=None)])
def test_restrictions(changes):
    feed, post, item = setup_inbox(**changes)
    with patch.object(subscription, "structured") as client:
        assert post("answers/draft", **item, client="codex", share=True)[0] == 409
        client.assert_not_called()
    assert post("answers/submit", **item, profile=2, answer=ANSWER, approved=True)[0] == 409
    feed.submit.assert_not_called()


def test_recheck_and_uncertain_delivery():
    feed, post, item = setup_inbox()
    args = dict(**item, approved=True, answer=ANSWER, profile=2)
    feed.fetch.side_effect = lambda: provider.normalize(result([dict(ROW, question="New request")]))
    assert post("answers/submit", **args)[0] == 409
    feed.submit.assert_not_called()
    feed, post, item = setup_inbox()
    feed.submit.side_effect = TimeoutError
    assert post("answers/submit", **args)[1]["delivery"] == "unknown"
    assert post("answers/submit", **args)[0] == 409
    feed.submit.assert_called_once()


def test_provider_protocol():
    feed = provider.Feed()
    feed.access, feed.expires = "test", float("inf")
    with patch.object(provider, "_call", side_effect=[
        result({"profileList": [{"profileId": 2, "firstName": "Alex"}, {"profileId": 3, "isFlagged": True}]}),
        result("Success"), result("unclear"), CallToolResult(content=[], isError=True)
    ]) as call:
        assert feed.profiles() == [{"id": 2, "name": "Alex (#2)"}]
        assert feed.submit(9, 2, ANSWER) == "sent"
        call.assert_called_with("test", "questions_submitAnswer", {"featuredQuestionId": 9, "profileId": 2, "answer": ANSWER})
        assert feed.submit(9, 2, ANSWER) == "unknown"
        assert feed.submit(9, 2, ANSWER) == "declined"
