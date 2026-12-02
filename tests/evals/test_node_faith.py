"""Item 5: each LLM node's output checked against its own inputs (Hirsch et al., arXiv 2608.24306), so an error is
attributed to the node that introduced it."""
from datetime import date

from flowscout.evals.node_faith import node_faithfulness
from flowscout.models import CitedSentence, Signal, Source, Touchpoint
from tests.test_account_page import account_run


def sig(sid, quote):
    return Signal(id=sid, claim=f"claim {sid}", channel="press", touchpoint="t", controlled_by="brand",
                  confidence="high", source=Source(url=f"https://x.example/{sid}", date=date(2026, 10, 1),
                                                   quote=quote, verified_via="fetched"))


def base_run():
    run = account_run()
    run.signals = [sig("s1", "Navimow sold 400,000 mowers in 2025."), sig("s2", "The X3 costs $1,499 at Home Depot.")]
    o = run.opportunities[0]
    o.whats_happening_cited = [CitedSentence(sentence="Navimow sold 400,000 mowers in 2025.", signal_ids=["s1"])]
    run.opportunities = [o]  # one idea, citing only the two signals above
    run.touchpoints = [Touchpoint(id="t1", name="Shelf", lifecycle_stage="consider", controlled_by="retailer",
                                  status="existing", can_place_code=True, signal_ids=["s2"], rationale="X3 on shelf")]
    run.campaigns, run.contacts, run.rep_kits = [], [], []
    return run


def test_a_clean_run_has_no_errors():
    rows = {r["node"]: r for r in node_faithfulness(base_run())}
    assert rows["journeys_and_match"]["errors"] == 0 and rows["touchpoints"]["errors"] == 0


def test_planted_hallucination_is_caught_and_blamed_on_journeys():
    run = base_run()
    run.opportunities[0].whats_happening_cited.append(
        CitedSentence(sentence="Navimow shipped 900,000 units to Japan.", signal_ids=["s1"]))
    rows = {r["node"]: r for r in node_faithfulness(run)}
    j = rows["journeys_and_match"]
    assert j["by_type"]["hallucination"] == 1 and rows["touchpoints"]["errors"] == 0
    assert "900,000" in j["examples"][0]["detail"]


def test_planted_missing_citation_is_caught_and_blamed_on_touchpoints():
    run = base_run()
    run.touchpoints[0].signal_ids = []
    rows = {r["node"]: r for r in node_faithfulness(run)}
    assert rows["touchpoints"]["by_type"]["uncited_output"] == 1
    assert rows["journeys_and_match"]["errors"] == 0


def test_uncited_input_reliance_and_dangling_citations():
    run = base_run()
    o = run.opportunities[0]
    # uses s2's price but cites only s1; and cites an id that is not in the run
    o.whats_happening_cited.append(CitedSentence(sentence="The X3 costs $1,499.", signal_ids=["s1"]))
    o.whats_happening_cited.append(CitedSentence(sentence="Dealers stock it.", signal_ids=["ghost"]))
    j = {r["node"]: r for r in node_faithfulness(run)}["journeys_and_match"]
    assert j["by_type"]["uncited_input_reliance"] == 1 and j["by_type"]["insufficient_citations"] == 1
    assert j["items"] == 3 and abs(j["rate"] - 2 / 3) < 1e-9
