"""Fix 1c: numbers no input states are removed before rank (item 5's check as a hard filter)."""
from datetime import date

from flowscout.models import CitedSentence, Signal, Source, Touchpoint
from flowscout.nodes.ground import ground_numbers
from tests.test_render import make_run


def sig(sid, quote):
    return Signal(id=sid, claim=f"claim {sid}", channel="retail", touchpoint="t", controlled_by="brand",
                  confidence="high", source=Source(url=f"https://n.example/{sid}", date=date(2026, 10, 1), quote=quote))


def state():
    run = make_run(2)
    a, b = sorted(run.opportunities, key=lambda o: o.rank)
    a.whats_happening_cited = [CitedSentence(sentence="Home Depot lists the X3 at $1,499.", signal_ids=["s1"]),
                               CitedSentence(sentence="Home Depot lists the X315 at $1,999.", signal_ids=["s1"])]
    a.why_flowcode = (f"A shelf code reaches buyers. It could add {a.est_monthly_flowids.mid:,} FlowIDs a month. "
                      "Lunchables saw 9% re-engagement.")
    b.whats_happening_cited = [CitedSentence(sentence="Navimow sold 900,000 units in Japan.", signal_ids=["s1"])]
    tp = Touchpoint(id="n1", name="Spring card", lifecycle_stage="own", controlled_by="brand", status="new",
                    can_place_code=True, signal_ids=["s1"], rationale="An insert. This adapts Lunchables' 9% model.")
    return {"opportunities": [a, b], "touchpoints": [tp], "signals": [sig("s1", "The X3 is $1,499 at Home Depot.")],
            "errors": []}


def test_unsourced_numbers_are_removed_and_sourced_ones_kept():
    out = ground_numbers(state(), deps=None, catalog_text="Waterpik 76% registration")
    [a] = out["opportunities"]  # the idea whose only sentence had an unsourced number is dropped
    assert [c.sentence for c in a.whats_happening_cited] == ["Home Depot lists the X3 at $1,499."]
    assert a.whats_happening == "Home Depot lists the X3 at $1,499."
    assert "FlowIDs a month" in a.why_flowcode and "9%" not in a.why_flowcode  # estimates stay, Lunchables goes
    assert "9%" not in out["touchpoints"][0].rationale and "An insert." in out["touchpoints"][0].rationale
    assert out["ground_stats"] == {"sentences_removed": 2, "ideas_dropped": 1, "other_sentences_removed": 2}


def test_catalog_benchmarks_count_as_sourced():
    st = state()
    st["opportunities"][0].why_flowcode = "Waterpik saw 76% registration."
    out = ground_numbers(st, deps=None, catalog_text="Waterpik 76% registration")
    assert out["opportunities"][0].why_flowcode == "Waterpik saw 76% registration."
