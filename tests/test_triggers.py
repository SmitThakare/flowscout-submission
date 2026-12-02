"""Segment triggers (Nov 29): curated official rules or events in docs/industries.md, each with an official source URL,
date and the exact quote. A trigger applies to a company only when one of its SHIPPED claims shows the link (all the
trigger's "applies if" patterns in that one claim). A trigger idea cites two sources: the rule (official page) and the
company fact (the shipped claim's own signals)."""
from datetime import date, datetime
from types import SimpleNamespace

from flowscout.cache import PageCache
from flowscout.gate import gate_run
from flowscout.models import CitedSentence, Signal, Source
from flowscout.render.markdown import date_label
from flowscout.models import CompanyRun, Company, RunMeta
from flowscout.triggers import (SegmentTrigger, TriggerDraft, build_trigger_idea, match_trigger, parse_segment_triggers,
                                trigger_signal)
from tests.test_stage_c import opp as _base_opp


def opp(oid, **update):
    return _base_opp(oid, "t").model_copy(update=update)

TODAY = date(2026, 11, 29)

BULLET = ("- **Segment triggers (id | name | official source | source date | quote | applies if):** "
          "eu-battery-qr | EU Batteries Regulation: QR code on battery labels | https://environment.ec.europa.eu/news/x | "
          "2023-08-17 | A QR code will provide access to a digital passport with detailed information on each battery | "
          r"\b(France|Germany|EU|European|Europe Division)\b & mower|robot; "
          "gs1-sunrise-2027 | GS1 Sunrise 2027 | https://www.gs1us.org/s | none | This initiative supports retailers | "
          "Amazon|Walmart|Home Depot")


def _trigger(**kw):
    base = dict(id="eu-battery-qr", name="EU Batteries Regulation: QR code on battery labels",
                url="https://environment.ec.europa.eu/news/x", source_date=date(2023, 8, 17),
                quote="A QR code will provide access to a digital passport with detailed information on each battery",
                applies_if=[r"\b(France|EU)\b", r"mower|robot"])
    base.update(kw)
    return SegmentTrigger(**base)


def _sig(sid, claim, quote, url="https://www.tmcnet.com/a", d=date(2026, 9, 7)):
    return Signal(id=sid, claim=claim, channel="partnerships", touchpoint="TOP 14", controlled_by="partner",
                  source=Source(url=url, date=d, quote=quote, verified_via="fetched"), confidence="high")


def _run_with(opps, signals):
    return CompanyRun(meta=RunMeta(run_id="r-t", company="Navimow", segment="s", run_at=datetime(2026, 11, 29, 9)),
                      company=Company(input="Navimow", name="Navimow", domain="navimow.com", parent=None,
                                      segment="s"),
                      signals=signals, touchpoints=[], opportunities=opps)


def test_parse_segment_triggers_reads_each_entry():
    ts = parse_segment_triggers(BULLET.split(":** ", 1)[1])
    assert [t.id for t in ts] == ["eu-battery-qr", "gs1-sunrise-2027"]
    assert ts[0].source_date == date(2023, 8, 17) and ts[1].source_date is None
    assert ts[0].applies_if == [r"\b(France|Germany|EU|European|Europe Division)\b", "mower|robot"]
    assert ts[1].quote == "This initiative supports retailers"


def test_segment_config_carries_segment_triggers(tmp_path):
    from flowscout.segments import load_active_segment
    f = tmp_path / "industries.md"
    f.write_text("## ACTIVE SEGMENT: Test\n- **Covers:** x\n" + BULLET + "\n")
    assert [t.id for t in load_active_segment(f).segment_triggers] == ["eu-battery-qr", "gs1-sunrise-2027"]


def test_trigger_applies_only_when_one_shipped_claim_shows_the_link():
    s1 = _sig("people-1", "Navimow entered France in 2023.", "a robot mower brand that entered France in 2023")
    o = opp("opp-5", whats_happening_cited=[CitedSentence(sentence="Navimow entered France in 2023.",
                                                          signal_ids=["people-1"])], signal_ids=["people-1"])
    hit = match_trigger(_trigger(), [o], {"people-1": s1})
    assert hit is not None and hit.sentence == "Navimow entered France in 2023." and hit.signal_ids == ["people-1"]
    assert match_trigger(_trigger(applies_if=[r"\bCES\b"]), [o], {"people-1": s1}) is None


def test_a_claim_whose_own_sentence_shows_the_link_wins():
    top14 = _sig("partnerships-5", "TOP 14 deal", "the robot mower brand's France rugby deal")
    france = _sig("people-1", "Europe GM", "Navimow entered France in 2023, the robot mower maker said")
    o1 = opp("opp-5", rank=1, signal_ids=["partnerships-5", "people-1"], whats_happening_cited=[
        CitedSentence(sentence="Navimow became Official Supplier of the TOP 14.", signal_ids=["partnerships-5"]),
        CitedSentence(sentence="Navimow entered France in 2023.", signal_ids=["people-1"])])
    hit = match_trigger(_trigger(), [o1], {"partnerships-5": top14, "people-1": france})
    assert hit.sentence == "Navimow entered France in 2023."


def test_unverified_claims_never_match():
    s1 = _sig("people-1", "x", "a robot mower brand in France")
    o = opp("opp-5", whats_happening_cited=[], signal_ids=[],
            unverified_cited=[CitedSentence(sentence="Navimow sells mowers in France.", signal_ids=["people-1"])])
    assert match_trigger(_trigger(), [o], {"people-1": s1}) is None


def test_trigger_signal_is_verified_only_when_the_quote_is_on_the_cached_page(tmp_path):
    cache = PageCache(tmp_path)
    t = _trigger()
    cache.put(t.url, 200, "Intro. " + t.quote + ". More.", datetime(2026, 11, 29, 9))
    s = trigger_signal(t, cache)
    assert s.id == "trigger-eu-battery-qr" and s.source.verified_via == "fetched" and not s.source.unverified
    assert s.source.date == date(2023, 8, 17) and s.source.date_basis == "official"
    cache.put(t.url, 200, "A different page.", datetime(2026, 11, 29, 9))
    assert trigger_signal(t, cache).source.unverified is True


def test_date_label_for_official_pages():
    s = Source(url="https://x.eu", date=date(2023, 8, 17), quote="q", date_basis="official")
    assert date_label(s) == "2023-08-17, official page"
    assert date_label(s.model_copy(update={"date": None})) == "official page, undated"


def _official_sig(d=date(2023, 8, 17)):
    return Signal(id="trigger-eu-battery-qr", claim="rule", channel="regulation", touchpoint="Battery label",
                  controlled_by="brand", confidence="high",
                  source=Source(url="https://environment.ec.europa.eu/news/x", date=d, quote="q",
                                verified_via="fetched", date_basis="official"))


def test_gate_ships_an_official_rule_page_checked_in_the_last_30_days():
    from flowscout.evals.labels import claim_key
    sig = _official_sig()
    o = opp("opp-9", whats_happening_cited=[CitedSentence(sentence="Rule.", signal_ids=[sig.id])],
            signal_ids=[sig.id], sources=[sig.source])
    run = _run_with([o], [sig])
    key = claim_key(run.meta.run_id, "opp-9", "Rule.", sig.source.url)
    fresh = {sig.source.url: datetime(2026, 11, 29, 9)}
    gated, _ = gate_run(run, {key: True}, TODAY, fetched=fresh)
    assert [c.sentence for c in gated.opportunities[0].whats_happening_cited] == ["Rule."]
    utc_ahead = {sig.source.url: datetime(2026, 11, 30, 2)}  # fetch time stored in UTC, a day past local today
    gated, _ = gate_run(run, {key: True}, TODAY, fetched=utc_ahead)
    assert [c.sentence for c in gated.opportunities[0].whats_happening_cited] == ["Rule."]
    stale = {sig.source.url: datetime(2026, 9, 1, 9)}
    gated, _ = gate_run(run, {key: True}, TODAY, fetched=stale)
    assert gated.opportunities[0].whats_happening_cited == []


DRAFT = TriggerDraft(
    title="EU battery label QR that opens a Navimow setup and recycling page",
    rule_sentence="EU rules add a QR code to battery labels that opens detailed battery information.",
    touchpoint="Battery label and mower body", controlled_by="brand", lifecycle_stage="own",
    why_flowcode="A Flowcode on the label can carry the rule's battery data and the owner's setup page.",
    flowcode_play="Battery-label Flowcode → FlowHubs page with battery info, setup and recycling",
    flowcode_products=["Flowcodes", "FlowHubs", "Made-up Product"], play_type="new",
    fit_rationale="The label code is required anyway; Flowcode makes it useful.", fit_score=20, feasibility=3,
    actionability=3, buyer_role="product", next_step="Ask the Europe GM which battery label goes live first.",
    units_per_year=20000, reach=0.2, identify_rate=0.1)


def test_build_trigger_idea_cites_the_rule_and_the_company_fact():
    rule = _official_sig()
    fact = CitedSentence(sentence="Navimow entered France in 2023.", signal_ids=["people-1"])
    company_sig = _sig("people-1", "x", "a robot mower brand in France")
    aliases = {"flowcodes": "Flowcodes®", "flowhubs": "FlowHubs™"}
    o = build_trigger_idea("opp-t1", _trigger(), DRAFT, rule, fact, {"people-1": company_sig}, aliases)
    assert [c.signal_ids for c in o.whats_happening_cited] == [[rule.id], ["people-1"]]
    assert o.whats_happening_cited[1].sentence == fact.sentence
    assert o.flowcode_products == ["Flowcodes®", "FlowHubs™"]
    assert o.signal_ids == [rule.id, "people-1"] and len(o.sources) == 2
    assert o.est_monthly_flowids.mid == round(20000 * 0.2 * 0.1 / 12)
    assert all(a.source_url is None for a in o.est_monthly_flowids.assumptions)


def test_build_trigger_idea_rejects_a_draft_with_no_catalog_product():
    rule = _official_sig()
    fact = CitedSentence(sentence="Navimow entered France in 2023.", signal_ids=["people-1"])
    bad = DRAFT.model_copy(update={"flowcode_products": ["Made-up Product"]})
    assert build_trigger_idea("opp-t1", _trigger(), bad, rule, fact, {"people-1": _sig("people-1", "x", "q")},
                              {"flowcodes": "Flowcodes®"}) is None


def test_trigger_ideas_need_confirmation_until_a_source_dates_the_rule_for_the_company():
    from flowscout.nodes.rank import rank
    rule = _official_sig()
    fact = CitedSentence(sentence="Navimow entered France in 2023.", signal_ids=["people-1"])
    o = build_trigger_idea("opp-t1", _trigger(), DRAFT, rule, fact, {"people-1": _sig("people-1", "x", "q")},
                           {"flowcodes": "Flowcodes®"})
    assert o.trigger_id == "eu-battery-qr"
    state = {"company": SimpleNamespace(domain="navimow.com"), "signals": [rule, _sig("people-1", "x", "q")],
             "campaigns": [], "roster": [], "opportunities": [o]}
    out = rank(state, SimpleNamespace(segment=SimpleNamespace(triggers=[])), today=TODAY)["opportunities"][0]
    assert out.tier == "Needs confirmation" and out.needs.startswith("Needs: confirm")


def test_active_segment_lists_only_verified_official_triggers():
    from flowscout.segments import load_active_segment
    ts = load_active_segment().segment_triggers
    assert {t.id for t in ts} >= {"eu-battery-qr", "gs1-sunrise-2027", "ces-2027"}
    assert all(t.url.startswith("https://") and t.quote for t in ts)
    hosts = {t.id: t.url.split("/")[2] for t in ts}
    assert hosts["eu-battery-qr"].endswith("europa.eu") and hosts["gs1-sunrise-2027"] == "www.gs1us.org"
    assert hosts["ces-2027"] == "www.ces.tech"
    _ = SimpleNamespace  # keep import for helpers
