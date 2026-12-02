"""Item 2: claim verification with the three checks of "Cited but Not Verified" (arXiv 2605.06635) — link works,
relevant content, fact check — plus our own date-in-window check; and the 23-search cap covers retries."""
from datetime import date, datetime, timezone

from flowscout.budget import BudgetTracker
from flowscout.cache import PageCache
from flowscout.config import JUDGE_MODEL
from flowscout.evals.verify import ClaimVerdict, verify_claims
from tests.evals.test_claims import TODAY, cited_run
from tests.fakes import FakeLLM

NOW = datetime(2026, 11, 25, tzinfo=timezone.utc)
BODY = " Navigation, cookie notice and other page text." * 12


def verdict(relevant=True, supported=True, overstated=False):
    return ClaimVerdict(reasoning="checked against the page", relevant=relevant, supported=supported,
                        overstated=overstated)


def cache(tmp_path):
    c = PageCache(tmp_path / "c")
    c.put("https://p.example/a", 200, "Today the X3 launches at Home Depot nationwide." + BODY, NOW)
    c.put("https://p.example/b", 200, "A page about something else entirely." + BODY, NOW)
    return c


def test_each_check_is_reported_and_the_judge_is_not_a_generator_model(tmp_path):
    # claims: 1 page loads + dated; 2 page loads (b) + one stale source; 3 page not cached + undated; 4 no citation
    llm = FakeLLM(parse_responses={"ClaimVerdict": [verdict(), verdict(supported=False), verdict()]})
    rep = verify_claims(cited_run(), cache(tmp_path), llm, today=TODAY)
    assert rep.claims == 4 and rep.judged == 2  # the judge only sees claims whose page loaded
    assert rep.link_works == 2 and rep.date_in_window == 2 and rep.relevant == 2 and rep.fact_check == 1
    assert rep.all_checks == 1  # only the first claim passes link, relevance, fact check and date
    assert {c["model"] for c in llm.calls} == {JUDGE_MODEL} and JUDGE_MODEL == "claude-sonnet-5-5"
    fails = {f.check for f in rep.failures}
    assert {"link_works", "fact_check", "date_in_window"} <= fails
    assert "Today the X3 launches" in llm.calls[0]["user"]  # the judge reads the page, not only the quote


def test_without_a_judge_only_the_code_checks_run(tmp_path):
    rep = verify_claims(cited_run(), cache(tmp_path), llm=None, today=TODAY)
    assert rep.judged == 0 and rep.relevant is None and rep.fact_check is None and rep.link_works == 2


def test_overstated_verdicts_are_counted_for_item_4(tmp_path):
    llm = FakeLLM(parse_responses={"ClaimVerdict": [verdict(overstated=True), verdict()]})
    assert verify_claims(cited_run(), cache(tmp_path), llm, today=TODAY).overstated == 1


def test_retry_searches_draw_from_the_same_23_search_budget():
    b = BudgetTracker()
    assert b.reserve_searches(20) == 20  # first research pass
    assert b.reserve_searches(10) == 3  # a source_check retry only gets what is left
    assert b.reserve_searches(1) == 0 and b.searches_left() == 0  # nothing beyond 23, ever
