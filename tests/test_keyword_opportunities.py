from copy import deepcopy

import pytest

from campaign_mcp import keyword_opportunities as scoring, market_research as market
from test_market_research import ASSESSMENT, BRAND, HOST, QUESTIONS, RIVAL


def sample(**fields):
    row = dict(relevance="direct", keyword="invoice software", monthly_searches=500, intent="commercial",
               difficulty=30, indexed={"other.example": 3})
    return {**row, **fields}


def score(**fields):
    return scoring.score_all([sample(**fields)])[0]["score"]


def test_every_signal_affects_score_and_unknown_difficulty_is_neutral():
    baseline = score()
    assert score(monthly_searches=5000) > baseline
    assert score(difficulty=0) > baseline > score(difficulty=None) == score(difficulty=50)
    assert score(intent="transactional") > baseline > score(intent="navigational")
    assert score(indexed={"a.test": 1}) > baseline > score(indexed={"a.test": 90})
    assert score(indexed={"a.test": 3, "b.test": 3}) > baseline
    assert baseline > score(own_indexed_position=2)
    assert baseline > score(relevance="related")
    assert baseline == score(keyword="accounts receivable platform")


def test_all_rows_scored_before_grouping_and_stable_ties():
    terms = [f"invoice {i}" for i in range(90)] + ["compare invoice tools",
             "invoice tools comparison", "compare invoice tools side-by-side"]
    rows = [sample(keyword=k) for k in terms]
    ranked = scoring.score_all(rows)
    assert len(ranked) == 93
    assert all(0 <= r["score"] <= 100 and r["score"] == round(sum(r["components"].values()), 2)
               and "indexed" not in r for r in ranked)
    assert ranked == scoring.score_all(reversed(rows))
    chosen = scoring.shortlist(ranked)
    assert len(chosen) == 10
    assert len([r for r in chosen if "tools" in r["keyword"]]) == 1
    assert scoring.shortlist([]) == []


def test_campaign_can_use_tenth_keyword_independently_of_buyer_questions():
    terms = [dict(keyword=f"invoice {i}", status="outside_top_10", score=90-i) for i in range(10)]
    pages, rivals = [BRAND.model_dump()], [RIVAL.model_dump()]
    prompt = market.assessment_prompt(HOST, pages, rivals, QUESTIONS,
                                      include_edits=True, opportunities=terms)
    assert '"invoice 9"' in prompt and "keyword_id" in prompt
    advice = deepcopy(ASSESSMENT)
    del advice["campaign"]["question_id"]
    advice["campaign"]["keyword_id"] = 10
    result = market.evaluate(HOST, pages, rivals, QUESTIONS, advice, opportunities=terms)
    assert result["google"] == terms[9] and "question" not in result
    for bad in [0, 11, True, None]:
        advice["campaign"]["keyword_id"] = bad
        with pytest.raises(ValueError):
            market.evaluate(HOST, pages, rivals, QUESTIONS, advice, opportunities=terms)
    with pytest.raises(ValueError):
        market.evaluate(HOST, pages, rivals, QUESTIONS, ASSESSMENT, opportunities=terms)


def test_distinct_versions_symbols_and_intents_do_not_merge():
    terms = ["c", "c++", "c#", "gpt 5", "gpt 5.5", "ai gateway", "best ai gateway",
             "what is ai gateway", "top ai gateway", "how to use ai gateway"]
    assert len(scoring.shortlist([sample(keyword=k) for k in terms])) == len(terms)
