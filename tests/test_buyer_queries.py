from unittest.mock import patch
import pytest
from campaign_mcp import buyer_queries as bq, distribution, visibility, search_console
from campaign_mcp.storage import use_campaign_file
from df_query_fixtures import panel

SITE = "acorn.example"
PROFILE = dict(brand="Acorn", topics=["invoicing", "hosting"], competitors=["Birch"])


def test_no_templates_and_search_console_only_by_request(tmp_path):
    def row(term):
        return {"query": term, "current": {"impressions": 10}}
    terms = ["small team invoices", "Acorn deals", "Birch pricing", "mail@example.org"]
    with use_campaign_file(tmp_path / "local.db"), patch.object(
        search_console, "search_console_keywords",
        return_value={"status": "ok", "queries": list(map(row, terms))}
    ) as fetch:
        pending = distribution.distribution_setup(SITE, **PROFILE)
        assert pending["answer_questions"] == []
        with pytest.raises(ValueError):
            distribution.distribution_setup(SITE, search_console_property="sc-domain:another.example")
        fetch.assert_not_called()
        context = distribution.distribution_setup(SITE, search_console_property="sc-domain:" + SITE)
        fetch.assert_called_once_with("sc-domain:" + SITE, "https://" + SITE + "/", limit=25)
        assert terms[0] in context["query_generation"]
        assert not any(t in context["query_generation"] for t in terms[1:])
        plan = panel(*PROFILE["topics"], count=4)
        saved = distribution.distribution_setup(SITE, buyer_plan=plan)
        assert saved["answer_questions"][0]["buyer_intent"]["score"] == 62
        assert "query_generation" not in distribution.distribution_setup(SITE)
        assert terms[0] not in str(visibility.answer_visibility_report(SITE))
        assert distribution.distribution_setup(SITE, buyer_plan=plan)["answer_questions"] == saved["answer_questions"]
        plan["candidates"][0]["question"] = "Which service offers the best data retention?"
        with pytest.raises(ValueError):
            distribution.distribution_setup(SITE, buyer_plan=plan)


def test_question_quality_and_diverse_selection():
    plan = bq.Plan.model_validate(panel(*PROFILE["topics"], count=6))
    ranked = bq.ranked(plan, SITE, PROFILE)
    assert bq.shortlist(ranked) == [ranked[0], ranked[3], ranked[1]]
    for i, text in enumerate(["Which Acorn integrations work?", "Who is 92% cheaper?",
                              "Which vendor offers $2 hosting?", ranked[4].question]):
        plan.candidates[i].question = text
    with pytest.raises(ValueError):
        bq.ranked(plan, SITE, PROFILE)
