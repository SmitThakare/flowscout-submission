"""Plan tiers (final owner spec, Nov 29). Each idea is in exactly one tier, sorted by score within it:
- "Act now": live or timely (a current campaign, a recent source, a dated upcoming trigger);
- "Plan next": confirmed and owned, no current trigger (the Seacoast dealer display);
- "Needs confirmation": depends on an unconfirmed future event, with "Needs: <what to confirm>".
Ideas with no claim left after the shipping gate are dropped from the plan (kept in the saved run only), the rest are
numbered 1..N, and totals count only them. No "discovery" label and no confidence tag anywhere on the page."""
from datetime import date
from types import SimpleNamespace

from flowscout.models import Signal, Source
from flowscout.nodes.rank import needs_line, rank
from tests.test_stage_c import TODAY, opp

NOW = Signal(id="s", claim="c", channel="press", touchpoint="t", controlled_by="brand", confidence="high",
             source=Source(url="https://navimow.com/x", date=date(2026, 11, 1), quote="q", verified_via="fetched"))


def ranked(ideas, signals=(NOW,)):
    out = rank({"opportunities": ideas, "signals": list(signals), "campaigns": []}, SimpleNamespace(segment=None),
               today=TODAY)["opportunities"]
    return sorted(out, key=lambda o: o.rank)


def test_tiers_go_act_now_then_plan_next_then_needs_confirmation_sorted_by_score_within_each():
    act_low = opp("act_low", "Black Friday 2026 sale-page FlowURLs", fit=5)
    act_high = opp("act_high", "Pitch Ranking FlowURLs (TOP 14 partnership)", fit=30)
    plan = opp("plan", "Seacoast dealer showroom display code", fit=30)  # no current source: no trigger
    needs = opp("needs", "Prime Day 2027 FlowURLs in sale links", fit=30)
    for o in (act_low, act_high, needs):
        o.signal_ids = ["s"]
    out = ranked([needs, plan, act_low, act_high])
    assert [o.id for o in out] == ["act_high", "act_low", "plan", "needs"]
    assert [o.tier for o in out] == ["Act now", "Act now", "Plan next", "Needs confirmation"]
    assert out[0].score >= out[1].score


def test_needs_line_says_what_to_confirm():
    o = opp("n", "2027 launch pre-sale: per-channel FlowURLs in launch films")
    o.next_step = "Ask Freya Z. (Digital Marketing Manager) whether a 2027 launch pre-sale is planned and when, then " \
                  "agree a baseline."
    assert needs_line(o) == "Needs: confirm whether a 2027 launch pre-sale is planned and when"
    o = opp("n", "Terranox PM1400 pro waitlist: booth Flowcodes at the next Equip Expo")
    o.next_step = "Ask the US events lead which 2027 pro shows Navimow has booked and when PM1400 sales open, then agree."
    assert needs_line(o) == "Needs: confirm which 2027 pro shows Navimow has booked and when PM1400 sales open"
    o = opp("n", "CES 2027 booth: demo-station codes (if Navimow exhibits)")
    o.next_step = "Agree the giveaway baseline."
    assert needs_line(o) == "Needs: confirm Navimow exhibits"
    o = opp("n", "Prime Day 2027 FlowURLs in sale links")
    o.next_step = "Agree a baseline."
    assert needs_line(o) == "Needs: confirm Prime Day 2027 FlowURLs in sale links is going ahead"


def test_the_page_drops_unsupported_ideas_renumbers_and_shows_tiers_without_discovery_or_confidence(tmp_path):
    from tests.test_account_page import account_run, page
    run = account_run()
    ideas = sorted(run.opportunities, key=lambda o: o.rank)
    dropped = ideas[0]
    dropped.no_support = True
    dropped.title = "Dropped idea with no shipped claim"
    for n, o in enumerate(ideas[1:], 1):
        o.rank, o.tier = n, "Act now"
    ideas[-1].tier, ideas[-1].needs = "Needs confirmation", "Needs: confirm the 2027 sale dates"
    ideas[-1].discovery = True
    html = page(tmp_path, run)
    assert "Dropped idea with no shipped claim" not in html
    assert f"All {len(ideas) - 1} ideas" in html
    assert f"1. <strong>{ideas[1].title}</strong>" in html
    assert "Act now" in html and "Needs confirmation" in html and "Needs: confirm the 2027 sale dates" in html
    assert "discovery" not in html.lower().replace("discovery_queries", "")
    assert " confidence</span>" not in html and "Discovery (needs confirmation)" not in html


def test_people_show_confirmed_public_or_likely_apollo(tmp_path):
    from flowscout.models import Owner, RosterPerson
    from tests.test_account_page import account_run, page
    run = account_run()
    top = sorted(run.opportunities, key=lambda o: o.rank)[0]
    apollo = RosterPerson(name="Freya Z***", title="Digital Marketing Manager", provider="apollo", confidence="likely")
    top.owner = Owner(role="E-commerce / digital marketing", idea_type="online_promo", person=apollo)
    run.roster = [apollo]
    html = page(tmp_path, run)
    assert "likely (Apollo)" in html


def test_needs_line_never_ends_inside_an_open_parenthesis():
    o = opp("n", "Prime Day 2027 deal links")
    o.next_step = "Ask Claudia M. whether a Prime Day 2027 sale is planned (pitch by Apr 24, 2027), then agree."
    assert needs_line(o) == "Needs: confirm whether a Prime Day 2027 sale is planned"


def test_next_moves_name_the_ideas_owner_never_a_linked_ceo(tmp_path):
    from flowscout.models import Contact, Owner, RosterPerson
    from flowscout.render.account_view import next_moves
    from flowscout.render.markdown import render_markdown
    from tests.test_account_page import account_run, page
    run = account_run()
    top = sorted(run.opportunities, key=lambda o: o.rank)[0]
    top.headline = "Sell more on Black Friday"
    freya = RosterPerson(name="Freya Z***", title="Digital Marketing Manager", provider="apollo", confidence="likely")
    top.owner = Owner(role="E-commerce / digital marketing", idea_type="online_promo", person=freya)
    run.contacts = [Contact(name="George Ren", title="CEO", org="Navimow", buying_role="executive", signal_ids=[],
                            opportunity_ids=[o.id for o in run.opportunities])]
    from datetime import date
    m = next_moves(run, date(2026, 11, 29))[0]
    assert m.owner is not None and m.owner.person.name == "Freya Z***"
    md = render_markdown(run)
    assert "George Ren, CEO" not in md and "Freya Z., Digital Marketing Manager" in md
    assert "### 1. Sell more on Black Friday" in md
    html = page(tmp_path, run)
    assert "<strong>Freya Z.</strong>, Digital Marketing Manager" in html and "<strong>George Ren</strong>" not in html


def test_the_plan_never_says_discovery_even_in_model_prose():
    from flowscout.render.account_view import plan_view
    from tests.test_account_page import account_run
    run = account_run()
    o = run.opportunities[0]
    o.why_flowcode = "Which dealers join is a discovery question. The next show dates are discovery questions."
    o.flowcode_play = "Codes on the counter; timing is a discovery question."
    v = next(x for x in plan_view(run).opportunities if x.id == o.id)
    assert "discovery" not in (v.why_flowcode + v.flowcode_play).lower()
    assert "is a question to confirm with the owner" in v.why_flowcode
    assert "are questions to confirm with the owner" in v.why_flowcode


def test_tier_reasons_are_one_short_line():
    from flowscout.nodes.rank import TIER_REASONS

    assert set(TIER_REASONS) == {"Act now", "Plan next", "Needs confirmation"}
    assert all(len(r.split()) <= 7 and r.endswith(".") for r in TIER_REASONS.values())
