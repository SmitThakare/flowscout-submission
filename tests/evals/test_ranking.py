from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.evals.ranking import RubricScore, judge_eval, ranking_eval
from flowscout.evals.report import render_eval_report
from flowscout.evals.sourcing import CitationReport, SourcingReport
from flowscout.segments import load_active_segment
from flowscout.storage import connect
from tests.fakes import FakeLLM
from tests.test_render import make_run


def rv(opp, verdict, run="navimow-1"):
    return {"run_id": run, "opportunity_id": opp, "verdict": verdict, "reason": "", "reviewer": "u",
            "created_at": "x"}


def test_precision_at_5():
    run = make_run(7)
    reviews = [rv("opp-1", "approve"), rv("opp-2", "approve"), rv("opp-3", "reject"), rv("opp-4", "approve"),
               rv("opp-5", "approve"), rv("opp-7", "reject")]  # opp-6 unlabeled
    r = ranking_eval([run], reviews)
    assert r.labeled == 6 and r.precision_at_5 == 0.8 and r.approve_rate == 4 / 6
    assert r.mean_score_good == (89 + 88 + 86 + 85) / 4 and r.mean_score_bad == (87 + 83) / 2


def test_latest_review_wins_and_unlabeled_is_none():
    run = make_run(3)
    r = ranking_eval([run], [rv("opp-1", "reject"), rv("opp-1", "approve")])
    assert r.labeled == 1 and r.approve_rate == 1.0
    empty = ranking_eval([run], [rv("opp-1", "approve", run="other-run")])
    assert empty.labeled == 0 and empty.precision_at_5 is None and empty.approve_rate is None
    assert empty.mean_score_good is None


def test_judge_clamps_scores():
    run = make_run(1)
    llm = FakeLLM({"RubricScore": [RubricScore(opportunity_id="", specific_to_company=9, sourced=0,
                                               correct_flowcode_product=3, innovative=5)]})
    deps = Deps(llm=llm, conn=connect(":memory:"), cache=PageCache(), catalog=None,
                segment=load_active_segment())
    r = judge_eval(run, deps)
    s = r.per_opportunity[0]
    assert (s.opportunity_id, s.specific_to_company, s.sourced) == ("opp-1", 5, 1)
    assert llm.calls[0]["model"] == "claude-sonnet-5-5"  # the judge is not a generator model (item 7)


def test_report_contains_thousand_company_extrapolation():
    run = make_run(3)
    run.meta.duration_s = 100.0
    s = SourcingReport(total=3, verified=3, verified_pct=100.0, by_tier={"fetched": 3}, undated=0, stale=0,
                       verified_on_page=3, verified_on_page_pct=100.0)
    md = render_eval_report(s, None, ranking_eval([run], []), None, run.meta)
    for h in ("## Sourcing", "## Citations", "## Ranking (user labels)", "## Judge rubric", "## Cost & speed"):
        assert h in md
    assert "$1,500.00" in md and "10 companies in parallel" in md and "10,000 s" in md
    assert "n/a" in md
    c = CitationReport(recall=0.5, precision=0.25, per_opportunity=[], failed=0)
    assert "50.0%" in render_eval_report(s, c, ranking_eval([run], []), None, run.meta)


def _report(run, reviews, judge=None):
    s = SourcingReport(total=0, verified=0, verified_pct=None, by_tier={}, undated=0, stale=0,
                       verified_on_page=0, verified_on_page_pct=None)
    return render_eval_report(s, None, ranking_eval([run], reviews), judge, run.meta)


def test_report_shows_denominators_and_too_few_note():
    run = make_run(7)
    md = _report(run, [rv("opp-1", "approve")])
    assert "Precision@5: 1/1 (100.0%)" in md and "top-5 by rank among 1 labeled" in md
    assert "n=1, too few to read" in md and "unlabeled opportunities are excluded" in md
    full = _report(run, [rv(f"opp-{i}", "approve") for i in range(1, 6)] + [rv("opp-6", "reject")])
    assert "Precision@5: 5/5 (100.0%) (top-5 by rank among 6 labeled)" in full
    assert "too few" not in full.split("Precision@5")[1].split("\n")[0]


def test_report_zero_denominators_render_na():
    md = _report(make_run(2), [])
    assert "(n/a)" in md and "0.0%" not in md
    assert "Approve rate: n/a" in md and "Precision@5: n/a" in md


def test_judge_section_min_and_low_counts():
    from flowscout.evals.ranking import JudgeReport
    j = JudgeReport(per_opportunity=[
        RubricScore(opportunity_id="a", specific_to_company=5, sourced=2, correct_flowcode_product=3, innovative=1),
        RubricScore(opportunity_id="b", specific_to_company=4, sourced=1, correct_flowcode_product=3, innovative=2)])
    md = _report(make_run(2), [], j)
    assert "Sourced: mean 1.50 / 5, min 1, scores <= 2: 2" in md
    assert "Specific to company: mean 4.50 / 5, min 4, scores <= 2: 0" in md


def test_report_extrapolation_labelled():
    md = _report(make_run(1), [])
    assert md.count("extrapolated from this one run") == 2
