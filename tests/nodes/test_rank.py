from datetime import date, timedelta

from flowscout.models import FlowIDEstimate, Opportunity, Signal, Source
from flowscout.nodes.rank import rank

TODAY = date(2026, 11, 22)


def opp(i, mid, fit=20, days=10, via="fetched", url=None):
    s = Source(url=url or f"https://a.com/{i}", date=TODAY - timedelta(days=days), quote="q", verified_via=via)
    return Opportunity(
        id=i, title=i, touchpoint="t", controlled_by="brand", lifecycle_stage="consider",
        whats_happening="w", why_flowcode="y", flowcode_products=["FlowHub"], play_type="new", precedent=None,
        signal_ids=["s"], sources=[s], fit_rationale="r", fit_score=fit,
        est_monthly_flowids=FlowIDEstimate(low=0, mid=mid, high=0, assumptions=[]),
        buyer_role="b", next_step="n", confidence="high")


def run(opps, signals=None):
    return rank({"opportunities": opps, "signals": signals or []}, None, today=TODAY)["opportunities"]


def test_rank_orders_and_breaks_ties_by_flowids():
    # account value is the tier an idea could lead to, not its own FlowIDs (owner review Nov 29): a and c tie on
    # score (same fit, timing, evidence and tier) and the higher mid wins the tie; "low" has the better fit
    out = run([opp("a", 20000), opp("low", 100, fit=30), opp("c", 30000)])
    assert [o.rank for o in out] == [1, 2, 3]
    assert out[1].score == out[2].score
    assert [o.id for o in out] == ["low", "c", "a"]
    assert all(o.score == o.score_breakdown.total for o in out)


def test_higher_score_beats_bigger_deal():
    out = run([opp("big", 30000, fit=0, days=400), opp("fit", 10, fit=30)])
    assert [o.id for o in out] == ["fit", "big"]


def test_suggested_package_two_units():
    out = run([opp("a", 30000), opp("b", 20000), opp("c", 100)])
    pk = {o.id: o.suggested_package for o in out}
    assert pk["a"] == "2 Enterprise units"
    assert pk["b"] == pk["c"] == "1 Enterprise unit (20 workspaces + 20K FlowIDs/mo)"


def sig(id, days, url, **kw):
    s = Source(url=url, date=TODAY - timedelta(days=days), quote="q", verified_via="fetched")
    return Signal(id=id, claim="c", channel="x", touchpoint="t", controlled_by="brand", source=s,
                  confidence="high", **kw)


def opp_with(signals, ids):
    o = opp("a", 100)
    return o.model_copy(update={"signal_ids": ids, "sources": [s.source for s in signals]})


def test_background_signal_does_not_drive_recency():
    bg, cur = sig("b", 5, "https://a.com/b", background=True), sig("c", 300, "https://a.com/c")
    out = run([opp_with([bg, cur], ["b", "c"])], [bg, cur])
    assert out[0].score_breakdown.recency == recency_for(300)


def test_same_url_on_background_and_current_signal_uses_current():
    bg = sig("b", 5, "https://a.com/same", background=True)
    cur = sig("c", 5, "https://a.com/same")
    assert run([opp_with([bg, cur], ["b", "c"])], [bg, cur])[0].score_breakdown.recency == 25


def test_fresh_conflict_signal_does_not_drive_recency():
    conflict = sig("x", 1, "https://a.com/x", conflict=True, conflict_with=["c"])
    cur = sig("c", 300, "https://a.com/c")
    out = run([opp_with([conflict, cur], ["x", "c"])], [conflict, cur])
    assert out[0].score_breakdown.recency == recency_for(300)


def test_unknown_signal_ids_skipped():
    cur = sig("c", 5, "https://a.com/c")
    out = run([opp_with([cur], ["zzz", "c"])], [cur])
    assert out[0].score_breakdown.recency == 25
    assert run([opp_with([cur], ["zzz"])], [cur])[0].score_breakdown.recency == 0


def recency_for(days):
    return round(25 * (365 - days) / 335)


def test_input_not_mutated_and_empty():
    o = opp("a", 100)
    run([o])
    assert o.rank == 0 and o.score_breakdown is None
    assert run([]) == []
