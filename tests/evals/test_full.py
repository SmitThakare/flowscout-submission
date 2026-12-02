"""`make eval`: every metric per run, aggregated over the before and after runs (N, mean, range), with failure
examples, cost p50/p95 and a per-1,000-company extrapolation."""
from flowscout import storage
from flowscout.evals import labels as lb
from flowscout.evals.full import aggregate, full_eval, render_report
from flowscout.evals.verify import ClaimVerdict
from tests.evals.test_claims import TODAY, cache_with_pages, cited_run


def test_aggregate_gives_n_mean_and_range_and_skips_missing():
    assert aggregate([0.5, 0.7, None, 0.6]) == {"n": 3, "mean": 0.6, "min": 0.5, "max": 0.7}
    assert aggregate([None]) == {"n": 0, "mean": None, "min": None, "max": None}


def _runs():
    a, b = cited_run(), cited_run()
    b.meta = b.meta.model_copy(update={"run_id": "navimow-2", "cost_usd": 3.0, "duration_s": 600})
    return a, b


def test_free_mode_runs_every_code_metric_and_names_what_needs_the_judge(tmp_path):
    a, b = _runs()
    res = full_eval({"before": [a], "after": [b]}, cache_with_pages(tmp_path), llm=None, verifier=None,
                    conn=None, today=TODAY)
    before = res["groups"]["before"]["metrics"]
    assert before["claims_supported_on_page"]["n"] == 1 and before["leaks"]["mean"] == 0
    assert before["fact_check_rate"]["n"] == 0  # judge-only metric: not measured in free mode
    md = render_report(res)
    for heading in ("## Summary", "## 1. Page excerpts", "## 2. Claim verification", "## 3. MiniCheck",
                    "## 4. Skeptic", "## 5. Per-node faithfulness", "## 6. Binary rubric",
                    "## 7. Recommendation rubric", "## 8. Products, clarify, leaks", "## 9. Buying committee",
                    "## Judge calibration", "## Cost and latency"):
        assert heading in md
    assert "per 1,000 companies" in md.lower() and "N=1" in md


def test_minicheck_alone_gives_a_free_support_rate(tmp_path):
    class Half:
        name = "fixed"

        def score(self, doc, claim):
            return 0.9 if "X3 launches" in claim else 0.1

    a, _ = _runs()
    conn = storage.connect(tmp_path / "t.db")
    res = full_eval({"before": [a]}, cache_with_pages(tmp_path), llm=None, verifier=Half(), conn=conn, today=TODAY)
    m = res["groups"]["before"]["metrics"]
    assert m["minicheck_support_rate"]["mean"] == 0.5  # 2 claims have a loaded page; MiniCheck supports 1
    assert len(lb.verdicts(conn, "minicheck")) == 2  # saved for calibration against your labels later
    conn.close()


def test_with_a_judge_verdicts_are_saved_for_calibration(tmp_path):
    from tests.fakes import FakeLLM

    a, _ = _runs()
    conn = storage.connect(tmp_path / "t.db")
    llm = FakeLLM(parse_responses={"ClaimVerdict": [ClaimVerdict(reasoning="r", relevant=True, supported=True,
                                                                 overstated=False)] * 2})
    res = full_eval({"after": [a]}, cache_with_pages(tmp_path), llm=llm, verifier=None, conn=conn, today=TODAY,
                    parts={"verify"})
    assert res["groups"]["after"]["metrics"]["fact_check_rate"]["mean"] == 1.0
    assert len(lb.verdicts(conn, "sonnet-support")) == 2
    # overstated and relevant are kept too, so a later rescore or gate never needs to call the judge again
    assert len(lb.verdicts(conn, "sonnet-overstated")) == 2 and len(lb.verdicts(conn, "sonnet-relevant")) == 2
    conn.close()
