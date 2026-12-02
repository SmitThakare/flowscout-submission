from datetime import date, datetime, timezone

from flowscout.catalog.build import Case, FlowcodeCatalog, Play
from flowscout.config import STRONG_MODEL
from flowscout.models import (Assumption, Campaign, CitedSentence, Company, JourneyStep, Precedent, Signal, Source,
                              Touchpoint)
from flowscout.nodes.journeys import Draft, DraftOpp, journeys_and_match
from tests.fakes import FakeLLM

CO = Company(input="Navimow", name="Navimow", domain="navimow.segway.com", parent=None, segment="Test Segment")
CASE_URL = "https://www.flowcode.com/case-study/waterpik"


def sig(i, d=date(2026, 5, 1), **kw):
    return Signal(id=i, claim=f"claim {i}", channel="retail", touchpoint="shelf", controlled_by="retailer",
                  source=Source(url=f"https://x.com/{i}", date=d, quote=f"QUOTE-{i}", verified_via="fetched"),
                  confidence="high", **kw)


TPS = [
    Touchpoint(id="tp-1", name="Home Depot shelf display", lifecycle_stage="consider", controlled_by="retailer",
               status="existing", can_place_code=True, signal_ids=["s1"], rationale="r"),
    Touchpoint(id="new-1", name="Box insert registration", lifecycle_stage="set_up", controlled_by="brand",
               status="new", can_place_code=True, signal_ids=["s1"], rationale="r"),
]


def assume(name, value, url=None, est=True):
    return Assumption(name=name, value=value, source_url=url, is_estimate=est)


def step(order, tp="tp-1", products=("Flowcodes", "FlowHub")):
    return JourneyStep(order=order, touchpoint_id=tp, action=f"step {order}",
                       flowcode_products=list(products), data_captured=["quiz answer"])


def dopp(title="Shelf quiz journey", **kw):
    base = dict(
        title=title, touchpoint="Home Depot shelf display", controlled_by="retailer", lifecycle_stage="consider",
        flowcode_play="Shelf quiz code to box registration, one FlowID.", why_flowcode="FlowID links shelf to box.",
        flowcode_products=["Flowcodes", "FlowHub", "FlowID"],
        journey_steps=[step(1), step(2, "new-1"), step(3, "new-1", ("Smart Rules", "2-way CRM sync"))],
        signal_ids=["s1"], fit_rationale="direct", fit_score=25, buyer_role="Director of Retail Marketing",
        next_step="Pitch the shelf quiz", confidence="high", play_id=None,
        units_per_year=assume("units sold per year", 120000, "https://x.com/s1", False),
        reach=assume("share of buyers passing the shelf", 0.6),
        identify_rate=assume("identify rate (Waterpik 76% discounted)", 0.25),
    )
    base.update(kw)
    base.setdefault("whats_happening_sentences",
                    [CitedSentence(sentence="Navimow is sold at Home Depot.", signal_ids=base["signal_ids"])])
    return DraftOpp(**base)


def play(**kw):
    base = dict(id="registration", name="Product registration via box", touchpoints=["box"],
                lifecycle_stages=["set_up"], flowcode_products=["Flowcodes®"],
                precedent=Precedent(brand="Acme Telco", industry="Tech & Telco", result="76% conversion",
                                    source_url=CASE_URL),
                industries_proven=["Tech & Telco"])
    base.update(kw)
    return Play(**base)


def catalog(plays=(), cases=None):
    if cases is None:
        cases = [Case(brand="Waterpik", industry="Retail & CPG", results=["76% conversion"], source_url=CASE_URL)]
    return FlowcodeCatalog(built_at=datetime(2026, 11, 1, tzinfo=timezone.utc), plays=list(plays), cases=cases)


def run(make_deps, opps, signals=None, tps=None, cat=None, errors=None, llm=None):
    llm = llm or FakeLLM({"Draft": [Draft(opportunities=list(opps))]})
    deps = make_deps(llm)
    deps.catalog = cat
    state = {"company": CO, "signals": [sig("s1")] if signals is None else signals,
             "touchpoints": TPS if tps is None else tps}
    if errors is not None:
        state["errors"] = errors
    return journeys_and_match(state, deps), llm


# ------------------------------------------------------------------- brief tests

def test_sources_come_from_signals_not_model(make_deps):
    out, _ = run(make_deps, [dopp(signal_ids=["s1", "s2"])], signals=[sig("s1"), sig("s2", d=None)])
    opp = out["opportunities"][0]
    assert [s.url for s in opp.sources] == ["https://x.com/s1", "https://x.com/s2"]
    assert opp.sources[0].quote == "QUOTE-s1"
    assert "sources" not in DraftOpp.model_fields


def test_unknown_play_id_is_new_without_precedent(make_deps):
    out, _ = run(make_deps, [dopp(play_id="made-up")], cat=catalog([play()]))
    opp = out["opportunities"][0]
    assert opp.play_type == "new" and opp.precedent is None


def test_adjacent_play_gets_precedent(make_deps):
    out, _ = run(make_deps, [dopp(play_id="registration")], cat=catalog([play()]))
    opp = out["opportunities"][0]
    assert opp.play_type == "adjacent"
    assert opp.precedent.brand == "Acme Telco" and opp.precedent.industry == "Tech & Telco"


def test_proven_play_in_this_segment(make_deps):
    out, _ = run(make_deps, [dopp(play_id="registration")],
                 cat=catalog([play(industries_proven=["Test Segment"])]))
    assert out["opportunities"][0].play_type == "proven"


def test_journey_step_with_unknown_touchpoint_drops_opportunity(make_deps):
    bad = dopp("Bad", journey_steps=[step(1), step(2, "tp-99"), step(3)])
    out, _ = run(make_deps, [bad, dopp("Good")])
    assert [o.title for o in out["opportunities"]] == ["Good"]
    assert "journeys:dropped:1:unknown_touchpoint" in out["errors"]


def test_unsourced_rate_forced_to_estimate(make_deps):
    rate = assume("identify rate", 0.3, None, False)
    out, _ = run(make_deps, [dopp(identify_rate=rate)])
    a = out["opportunities"][0].est_monthly_flowids.assumptions[2]
    assert a.source_url is None and a.is_estimate is True


# ------------------------------------------------------------- controller rulings

def test_ids_assigned_after_filtering(make_deps):
    out, _ = run(make_deps, [dopp("A", signal_ids=["zzz"]), dopp("B"), dopp("C")])
    assert [(o.id, o.title) for o in out["opportunities"]] == [("opp-1", "B"), ("opp-2", "C")]


def test_one_strong_high_effort_call_with_journey_prompt(make_deps):
    _, llm = run(make_deps, [dopp()])
    assert len(llm.calls) == 1
    c = llm.calls[0]
    assert c["model"] == STRONG_MODEL and c["effort"] == "high" and c["schema"] == "Draft"
    assert "smallest pilot that can prove value" in c["system"]
    assert "Do not promise recognition across devices" in c["system"]
    assert "Waterpik 76%" in c["system"] and "Love Corn 62%" in c["system"]
    assert "fit_score" in c["system"] and "0 to 30" in c["system"]
    assert "new-1" in c["user"] and "tp-1" in c["user"] and "QUOTE-s1" in c["user"]
    assert "SEGMENT-MARKER" in c["user"]


def test_journey_prompt_includes_existing_qr_evidence_and_ended_campaign(make_deps):
    llm = FakeLLM({"Draft": [Draft(opportunities=[])]})
    qr = sig("s1")
    qr.source.quote = "Scan the QR code on the card included in the box to install the app."
    campaign = Campaign(id="past", name="Owning the Turf 2026", kind="sponsorship", status="past",
                        start=date(2026, 5, 15), end=date(2026, 6, 13), signal_ids=["s1"])
    journeys_and_match({"company": CO, "signals": [qr], "touchpoints": TPS, "campaigns": [campaign]},
                       make_deps(llm))
    call = llm.calls[0]
    assert qr.source.quote in call["user"]
    assert "Owning the Turf 2026 | past | 2026-05-15 | 2026-06-13 | none | s1" in call["user"]
    assert "pitch a measurable improvement" in call["system"]
    assert "Treat ended campaigns as precedent" in call["system"]


def test_estimate_computed_by_code(make_deps):
    out, _ = run(make_deps, [dopp()])
    e = out["opportunities"][0].est_monthly_flowids
    assert (e.low, e.mid, e.high) == (750, 1500, 2250)


def test_no_catalog_everything_new(make_deps):
    out, _ = run(make_deps, [dopp(play_id="registration")], cat=None)
    opp = out["opportunities"][0]
    assert opp.play_type == "new" and opp.precedent is None


def test_products_canonicalised_and_filtered(make_deps):
    o = dopp(flowcode_products=["flowhub", "Bogus", "FlowID"],
             journey_steps=[step(1, products=("Smart rules", "Nope", "flowcode")), step(2), step(3)])
    out, _ = run(make_deps, [o])
    opp = out["opportunities"][0]
    assert opp.journey_steps[0].flowcode_products == ["Smart Rules", "Flowcodes®"]
    # every product a step uses is on the opportunity too (own list first)
    assert opp.flowcode_products == ["FlowHubs™", "FlowID", "Smart Rules", "Flowcodes®"]


def test_no_valid_products_drops(make_deps):
    # checked after pruning: a journey whose steps use products keeps those; an opportunity with no
    # steps on an unknown touchpoint and no valid product has nothing to sell
    out, _ = run(make_deps, [dopp(flowcode_products=["Bogus"], touchpoint="Somewhere else", journey_steps=[]),
                             dopp("Journey", flowcode_products=["Bogus"])])
    assert [o.title for o in out["opportunities"]] == ["Journey"]
    assert out["opportunities"][0].flowcode_products == ["Flowcodes®", "FlowHubs™", "Smart Rules",
                                                         "2-way CRM sync", "FlowID"]
    assert "journeys:dropped:1:no_valid_product" in out["errors"]


def test_unknown_signal_ids_filtered_not_dropped(make_deps):
    out, _ = run(make_deps, [dopp(signal_ids=["zzz", "s1"])])
    assert out["opportunities"][0].signal_ids == ["s1"]


def test_no_known_signal_drops(make_deps):
    out, _ = run(make_deps, [dopp(signal_ids=["zzz"])])
    assert out["opportunities"] == []
    assert "journeys:dropped:1:no_valid_signal" in out["errors"]


def test_undated_only_sources_dropped_not_crash(make_deps):
    out, _ = run(make_deps, [dopp(signal_ids=["u1"])], signals=[sig("s1"), sig("u1", d=None)],
                 errors=["earlier"])
    assert out["opportunities"] == []
    assert out["errors"][0] == "earlier"
    assert "journeys:dropped:1:no_current_source" in out["errors"]


def test_identify_rate_always_estimate(make_deps):
    out, _ = run(make_deps, [dopp(identify_rate=assume("rate", 0.3, CASE_URL, False))], cat=catalog())
    rate = out["opportunities"][0].est_monthly_flowids.assumptions[2]
    assert rate.source_url == CASE_URL and rate.is_estimate is True


def test_background_or_conflict_only_sources_dropped(make_deps):
    sigs = [sig("s1"), sig("b1", background=True), sig("c1", conflict=True, conflict_with=["s1"])]
    out, _ = run(make_deps, [dopp(signal_ids=["b1", "c1"]), dopp("Mixed", signal_ids=["b1", "s1"])],
                 signals=sigs)
    assert [o.title for o in out["opportunities"]] == ["Mixed"]
    assert "journeys:dropped:1:no_current_source" in out["errors"]


def test_units_and_reach_url_must_match_opp_signal(make_deps):
    o = dopp(signal_ids=["s1"],
             units_per_year=assume("units", 1000, "https://x.com/s2", False),  # s2 not on this opp
             reach=assume("reach", 0.5, "https://x.com/s1", False))
    out, _ = run(make_deps, [o], signals=[sig("s1"), sig("s2")])
    units, reach, _rate = out["opportunities"][0].est_monthly_flowids.assumptions
    assert units.source_url is None and units.is_estimate is True
    assert reach.source_url == "https://x.com/s1" and reach.is_estimate is False


def test_identify_rate_url_must_be_catalog_case(make_deps):
    good = dopp("Good", identify_rate=assume("rate", 0.3, CASE_URL, False))
    bad = dopp("Bad", identify_rate=assume("rate", 0.3, "https://x.com/s1", False))
    out, _ = run(make_deps, [good, bad], cat=catalog())
    rates = [o.est_monthly_flowids.assumptions[2] for o in out["opportunities"]]
    assert rates[0].source_url == CASE_URL and rates[0].is_estimate is True
    assert rates[1].source_url is None and rates[1].is_estimate is True


def test_identify_rate_url_without_catalog_is_estimate(make_deps):
    out, _ = run(make_deps, [dopp(identify_rate=assume("rate", 0.3, CASE_URL, False))], cat=None)
    rate = out["opportunities"][0].est_monthly_flowids.assumptions[2]
    assert rate.source_url is None and rate.is_estimate is True


def test_ranges_clamped(make_deps):
    o = dopp(units_per_year=assume("u", -5, None), reach=assume("r", 1.7), identify_rate=assume("i", -0.2),
             fit_score=99)
    out, _ = run(make_deps, [o])
    opp = out["opportunities"][0]
    u, r, i = opp.est_monthly_flowids.assumptions
    assert (u.value, r.value, i.value) == (0, 1, 0)
    assert opp.fit_score == 30


def test_model_error_returns_empty_with_error(make_deps):
    out, _ = run(make_deps, [], llm=FakeLLM({}), errors=["earlier"])
    assert out["opportunities"] == []
    assert out["errors"][0] == "earlier" and out["errors"][1].startswith("journeys: ")


def test_no_touchpoints_no_call(make_deps):
    llm = FakeLLM({})
    out, _ = run(make_deps, [], tps=[], llm=llm)
    assert out == {"opportunities": []}
    assert llm.calls == []


def test_no_multistep_journey_is_flagged(make_deps):
    out, _ = run(make_deps, [dopp(journey_steps=[step(1), step(2, "new-1")])], errors=["earlier"])
    assert len(out["opportunities"]) == 1
    assert out["errors"] == ["earlier", "journeys:no_multistep"]


def test_multistep_journey_not_flagged(make_deps):
    out, _ = run(make_deps, [dopp()])
    assert "journeys:no_multistep" not in out.get("errors", [])


def test_multistep_dropped_by_filters_is_flagged(make_deps):
    out, _ = run(make_deps, [dopp(signal_ids=["zzz"]), dopp(title="single", journey_steps=[step(1)])])
    assert "journeys:dropped:1:no_valid_signal" in out["errors"] and "journeys:no_multistep" in out["errors"]


def test_flowcode_knowledge_in_system_prefix(make_deps):
    _, llm = run(make_deps, [dopp()])
    system = llm.calls[0]["system"]
    assert "Flowcode product profiles" in system and "Channel" in system and "ShopperHub" in system
    assert "physical" in llm.calls[0]["user"]  # touchpoint lines carry channel_kind


# ------------------------------------------------- channel fit, variants, citations

DIGITAL = Touchpoint(id="tp-2", name="Owner email newsletter", lifecycle_stage="own", controlled_by="brand",
                     status="existing", can_place_code=True, signal_ids=["s1"], rationale="r", channel_kind="digital")
BOTH = Touchpoint(id="tp-3", name="CES booth and live stream", lifecycle_stage="discover", controlled_by="brand",
                  status="existing", can_place_code=True, signal_ids=["s1"], rationale="r", channel_kind="both")
ALL_TPS = TPS + [DIGITAL, BOTH]


def one_step(tp, products, opp_products=("FlowID",)):
    return dopp(flowcode_products=list(opp_products), journey_steps=[step(1, tp, products)])


def test_digital_step_without_link_gets_flowurls(make_deps):
    out, _ = run(make_deps, [one_step("tp-2", ("FlowID", "Smart Rules"))], tps=ALL_TPS)
    opp = out["opportunities"][0]
    assert opp.journey_steps[0].flowcode_products == ["FlowID", "Smart Rules", "FlowURLs™"]
    assert "FlowURLs™" in opp.flowcode_products
    assert "journeys:channel_fix:1" in out["errors"]


def test_digital_step_with_flowhub_destination_is_fine(make_deps):
    out, _ = run(make_deps, [one_step("tp-2", ("FlowHub", "FlowID"))], tps=ALL_TPS)
    assert out["opportunities"][0].journey_steps[0].flowcode_products == ["FlowHubs™", "FlowID"]
    assert not any("channel" in e for e in out.get("errors", []))


def test_physical_step_without_code_gets_flowcodes(make_deps):
    out, _ = run(make_deps, [one_step("tp-1", ("FlowHub",))], tps=ALL_TPS)
    assert out["opportunities"][0].journey_steps[0].flowcode_products == ["FlowHubs™", "Flowcodes®"]
    assert "journeys:channel_fix:1" in out["errors"]


def test_physical_step_with_gs1_is_fine(make_deps):
    out, _ = run(make_deps, [one_step("tp-1", ("GS1 Code Templates", "FlowID"))], tps=ALL_TPS)
    assert out["opportunities"][0].journey_steps[0].flowcode_products == ["GS1 Code Templates", "FlowID"]
    assert not any("channel" in e for e in out.get("errors", []))


def test_ambiguous_mismatch_is_logged_not_fixed(make_deps):
    out, _ = run(make_deps, [one_step("tp-1", ("FlowURLs", "FlowID")), one_step("tp-2", ("Flowcodes",))],
                 tps=ALL_TPS)
    a, b = out["opportunities"]
    assert a.journey_steps[0].flowcode_products == ["FlowURLs™", "FlowID"]
    assert b.journey_steps[0].flowcode_products == ["Flowcodes®"]
    assert "journeys:channel_violation:2" in out["errors"]
    assert not any(e.startswith("journeys:channel_fix") for e in out["errors"])


def test_both_step_needs_code_and_link(make_deps):
    out, _ = run(make_deps, [one_step("tp-3", ("FlowID",))], tps=ALL_TPS)
    assert out["opportunities"][0].journey_steps[0].flowcode_products == ["FlowID", "Flowcodes®", "FlowURLs™"]
    assert "journeys:channel_fix:1" in out["errors"]


def test_single_touchpoint_opportunity_checked_against_its_touchpoint(make_deps):
    o = dopp(touchpoint="Owner email newsletter", flowcode_products=["FlowID"], journey_steps=[])
    out, _ = run(make_deps, [o], tps=ALL_TPS)
    assert out["opportunities"][0].flowcode_products == ["FlowID", "FlowURLs™"]
    assert "journeys:channel_fix:1" in out["errors"]


def test_flowhub_variant_from_allowed_list_only(make_deps):
    good = dopp("Good", flowhub_variant="shopperhub")
    listed = dopp("Listed", flowcode_products=["Flowcodes", "ShopperHub", "FlowID"])
    bad = dopp("Bad", flowhub_variant="LawnHub")
    out, _ = run(make_deps, [good, listed, bad])
    g, l, b = out["opportunities"]
    assert g.flowhub_variants == ["ShopperHub"] and "FlowHubs™" in g.flowcode_products
    assert l.flowhub_variants == ["ShopperHub"] and l.flowcode_products[:2] == ["Flowcodes®", "FlowHubs™"]
    assert b.flowhub_variants == []
    assert "journeys:unknown_variant:1" in out["errors"]


def test_sentence_citations_validated(make_deps):
    o = dopp(signal_ids=["s1"], whats_happening_sentences=[
        CitedSentence(sentence="Navimow sells at Home Depot.", signal_ids=["s1"]),
        CitedSentence(sentence="It launched the X3.", signal_ids=["zzz", "s2"]),
        CitedSentence(sentence="Made-up claim.", signal_ids=["nope"])])
    out, _ = run(make_deps, [o], signals=[sig("s1"), sig("s2")])
    opp = out["opportunities"][0]
    assert [(c.sentence, c.signal_ids) for c in opp.whats_happening_cited] == [
        ("Navimow sells at Home Depot.", ["s1"]), ("It launched the X3.", ["s2"])]
    assert opp.whats_happening == "Navimow sells at Home Depot. It launched the X3."
    assert opp.signal_ids == ["s1", "s2"] and [s.url for s in opp.sources][-1] == "https://x.com/s2"
    assert "journeys:uncited_sentence:1" in out["errors"]


def test_no_cited_sentence_drops(make_deps):
    o = dopp(whats_happening_sentences=[CitedSentence(sentence="x", signal_ids=["nope"])])
    out, _ = run(make_deps, [o, dopp("Good")])
    assert [x.title for x in out["opportunities"]] == ["Good"]
    assert "journeys:dropped:1:no_cited_sentence" in out["errors"]


def test_flowcode_play_and_model_estimate_wording(make_deps):
    o = dopp(units_per_year=assume("units: ~50,000 packs (team estimate; no signal states volume)", 50000))
    out, llm = run(make_deps, [o])
    opp = out["opportunities"][0]
    assert opp.flowcode_play == "Shelf quiz code to box registration, one FlowID."
    assert opp.est_monthly_flowids.assumptions[0].name == "units: ~50,000 packs (model estimate; no signal states volume)"
    system = llm.calls[0]["system"]
    assert "model estimate" in system and "team estimate" not in system.lower()
    assert "ideas our team" not in system
    assert "whats_happening_sentences" in system and "flowcode_play" in system and "flowhub_variant" in system


def test_flowtag_is_a_flowcodes_form_factor_not_a_hub(make_deps):
    from flowscout.catalog.knowledge import ProductProfile
    hubs = ProductProfile(name="FlowHubs™", what_it_is="x", source_urls=["u"], variants=["Hub Builder"])
    codes = ProductProfile(name="Flowcodes®", what_it_is="x", source_urls=["u"], variants=["Flowtag"])
    cat = catalog().model_copy(update={"product_profiles": [hubs, codes]})
    o = dopp(flowcode_products=["Flowtag", "Flowpages", "Data Properties", "Flowlytics"],
             flowhub_variant="Hub Builder", journey_steps=[])
    out, _ = run(make_deps, [o], cat=cat)
    opp = out["opportunities"][0]
    assert opp.flowcode_products == ["Flowcodes®", "FlowHubs™", "FlowID"]
    assert opp.flowhub_variants == []
    assert "journeys:unknown_variant:1" in out["errors"]


# ------------------------------------------------------------------ weak-only sentences, product padding

def weak_sig(i, url):
    s = sig(i)
    s.source.url = url
    return s


def test_sentence_citing_only_weak_sources_is_dropped(make_deps):
    li = weak_sig("li", "https://www.linkedin.com/in/louis-hoffmann/")
    deal = weak_sig("deal", "https://www.dealspotr.com/promo-codes/navimow")
    o = dopp(signal_ids=["s1"], whats_happening_sentences=[
        CitedSentence(sentence="A Navimow manager posted about the launch.", signal_ids=["li", "deal"]),
        CitedSentence(sentence="Navimow sells at Home Depot.", signal_ids=["s1", "li"])])
    out, _ = run(make_deps, [o], signals=[sig("s1"), li, deal])
    opp = out["opportunities"][0]
    assert [(c.sentence, c.signal_ids) for c in opp.whats_happening_cited] == [
        ("Navimow sells at Home Depot.", ["s1", "li"])]  # weak alongside a stronger citation is fine
    assert opp.whats_happening == "Navimow sells at Home Depot."
    assert "journeys:weak_only_sentence:1" in out["errors"]


def test_opportunity_with_only_weak_only_sentences_drops(make_deps):
    li = weak_sig("li", "https://www.linkedin.com/in/louis-hoffmann/")
    o = dopp(signal_ids=["s1"], whats_happening_sentences=[
        CitedSentence(sentence="A manager posted.", signal_ids=["li"])])
    out, _ = run(make_deps, [o, dopp("Good")], signals=[sig("s1"), li])
    assert [x.title for x in out["opportunities"]] == ["Good"]
    assert "journeys:dropped:1:no_cited_sentence" in out["errors"]


def test_products_are_the_union_of_journey_steps_plus_flowid(make_deps):
    o = dopp(flowcode_products=["Flowcodes", "FlowHub", "Workspaces + Enterprise Governance", "API / Dev Portal",
                                "Smart Rules"],
             journey_steps=[step(1, products=("Flowcodes", "FlowHub")),
                            step(2, "new-1", ("FlowHub", "2-way CRM sync"))])
    out, _ = run(make_deps, [o])
    opp = out["opportunities"][0]
    # own order first for the products steps use, then the rest of the steps', then FlowID (steps capture data)
    assert opp.flowcode_products == ["Flowcodes®", "FlowHubs™", "2-way CRM sync", "FlowID"]
    assert "journeys:unused_product:3" in out["errors"]


def test_no_flowid_when_no_step_captures_data(make_deps):
    steps = [JourneyStep(order=1, touchpoint_id="tp-1", action="a", flowcode_products=["Flowcodes"],
                         data_captured=[])]
    out, _ = run(make_deps, [dopp(flowcode_products=["Flowcodes", "FlowID"], journey_steps=steps,
                                  why_flowcode="Shoppers connect at the shelf.")])
    assert out["opportunities"][0].flowcode_products == ["Flowcodes®"]
    assert "journeys:unused_product:1" in out["errors"]


def test_flowhub_variant_dropped_when_no_step_uses_a_hub(make_deps):
    steps = [step(1, products=("Flowcodes",)), step(2, "new-1", ("Flowcodes", "Smart Rules"))]
    out, _ = run(make_deps, [dopp(flowhub_variant="ShopperHub", flowcode_products=["Flowcodes", "FlowHub"],
                                  journey_steps=steps)])
    opp = out["opportunities"][0]
    assert "FlowHubs™" not in opp.flowcode_products and opp.flowhub_variants == []


def test_single_touchpoint_products_kept(make_deps):
    o = dopp(flowcode_products=["Flowcodes", "FlowHub", "Smart Rules"], journey_steps=[])
    out, _ = run(make_deps, [o])
    assert out["opportunities"][0].flowcode_products == ["Flowcodes®", "FlowHubs™", "Smart Rules"]
    assert not any("unused_product" in e for e in out.get("errors", []))


def test_flowcode_play_line_renders_the_pruned_list(make_deps):
    from flowscout.render.markdown import play_text
    o = dopp(flowcode_products=["Flowcodes", "FlowHub", "Workspaces + Enterprise Governance"],
             journey_steps=[step(1, products=("Flowcodes", "FlowHub"))])
    opp = run(make_deps, [o])[0]["opportunities"][0]
    assert play_text(opp) == "Shelf quiz code to box registration, one FlowID. (Flowcodes®, FlowHubs™, FlowID)"


# ------------------------------------------------------------------ fix round 1: products named in why_flowcode

LIVE_OPP2_WHY = (
    "Entrants and nominees tap a FlowURL in social posts to enter; the FlowID captures email, owner or prospect "
    "status, model owned and who referred them. Smart Rules show owners a share-and-refer flow and prospects a "
    "yard-fit quiz. Entries sync two ways to the CRM, extending the first-party data strategy Navimow already "
    "pursues, and Audience Builder turns referred prospects into retargeting segments with offline-to-online "
    "attribution for each campaign.")


def test_products_named_in_why_flowcode_are_kept(make_deps):
    digital = Touchpoint(id="tp-2", name="Social posts", lifecycle_stage="discover", controlled_by="brand",
                         status="existing", can_place_code=True, signal_ids=["s1"], rationale="r",
                         channel_kind="digital")
    o = dopp(why_flowcode=LIVE_OPP2_WHY, touchpoint="Social posts",
             flowcode_products=["FlowURLs", "FlowHubs", "FlowID", "Smart Rules", "Audience Builder",
                                "2-way CRM sync", "Workspaces + Enterprise Governance"],
             journey_steps=[step(1, "tp-2", ("FlowURLs", "FlowHubs", "FlowID", "Smart Rules"))])
    out, _ = run(make_deps, [o], tps=TPS + [digital])
    assert out["opportunities"][0].flowcode_products == [
        "FlowURLs™", "FlowHubs™", "FlowID", "Smart Rules", "Audience Builder", "2-way CRM sync"]
    assert "journeys:unused_product:1" in out["errors"]  # Workspaces: in no step and not in the pitch


def test_named_products_detector():
    from flowscout.catalog.build import _product_aliases
    from flowscout.nodes.journeys import named_products
    aliases = _product_aliases()
    assert named_products(LIVE_OPP2_WHY, aliases) == [
        "FlowURLs™", "FlowID", "Smart Rules", "2-way CRM sync", "Audience Builder"]
    text = ("Why Flowcode fits: Workspaces give per-club attribution; the Conversion Pixel measures revenue; "
            "2-way CRM sync and GS1 codes on the box.")
    assert named_products(text, aliases) == [
        "Workspaces + Enterprise Governance", "Conversion Pixel / Shopify Revenue Pixel", "2-way CRM sync",
        "GS1 Code Templates"]  # the company name "Flowcode" is not the Flowcodes® product


def test_step_prompt_asks_for_every_product_used(make_deps):
    _, llm = run(make_deps, [dopp()])
    assert "every Flowcode product the step uses" in llm.calls[0]["system"]
