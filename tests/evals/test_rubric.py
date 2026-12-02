"""Item 6: binary rubric over the brief (DeepResearch Bench II, arXiv 2601.08536), pass rate per group."""
from flowscout.config import JUDGE_MODEL
from flowscout.evals.rubric import RubricItemResult, RubricResult, load_rubric, rubric_eval
from tests.fakes import FakeLLM
from tests.test_account_page import account_run


def test_rubric_file_has_20_checks_in_three_groups():
    items = load_rubric()
    assert len(items) == 20
    assert {g for g, _, _ in items} == {"recall", "analysis", "presentation"}
    assert items[0][1] == "R1"


def test_pass_rate_per_group_and_missing_answers_count_as_fail():
    items = load_rubric()
    answered = [RubricItemResult(id=i, reasoning="seen in the brief", passed=i.startswith("R"))
                for _, i, _ in items if i != "P5"]  # the judge skipped P5
    llm = FakeLLM(parse_responses={"RubricResult": [RubricResult(items=answered)]})
    rep = rubric_eval(account_run(), llm)
    assert rep["by_group"]["recall"] == {"passed": 8, "total": 8, "rate": 1.0}
    assert rep["by_group"]["analysis"]["passed"] == 0 and rep["by_group"]["presentation"]["total"] == 5
    assert rep["passed"] == 8 and rep["total"] == 20 and rep["rate"] == 0.4
    assert "P5" in [f["id"] for f in rep["failures"]]
    call = llm.calls[0]
    assert call["model"] == JUDGE_MODEL and "Your next three moves" in call["user"] and "R1:" in call["user"]


def test_reasoning_comes_before_the_verdict():
    assert list(RubricItemResult.model_fields) == ["id", "reasoning", "passed"]
