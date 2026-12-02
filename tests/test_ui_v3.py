"""Owner review, Nov 29: UI and scoring fixes ($0, no model calls).

1. No replay/live notice, no "researched … · run …" line, no "Who to pitch" CEO override, no committee quote blocks.
2. One clickable site name per source, no "(page date)" clutter.
3. A compact People line per idea: name, title, confidence, one source link.
4. Contacts count from the roster: "N people: X confirmed, Y likely".
5. People attached to ideas by role fit; the CEO only for company-wide ideas.
6. US market: never € and $ in one range; non-US prices labelled; Size only the company's own numbers.
7. Score breakdown per idea and the ranking rule.
8. "Estimated FlowIDs/month (scenario, unvalidated)" with the formula and each input sourced or "assumption".
9. Scoring: Timing (live/upcoming/always-on = full), Account value by the tier an idea could lead to (public prices),
   Evidence full with a page-verified official source; a one-line "why this score".
"""
import re
from datetime import date
from types import SimpleNamespace

from flowscout.models import Campaign, FlowIDEstimate, Opportunity, Owner, RosterPerson, Source
from tests.test_account_page import account_run, page

TODAY = date(2026, 11, 28)


def person(name, title, conf="likely", provider="apollo", url=None):
    return RosterPerson(name=name, title=title, provider=provider, confidence=conf, source_url=url,
                        source_date=date(2026, 10, 1))


ROSTER = [person("George Ren", "CEO", "verified", "public", "https://navimow.com/blogs/newsroom/a"),
          person("Lisa Lee", "E-Commerce Supervisor"), person("Freya Z***", "Digital Marketing Manager"),
          person("Claudia M***", "Director of Sales, Distributor & Dealer Channel"),
          person("Bob B***", "Director of Retail Sales"),
          person("Antoine C***", "Channel Marketing Manager - France, Italy, Spain, Portugal")]


def plan():
    run = account_run()
    run.roster = list(ROSTER)
    top = sorted(run.opportunities, key=lambda o: o.rank)[0]
    top.owner = Owner(role="E-commerce / digital marketing", idea_type="online_promo", person=ROSTER[2],
                      reason="online promo idea")
    return run, top


# 1-4: the page

def test_runs_page_has_no_replay_notice_or_run_id_line(tmp_path):
    from fastapi.testclient import TestClient

    from flowscout import storage
    from flowscout.cache import PageCache
    from flowscout.deps import Deps
    from flowscout.segments import load_active_segment
    from flowscout.web.app import create_app
    from tests.fakes import FakeLLM
    conn = storage.connect(tmp_path / "t.db")
    run, _ = plan()
    storage.save_run(conn, run)
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    with TestClient(create_app(deps)) as c:
        html = c.get("/").text
    assert "FLOWSCOUT_ALLOW_LIVE" not in html and "Replay plays back" not in html
    assert "· run <a" not in html and "researched " not in html


def test_plan_page_drops_the_ceo_override_committee_quotes_and_date_clutter(tmp_path):
    run, top = plan()
    html = page(tmp_path, run)
    assert "Who to pitch" not in html and "practitioner practice" not in html
    assert "page date" not in html and "URL date" not in html and "last public mention" not in html


def test_each_idea_has_a_compact_people_line(tmp_path):
    run, top = plan()
    html = page(tmp_path, run)
    body = html[html.index(f'id="opp-{top.id}"'):]
    body = body[:body.index("</details>")]
    assert "People" in body and "Freya Z." in body and "Digital Marketing Manager" in body
    assert "Lisa Lee" in body  # e-commerce: related by role fit
    assert "George Ren" not in body  # never the CEO for a non-company-wide idea


def test_contacts_count_comes_from_the_roster_with_the_split(tmp_path):
    run, _ = plan()
    html = page(tmp_path, run)
    assert "6 people" not in html and '<dt class="label">People</dt><dd class="value">6</dd>' in html  # owner: label People, value 6


# 5: people by role fit

def test_related_people_by_role_fit_and_ceo_only_for_company_wide():
    from flowscout.owners import related_people
    from tests.test_roster import opp
    dealer = related_people(opp("Dealer counter card for golf courses"), ROSTER)
    assert {p.name for p in dealer} >= {"Claudia M***", "Bob B***"} and "George Ren" not in {p.name for p in dealer}
    online = related_people(opp("Prime Day sale links"), ROSTER)
    assert {p.name for p in online} >= {"Lisa Lee", "Freya Z***"}
    assert "George Ren" in {p.name for p in related_people(opp("Company-wide Flowcode rollout"), ROSTER)}
    top5 = [opp(t) for t in ("Dealer counter card", "Prime Day sale links", "Box setup code", "TOP 14 rugby fans",
                             "CES 2027 booth")]
    ceo_ideas = [o for o in top5 if "George Ren" in {p.name for p in related_people(o, ROSTER)}]
    assert ceo_ideas == []


# 6: currency

def test_never_euro_and_dollar_in_one_range():
    from flowscout.nodes.glance import us_prices
    assert us_prices("Wire-free robotic lawn mowers for homes and commercial sites, from €1,000 for i2 AWD to "
                     "$2,999 for X450.") == "Wire-free robotic lawn mowers for homes and commercial sites."
    assert us_prices("Robot mowers from $999 to $2,999.") == "Robot mowers from $999 to $2,999."
    assert us_prices("Automower 308V sells at GBP 1,249.").startswith("UK: ")
    assert us_prices("i2 AWD from €1,000.").startswith("EU: ")


def test_glance_card_shows_no_mixed_currency_range(tmp_path):
    from flowscout.models import GlanceLine
    run, _ = plan()
    run.glance = [GlanceLine(label="What they sell", text="Robot mowers, from €1,000 for i2 AWD to $2,999 for X450.",
                             signal_ids=["retail-0"])]
    head = page(tmp_path, run)
    head = head[:head.index('id="overview"')]
    assert "€" not in head and "Robot mowers." in head


# 7-8: score breakdown, ranking rule, FlowIDs

def test_score_breakdown_ranking_rule_and_flowid_formula_on_the_page(tmp_path):
    from flowscout.models import ScoreBreakdown
    run, top = plan()
    top.score_breakdown = ScoreBreakdown(recency=25, fit=18, evidence=25, deal_size=12, realism=7, tier="Growth",
                                         why="Timing: always-on touchpoint")
    html = page(tmp_path, run)
    for label in ("Timing", "Fit + realism", "Evidence", "Account value", 'class="bars"'):
        assert label in html, label
    assert "Ranked: confirmed" not in html  # owner: no ranking-rule line on the page
    assert "Estimated FlowIDs/month (scenario, unvalidated)" in html
    assert "units per year × reach × identify rate ÷ 12" in html
    assert "Would be validated against Flowcode scan data." in html
    assert "assumption" in html


# 9: scoring

def opp9(title, sources, touchpoint="t", fit=20, mid=50):
    return Opportunity(id="o", title=title, touchpoint=touchpoint, controlled_by="brand", lifecycle_stage="discover",
                       whats_happening="w", why_flowcode="w", flowcode_products=["Flowcodes"], flowcode_play="p",
                       play_type="new", precedent=None, signal_ids=[], sources=sources, fit_rationale="r",
                       fit_score=fit, feasibility=4, actionability=4,
                       est_monthly_flowids=FlowIDEstimate(low=1, mid=mid, high=mid * 2, assumptions=[]),
                       buyer_role="b", next_step="n", confidence="medium")


OLD = Source(url="https://www.engadget.com/x", date=date(2026, 1, 6), quote="q", verified_via="fetched")
PR = Source(url="https://www.prnewswire.com/x", date=date(2026, 6, 23), quote="q", verified_via="fetched")
SNIP = Source(url="https://news.example/x", date=date(2026, 11, 1), quote="q", verified_via="search_citation")


def test_timing_is_full_for_live_upcoming_or_always_on_and_low_for_a_past_one_off():
    from flowscout.scoring import score
    always_on = opp9("i2 AWD box setup code", [OLD], touchpoint="Product packaging")
    assert score(always_on, TODAY, [OLD]).recency == 25
    one_off = opp9("CES 2026 booth follow-up", [OLD], touchpoint="CES booth")
    assert score(one_off, TODAY, [OLD]).recency < 10
    assert score(one_off, TODAY, [OLD], live=True).recency == 25


def test_evidence_full_with_a_page_verified_official_source_and_snippets_count_less():
    from flowscout.scoring import evidence_score
    assert evidence_score([PR], domain="navimow.com") == 25
    assert evidence_score([SNIP], domain="navimow.com") < evidence_score([OLD], domain="navimow.com")


def test_account_value_by_the_tier_an_idea_could_lead_to():
    from flowscout.scoring import account_tier
    assert account_tier(opp9("Dealer counter card", [PR]))[0] == "Enterprise"
    assert account_tier(opp9("i2 AWD box setup code", [PR], touchpoint="Product packaging"))[0] == "Enterprise"
    assert account_tier(opp9("Prime Day sale links", [PR]))[0] == "Growth"
    assert account_tier(opp9("CES 2027 booth codes", [PR], touchpoint="CES booth"))[0] == "Pilot"
    season = opp9("TOP 14 Navimow Pitch Ranking: FlowURL and matchday Flowcodes® to a French garden-match hub", [PR],
                  touchpoint="TOP 14 rugby official supplier and Navimow Pitch Ranking")
    season.whats_happening = "Navimow became Official Supplier of the TOP 14 for three seasons through 2029."
    assert account_tier(season)[0] == "Growth"  # a multi-season sponsorship recurs: not a one-off pilot
    from flowscout.scoring import TIERS
    from flowscout.submission import load_private_patterns
    assert "$144K" in str(TIERS)  # public prices only; private ones come from docs/local (gitignored)
    assert not any(re.search(p, str(TIERS)) for p in load_private_patterns())


def test_rank_writes_a_one_line_why_this_score():
    from flowscout.nodes.rank import rank
    o = opp9("i2 AWD box setup code", [PR], touchpoint="Product packaging")
    o.signal_ids = []
    [r] = rank({"opportunities": [o], "signals": [], "campaigns": [],
                "company": SimpleNamespace(domain="navimow.com")}, SimpleNamespace(segment=None),
               today=TODAY)["opportunities"]
    assert r.score_breakdown.tier == "Enterprise" and r.score_breakdown.why
    assert "always-on" in r.score_breakdown.why.lower() and "Enterprise" in r.score_breakdown.why
