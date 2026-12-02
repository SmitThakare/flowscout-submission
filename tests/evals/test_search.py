"""Step 2: campaign recall against a golden list, and search efficiency."""
from datetime import date

from flowscout.evals.search import campaign_recall, load_golden, search_efficiency
from flowscout.models import Campaign, Signal, Source
from tests.test_render import make_run


def sig(sid, channel, text, tier="fetched"):
    return Signal(id=sid, claim=text, channel=channel, touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url=f"https://n.example/{sid}", date=date(2026, 10, 1), quote=text, verified_via=tier))


def test_golden_file_has_eight_sourced_campaigns():
    g = load_golden("navimow")
    assert len(g) == 8 and all(x["url"].startswith("https://") for x in g)


def test_recall_counts_campaigns_found_in_evidence_and_in_the_plan():
    run = make_run(1)
    run.signals = [sig("a", "events", "Navimow at CES 2026 with five lineups"),
                   sig("b", "ads_social", "Prime Day deals on the i2")]
    run.campaigns = [Campaign(id="c", name="Black Friday 2026 sale", kind="sale", signal_ids=[])]
    rec = campaign_recall(run, load_golden("navimow"))
    assert rec["in_evidence"] == 2 and rec["in_plan"] == 1 and rec["found"] == 3 and rec["total"] == 8
    assert "UFL \"Owning the Turf\" partnership" in rec["missed"]


def test_search_efficiency_by_channel():
    run = make_run(1)
    run.meta.searches = 10
    run.meta.query_plan = {"events": ["q1", "q2"], "retail": ["q3", "q4", "q5"], "press": ["q6"]}
    run.signals = [sig("a", "events", "x"), sig("b", "events", "y"), sig("c", "retail", "z", tier="search_citation"),
                   sig("d", "press", "w")]
    eff = search_efficiency(run)
    assert eff["searches_per_verified_signal"] == 10 / 3
    assert eff["share_of_queries_with_a_verified_signal"] == 3 / 6  # events (2) and press (1) of 6 planned queries
