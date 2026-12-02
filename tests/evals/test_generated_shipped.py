"""Generated vs shipped: faithfulness of the ideas as journeys_and_match wrote them vs after the skeptic and the
ground filter; share of ideas and sentences dropped; share of signals whose quote is unverified."""
from flowscout.evals.full import full_eval, render_report
from flowscout.evals.verify import ClaimVerdict
from flowscout.models import CitedSentence
from tests.evals.test_claims import TODAY, cache_with_pages, cited_run
from tests.fakes import FakeLLM


class ByText:
    name = "fixed"

    def score(self, doc, claim):
        return 0.9 if "X3 launches" in claim else 0.1


def shipped_and_generated():
    run = cited_run()
    generated = run.opportunities[0].model_copy(deep=True)
    extra = generated.model_copy(update={"id": "dropped-idea"})
    shipped = run.opportunities[0]
    # the filters removed the sentence whose page doesn't support it ("The X3 costs $499.") and one whole idea
    shipped.whats_happening_cited = [c for c in shipped.whats_happening_cited if "$499" not in c.sentence]
    run.generated_opportunities = [generated, extra]
    run.signals[2].source.unverified = True
    return run


def test_dropped_and_unverified_shares(tmp_path):
    run = shipped_and_generated()
    m = full_eval({"after": [run]}, cache_with_pages(tmp_path), llm=None, verifier=None, conn=None,
                  today=TODAY)["groups"]["after"]["metrics"]
    assert m["ideas_dropped_share"]["mean"] == 0.5  # 2 generated, 1 shipped
    assert m["sentences_dropped_share"]["mean"] == 5 / 8  # 8 generated sentences, 3 shipped unchanged
    assert m["unverified_share"]["mean"] == 0.25  # 1 of 4 signals


def test_minicheck_scores_generated_and_shipped(tmp_path):
    run = shipped_and_generated()
    m = full_eval({"after": [run]}, cache_with_pages(tmp_path), llm=None, verifier=ByText(), conn=None,
                  today=TODAY)["groups"]["after"]["metrics"]
    assert m["minicheck_support_rate"]["mean"] == 1.0  # shipped: only the X3 sentence has a loaded page
    assert m["generated_minicheck_support_rate"]["mean"] == 0.5  # generated: X3 (yes) and $499 (no), twice


def test_judge_scores_generated_and_shipped(tmp_path):
    run = shipped_and_generated()
    yes = ClaimVerdict(reasoning="r", relevant=True, supported=True, overstated=False)
    no = ClaimVerdict(reasoning="r", relevant=True, supported=False, overstated=True)
    # shipped: 1 judged claim; generated: 2 ideas x 2 judged claims (X3 yes, $499 no)
    llm = FakeLLM(parse_responses={"ClaimVerdict": [yes, yes, no, yes, no]})
    res = full_eval({"after": [run]}, cache_with_pages(tmp_path), llm=llm, verifier=None, conn=None, today=TODAY,
                    parts={"verify"})
    m = res["groups"]["after"]["metrics"]
    assert m["fact_check_rate"]["mean"] == 1.0
    assert m["generated_fact_check_rate"]["mean"] == 0.5
    assert "## Generated vs shipped" in render_report(res)


def test_runs_without_generated_ideas_report_not_measured(tmp_path):
    run = cited_run()
    m = full_eval({"before": [run]}, cache_with_pages(tmp_path), llm=None, verifier=None, conn=None,
                  today=TODAY)["groups"]["before"]["metrics"]
    assert m["ideas_dropped_share"]["n"] == 0 and m["generated_fact_check_rate"]["n"] == 0
    assert CitedSentence  # imported for fixtures' types


def test_every_run_group_in_runs_json_is_evaluated():
    from flowscout.cli import _eval_groups

    spec = {"before": ["a"], "after": ["b"], "cheap": ["c"], "husqvarna": ["d"],
            "excluded": {"x": "why"}, "clarify": [{"query": "Apollo", "ambiguous": True}]}
    assert _eval_groups(spec) == {"before": ["a"], "after": ["b"], "cheap": ["c"], "husqvarna": ["d"]}
