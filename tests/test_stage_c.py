"""Stage C (free): discovery ranking, the lead move, ranking evals that keep the original rank slots, and the renamed
golden-campaign metric.

- An idea that depends on an unconfirmed future event (Prime Day 2027, CES 2027, an unconfirmed launch, a regulatory
  date) is flagged and goes to the "Needs confirmation" tier, after "Act now" and "Plan next" (tests/test_tiers.py).
- The lead move is the best confirmed, owned idea.
- P@5 / nDCG@5 use the original rank slots, report label coverage, and are withheld when the top 5 isn't fully labelled.
"""
from datetime import date
from types import SimpleNamespace

from flowscout.models import FlowIDEstimate, Opportunity, Source
from flowscout.nodes.rank import depends_on_unconfirmed, rank

TODAY = date(2026, 11, 28)


def opp(oid, title, whats="Navimow ran its Black Friday 2026 sale.", controlled_by="brand", fit=20):
    return Opportunity(id=oid, title=title, touchpoint="t", controlled_by=controlled_by, lifecycle_stage="discover",
                       whats_happening=whats, why_flowcode="w", flowcode_products=["Flowcodes"], flowcode_play="p",
                       play_type="new", precedent=None, signal_ids=[],
                       sources=[Source(url="https://navimow.com/x", date=TODAY, quote="q")], fit_rationale="r",
                       fit_score=fit, est_monthly_flowids=FlowIDEstimate(low=1, mid=2, high=3, assumptions=[]),
                       buyer_role="b", next_step="n", confidence="medium")


def test_unconfirmed_future_events_are_discovery():
    for t, w in [("Prime Day 2027 FlowURLs in sale links", "Prime Day 2026 ran in June."),
                 ("CES 2027 booth codes to a launch notify list", "Navimow exhibited at CES 2026."),
                 ("EU battery-label QR readiness ahead of February 18, 2027", "The H5 Pro was shown at IFA 2026."),
                 ("V iQ dealer counter card", "Husqvarna expects to bring the V iQ range to the US in 2027."),
                 ("Terranox codes at the next commercial trade show", "GaLaBau 2026 showed the upcoming Terranox."),
                 ("EU battery-label readiness (discovery)", "The H5 Pro was shown at IFA 2026."),
                 ("Terranox PM1400 pro waitlist: booth Flowcodes® at the next Equip Expo or GaLaBau",
                  "At Equip Expo 2026, Navimow showed a PM1400 preview.")]:
        assert depends_on_unconfirmed(opp("o", t, w), TODAY), t


def test_confirmed_current_activity_is_not_discovery():
    for t, w in [("Pitch Ranking FlowURLs (TOP 14 partnership)",
                  "Navimow is Official Supplier of the TOP 14 for three seasons through 2029."),
                 ("Black Friday 2026 sale-page FlowURLs", "The Black Friday 2026 campaign runs Nov 4 to Dec 2, 2026.")]:
        assert not depends_on_unconfirmed(opp("o", t, w), TODAY), t


def test_unconfirmed_ideas_rank_last_and_carry_the_flag():
    ideas = [opp("a", "Prime Day 2027 FlowURLs", fit=30),
             opp("b", "TOP 14 Pitch Ranking FlowURLs", "Navimow is Official Supplier of the TOP 14.",
                 controlled_by="partner", fit=25),
             opp("c", "Black Friday 2026 sale-page FlowURLs", fit=10)]
    from flowscout.models import Signal
    s = Signal(id="s", claim="c", channel="press", touchpoint="t", controlled_by="brand", confidence="high",
               source=Source(url="https://navimow.com/x", date=date(2026, 11, 1), quote="q", verified_via="fetched"))
    for o in ideas:
        o.signal_ids = ["s"]  # current activity: a source from this month
    out = rank({"opportunities": ideas, "signals": [s], "campaigns": []}, SimpleNamespace(segment=None), today=TODAY)
    assert sorted(out["opportunities"], key=lambda o: o.rank)[-1].id == "a"  # Needs confirmation goes last
    by = {o.id: o for o in out["opportunities"]}
    assert by["a"].discovery and not by["b"].discovery and not by["c"].discovery


def test_a_past_confirmed_idea_is_plan_next_and_ranks_above_an_unconfirmed_one():
    """Final tiers: confirmed with no current trigger is "Plan next"; an unconfirmed future event "Needs confirmation"."""
    from flowscout.models import Signal
    s = Signal(id="s", claim="c", channel="press", touchpoint="t", controlled_by="brand", confidence="high",
               source=Source(url="https://navimow.com/x", date=date(2026, 11, 1), quote="q", verified_via="fetched"))
    old = opp("old", "Pro trade show stand code", fit=30)  # no current source: not timely
    disc = opp("disc", "V iQ reveal Shorts notify-me", "Husqvarna expects to bring V iQ to the US in 2027.", fit=10)
    disc.signal_ids = ["s"]
    out = rank({"opportunities": [old, disc], "signals": [s], "campaigns": []}, SimpleNamespace(segment=None),
               today=TODAY)
    assert [(o.id, o.tier) for o in sorted(out["opportunities"], key=lambda o: o.rank)] == [
        ("old", "Plan next"), ("disc", "Needs confirmation")]


def test_the_lead_move_is_the_best_confirmed_owned_idea():
    from flowscout.models import Campaign
    from flowscout.render.account_view import next_moves
    from tests.test_render import make_run
    run = make_run(3)
    ranked = sorted(run.opportunities, key=lambda o: o.rank)
    ranked[0].discovery = True  # a discovery idea with a live campaign must not lead
    run.campaigns = [Campaign(id="c1", name="Prime Day 2027", kind="sale", signal_ids=ranked[0].signal_ids,
                              status="upcoming", start=date(2027, 7, 1))]
    moves = next_moves(run, TODAY)
    assert moves[0].opportunity_id != ranked[0].id


def test_needs_confirmation_is_said_in_markdown_without_the_word_discovery():
    from flowscout.render.markdown import render_markdown
    from tests.test_account_page import account_run
    run = account_run()
    top = sorted(run.opportunities, key=lambda o: o.rank)[0]
    top.discovery, top.tier, top.needs = True, "Needs confirmation", "Needs: confirm the 2027 sale dates"
    md = render_markdown(run)
    assert "Needs: confirm the 2027 sale dates" in md and "`discovery`" not in md


def test_ranking_metrics_keep_rank_slots_report_coverage_and_withhold_when_incomplete():
    from flowscout.evals.full import ranking_metrics
    full = ranking_metrics([3, 2, None, 1, 0, 3])  # slot 3 unlabelled
    assert full["coverage5"] == 0.8 and full["ndcg5"] is None and full["p5"] is None
    done = ranking_metrics([3, 2, 0, 1, 0, None])
    assert done["coverage5"] == 1.0 and done["p5"] == 0.4 and 0 < done["ndcg5"] <= 1
    # the original slots: a 0 at rank 3 stays at rank 3 (compressing would move later grades up)
    assert ranking_metrics([3, 3, 0, 3, 3])["ndcg5"] < 1
    assert ranking_metrics([])["coverage5"] is None


def test_report_names_golden_campaign_mentions():
    from flowscout.evals.full import render_report
    md = render_report({"today": TODAY, "groups": {}, "calibration": {}})
    assert "Golden campaign mentions found" in md and "Golden campaigns found" not in md
