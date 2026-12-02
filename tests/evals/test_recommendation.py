"""Item 7: the recommendation rubric of arXiv 2601.12338 added to the existing judge; ranking now weighs feasibility
and actionability (realism over novelty: Si, Hashimoto, Yang, ICLR 2026, arXiv 2506.20803)."""
from datetime import date
from types import SimpleNamespace

from flowscout.config import JUDGE_MODEL
from flowscout.evals.ranking import (DIMENSIONS, GENERIC_IDEA, RubricScore, generic_canary, judge_eval,
                                     recommendation_means)
from flowscout.models import ScoreBreakdown
from flowscout.scoring import score
from tests.fakes import FakeLLM
from tests.test_render import make_run

TODAY = date(2026, 11, 26)


def rs(oid, **kw):
    base = {d: 3 for d in DIMENSIONS}
    base.update(kw)
    return RubricScore(opportunity_id=oid, reasoning="r", specific_to_company=4, sourced=4,
                       correct_flowcode_product=4, innovative=3, **base)


def test_the_judge_scores_the_eight_dimensions_with_reasoning_first_on_sonnet():
    assert list(RubricScore.model_fields)[:2] == ["opportunity_id", "reasoning"]
    assert DIMENSIONS == ["actionability", "specificity", "feasibility", "expected_impact", "novelty",
                          "non_redundancy", "bias", "clarity"]
    run = make_run(2)
    llm = FakeLLM(parse_responses={"RubricScore": [rs("opp-1", feasibility=5), rs("opp-2", feasibility=1)]})
    rep = judge_eval(run, SimpleNamespace(llm=llm))
    assert {c["model"] for c in llm.calls} == {JUDGE_MODEL}
    assert "Other ideas in this plan" in llm.calls[0]["user"]  # non-redundancy needs the others
    assert recommendation_means(rep)["feasibility"] == 3.0


def test_generic_canary_must_score_low_on_specificity():
    llm = FakeLLM(parse_responses={"RubricScore": [rs("generic", specificity=1)]})
    out = generic_canary(SimpleNamespace(llm=llm), company="Navimow")
    assert out == {"specificity": 1, "passes": True} and GENERIC_IDEA["title"] in llm.calls[0]["user"]
    llm = FakeLLM(parse_responses={"RubricScore": [rs("generic", specificity=4)]})
    assert generic_canary(SimpleNamespace(llm=llm), company="Navimow")["passes"] is False


def test_rank_weighs_feasibility_and_actionability_but_old_ideas_keep_their_score():
    run = make_run(1)
    o = run.opportunities[0]
    o.fit_score = 30
    old = score(o, TODAY, o.sources)
    assert old.fit == 30 and old.realism == 0  # a saved idea without the new fields scores as before
    realistic = o.model_copy(update={"feasibility": 5, "actionability": 5})
    vague = o.model_copy(update={"feasibility": 1, "actionability": 1})
    r, v = score(realistic, TODAY, o.sources), score(vague, TODAY, o.sources)
    assert r.fit == 20 and r.realism == 10 and v.realism == 0
    assert r.total - v.total == 10 and r.total == old.total
    assert ScoreBreakdown(recency=0, fit=0, evidence=0, deal_size=0).realism == 0
