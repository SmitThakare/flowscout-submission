"""Stage B: one email per top-3 idea, to that idea's owner (or the role), labelled "Draft for review", <= 110 words:
subject tied to the company's current dated activity; line 1 the sourced activity with its date; line 2 the gap as a
question; line 3 the Flowcode play + one real precedent with its result and link (or "no direct precedent"); the ask is
one small pilot (1-2 dealers or one placement) with one metric. No unsourced claims, contradictory dates, internal
pricing, hype or generic meeting ask. A model draft that breaks a rule is replaced by the grounded template (same
rules) and the reason is logged."""
from datetime import date

import pytest

from flowscout.models import CitedSentence, Owner, Precedent, RosterPerson, Signal, Source
from tests.test_rep_kit import CONTACTS, kit, opps, run

SRC = Source(url="https://navimow.com/blogs/newsroom/a", date=date(2026, 9, 1), quote="q", verified_via="fetched")
CLAUDIA = RosterPerson(name="Claudia M***", title="Director of Sales, Distributor & Dealer Channel", provider="apollo",
                       confidence="likely")
GOOD = ("Hi Claudia, on Sep 1, 2026 Navimow showed the X3 at GaLaBau. Which X3 dealers heard the most "
        "interest? Flowcodes® on the counter card open a FlowHub. Would you pilot it with 1-2 dealers and track one "
        "number: opt-ins per store, and start by the end of January?")


def rich_opps():
    o = opps()
    for x in o:
        x.title = f"Dealer counter card for the X3 ({x.id})"
        x.whats_happening_cited = [CitedSentence(sentence=f"Navimow showed the X3 at GaLaBau {x.id}.",
                                                 signal_ids=["s"])]
        x.whats_happening = x.whats_happening_cited[0].sentence
        x.sources = [SRC]
        x.why_flowcode = "Dealers can't see who asked. A code fixes that."
        x.flowcode_play = "Put a Flowcode on the dealer counter card that opens a FlowHub with a notify-me."
        x.owner = Owner(role="Dealer / channel sales director or channel marketing", idea_type="dealer_retail",
                        person=CLAUDIA, reason="dealer retail idea")
    o[1].owner = Owner(role="Events / brand marketing", idea_type="events", reason="role only")
    o[0].precedent = Precedent(brand="Waterpik", industry="CPG", result="76% registration",
                               source_url="https://www.flowcode.com/customers/waterpik")
    return o


def _k(out, oid):
    return next(k for k in out["rep_kits"] if k.opportunity_id == oid)


def test_one_email_per_top_three_idea_to_its_owner_or_role():
    o = rich_opps()
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=GOOD)], o=o)
    assert [k.opportunity_id for k in out["rep_kits"]] == [o[0].id, o[1].id, o[2].id]
    k0, k1 = _k(out, o[0].id), _k(out, o[1].id)
    assert k0.source == "model" and len(k0.emails) == 1
    e = k0.emails[0]
    assert (e.audience, e.to_name, e.confidence) == ("owner", "Claudia M***", "likely")
    assert k0.email_body == e.body and k0.email_subject == e.subject
    assert k1.emails[0].to_name is None and k1.emails[0].to_title == "Events / brand marketing"  # role only
    assert k1.emails[0].body.startswith("Hello,")


def test_template_follows_the_structure():
    o = rich_opps()
    out, _, _ = run([], o=o)
    e = _k(out, o[0].id).emails[0]
    lines = [x for x in e.body.split("\n\n") if x]
    assert lines[0] == "Hi Claudia,"
    assert "Navimow showed the X3 at GaLaBau" in lines[1] and "Sep 1, 2026" in lines[1]  # sourced, dated activity
    assert lines[2].endswith("?")  # the gap as a question
    assert "Waterpik" in lines[3] and "76% registration" in lines[3]
    assert "https://www.flowcode.com/customers/waterpik" in e.body
    assert "one or two dealers" in lines[4] and "January" in lines[4] and lines[4].endswith("?")
    assert len(e.body.split("Case study:")[0].split()) <= 110
    assert not any(w in e.body.lower() for w in ("20-minute", "quick call", "book a call"))
    assert "X3" in e.subject or "GaLaBau" in e.subject


def test_template_without_a_precedent_says_so():
    o = rich_opps()
    out, _, _ = run([], o=o)
    assert "no direct Flowcode precedent" in _k(out, o[2].id).emails[0].body


def test_template_ask_and_gap_follow_the_idea_type():
    o = rich_opps()
    out, _, _ = run([], o=o)
    body = _k(out, o[1].id).emails[0].body  # events idea
    assert "one placement" in body and "next event" in body


@pytest.mark.parametrize("body,reason", [
    (GOOD.replace("Would you pilot it with 1-2 dealers and track one number: opt-ins per store, and start by the end of January?",
                  "Could we book a 20-minute call?"), "generic_ask"),
    (GOOD.replace("Would you pilot it", "Worth a quick call to pilot it"), "generic_ask"),
    (GOOD.replace("on Sep 1, 2026 Navimow showed the X3 at GaLaBau",
                  "Navimow showed the X3 at GaLaBau; the evidence gives no publication date (Sep 1, 2026)"),
     "contradictory_date"),
    (GOOD.replace("Which X3 dealers heard the most interest?", "Dealers can't see interest.")
     .replace("Would you pilot it with 1-2 dealers and track one number: opt-ins per store, and start by the end of January?",
              "We propose a pilot with 1-2 dealers."), "no_question"),
    (GOOD.replace("pilot it", "use it"), "no_pilot"),
])
def test_a_model_draft_that_breaks_a_rule_becomes_the_template(body, reason):
    o = rich_opps()
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=body)], o=o)
    assert _k(out, o[0].id).source == "template"
    assert f"repkit:rule:{o[0].id}:{reason}" in out["errors"]


def test_an_over_long_draft_is_rejected_not_cut_mid_ask():
    o = rich_opps()
    long_body = GOOD.replace("Flowcodes® on the counter card open a FlowHub.",
                             "Flowcodes® on the counter card open a FlowHub. " + "The dealer sees more. " * 30)
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=long_body)], o=o)
    assert f"repkit:rule:{o[0].id}:too_long" in out["errors"] and _k(out, o[0].id).source == "template"


def test_hall_booth_or_stand_details_must_be_on_a_verified_page():
    o = rich_opps()
    body = GOOD.replace("at GaLaBau", "at GaLaBau, Hall 7 stand 7-312")
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=body)], o=o)
    assert f"repkit:rule:{o[0].id}:location_not_on_page" in out["errors"]
    o = rich_opps()
    o[0].whats_happening += " Navimow exhibited in Hall 7, stand 7-312."
    o[0].sources = [SRC.model_copy(update={"quote": "Navimow exhibited in Hall 7, stand 7-312."})]
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=body)], o=o)
    assert _k(out, o[0].id).source == "model"


def test_the_template_skips_an_activity_sentence_with_a_hall_detail_not_on_the_page():
    o = rich_opps()
    o[0].whats_happening_cited = [
        CitedSentence(sentence="Navimow showed five lineups from booth #9615A in the North Hall.", signal_ids=["s"]),
        CitedSentence(sentence="Navimow showed the X3 at CES 2026.", signal_ids=["s"])]
    out, _, _ = run([], o=o)
    body = _k(out, o[0].id).emails[0].body
    assert "9615A" not in body and "North Hall" not in body and "Navimow showed the X3 at CES 2026" in body


def test_internal_pricing_in_a_draft_is_rejected():
    o = rich_opps()
    o[0].whats_happening += " Enterprise is $144K a year."  # even if it got into the idea text
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=GOOD + " Enterprise is $144K a year.")],
                    o=o)
    assert f"repkit:rule:{o[0].id}:pricing" in out["errors"]


def test_a_date_from_the_ideas_own_sources_is_not_an_invented_number():
    o = rich_opps()
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=GOOD.replace("Sep 1", "Sep 01"))], o=o)
    assert _k(out, o[0].id).source == "model"


def test_the_activity_date_is_the_official_announcement_and_an_undated_sentence_gets_none():
    o = rich_opps()
    o[0].whats_happening_cited[0].signal_ids = ["s", "t"]
    wire = SRC.model_copy(update={"url": "https://www.prnewswire.co.uk/news-releases/x"})
    signals = [Signal(id="s", claim="c", channel="events", touchpoint="t", controlled_by="brand", confidence="high",
                      source=wire),
               Signal(id="t", claim="c", channel="events", touchpoint="t", controlled_by="media", confidence="high",
                      source=SRC.model_copy(update={"url": "https://fairsonline.org/x", "date": date(2026, 9, 10)}))]
    out, _, _ = run([], o=o, signals=signals)
    assert "Sep 1, 2026" in _k(out, o[0].id).emails[0].body and "Sep 10" not in _k(out, o[0].id).emails[0].body
    o = rich_opps()
    o[0].whats_happening_cited[0].sentence = "Navimow published booth videos; the evidence gives no publication date."
    out, _, _ = run([], o=o)
    body = _k(out, o[0].id).emails[0].body
    assert "no publication date." in body and "Sep 1, 2026" not in body


def test_without_an_official_source_the_newest_cited_date_dates_the_activity():
    """An older trade article can predate the event it is cited for (an FCC note before Equip Expo)."""
    o = rich_opps()
    o[0].whats_happening_cited[0].signal_ids = ["a", "b"]
    trade = Source(url="https://www.vacubots.com/x", date=date(2026, 11, 1), quote="q", verified_via="fetched")
    signals = [Signal(id="a", claim="c", channel="events", touchpoint="t", controlled_by="media", confidence="high",
                      source=trade.model_copy(update={"date": date(2026, 9, 11)})),
               Signal(id="b", claim="c", channel="events", touchpoint="t", controlled_by="media", confidence="high",
                      source=trade)]
    out, _, _ = run([], o=o, signals=signals)
    assert "Nov 1, 2026" in _k(out, o[0].id).emails[0].body


def test_template_subject_doesnt_repeat_the_campaign_words():
    from flowscout.models import Campaign
    from flowscout.nodes.rep_kit import _subject
    o = rich_opps()[0]
    o.title = "Terranox PM1400 pro waitlist: booth Flowcodes at the next Equip Expo"
    c = Campaign(id="c", name="GaLaBau 2026 Terranox PM1400 unveiling", kind="event", signal_ids=[])
    assert _subject(o, c) == "GaLaBau 2026 Terranox PM1400 unveiling: a pilot idea"


def test_template_subjects_stay_short():
    o = rich_opps()
    o[0].title = ("Terranox demo-request codes at Navimow's next commercial trade show, following the GaLaBau 2026 "
                  "showroom and the Fleet Management preview for municipal teams")
    out, _, _ = run([], o=o)
    s = _k(out, o[0].id).emails[0].subject
    assert len(s) <= 80 and s.startswith("Terranox demo-request codes")


def test_a_possessive_of_known_names_is_not_an_unknown_name():
    o = rich_opps()
    o[0].whats_happening = "Navimow filmed testimonials at Sea Island Golf Club."
    body = GOOD.replace("Navimow showed the X3 at GaLaBau", "the Sea Island Golf Club's video went live")
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=body)], o=o)
    assert _k(out, o[0].id).source == "model"


def test_the_template_skips_the_proposed_touchpoint_disclaimer():
    o = rich_opps()
    o[0].why_flowcode = "This is a proposed touchpoint, not something Navimow does today. Buyers can't reach a dealer."
    out, _, _ = run([], o=o)
    assert "proposed touchpoint" not in _k(out, o[0].id).emails[0].body


def test_runs_without_owners_fall_back_to_the_economic_buyer():
    from flowscout.models import CommitteeRole
    o = rich_opps()
    for x in o:
        x.owner = None
        x.buying_committee = [CommitteeRole(role="economic_buyer", title="Head of EU Marketing", person="Jane Doe",
                                            person_title="Marketing Director", confidence="verified", verified=True)]
    out, _, _ = run([], o=o)
    assert _k(out, o[0].id).emails[0].to_name == "Jane Doe"


def test_the_page_shows_one_owner_email_labelled_draft_for_review(tmp_path):
    from flowscout.models import EmailVariant, Objection, RepKit
    from tests.test_account_page import account_run, page

    run_ = account_run()
    run_.roster = [CLAUDIA]  # the owner comes from the roster, not from account_intel's contacts
    top = sorted(run_.opportunities, key=lambda o: o.rank)[0]
    e = EmailVariant(audience="owner", to_name="Claudia M***", to_title="Director of Sales", confidence="likely",
                     subject="Dealer counter card", body="Hi Claudia, owner email.")
    run_.rep_kits = [RepKit(opportunity_id=top.id, contact_name="Claudia M***", email_subject=e.subject,
                            email_body=e.body, talk_track=["a", "b", "c"],
                            objections=[Objection(objection="o", answer="a")] * 2, pilot="p", emails=[e])]
    html = page(tmp_path, run_)
    assert "Draft for review" in html and "Hi Claudia, owner email." in html
    assert "Claudia M., Director of Sales" in html and "Champion email" not in html


def test_the_prompt_gives_the_owner_dated_activity_precedent_and_the_rules():
    o = rich_opps()
    signals = [Signal(id="s", claim="c", channel="events", touchpoint="t", controlled_by="brand",
                      confidence="high", source=SRC)]
    from flowscout.cache import PageCache
    from flowscout.deps import Deps
    from flowscout.nodes.rep_kit import RepKitSet, rep_kit
    from tests.fakes import FakeLLM
    llm = FakeLLM(parse_responses={"RepKitSet": [RepKitSet(kits=[])]})
    rep_kit({"opportunities": o, "contacts": CONTACTS, "campaigns": [], "signals": signals},
            Deps(llm=llm, conn=None, cache=PageCache("/nonexistent"), catalog=None, segment=None))
    user, system = llm.calls[0]["user"], llm.calls[0]["system"]
    assert "Claudia M*** (Director of Sales, Distributor & Dealer Channel, likely)" in user
    assert "Events / brand marketing (role only)" in user
    assert "2026-09-01" in user and "Waterpik | 76% registration" in user and "one or two dealers" in user
    for rule in ("110 words", "Paragraph 1", "question", "natural time", "no direct precedent", "meeting"):
        assert rule in system


# ---- final owner spec (Nov 29): <= 110 words; a real Flowcode case study with a number and a link (or say none);
# the ask is one pilot, one metric and one date; a draft that fails is rewritten once by the model, then templated

def _cases():
    from flowscout.catalog.build import Case
    return [Case(brand="Ad Council", industry="Media", touchpoints=["event"], results=[],
                 source_url="https://www.flowcode.com/case-study/ad-council"),
            Case(brand="Pittsburgh Penguins", industry="Sports & Ent", touchpoints=["in-arena activations"],
                 results=["Over 3,200 scans from in-arena fans", "88% in-arena conversion rate"],
                 source_url="https://www.flowcode.com/case-study/pittsburgh-penguins"),
            Case(brand="Athletic Retailer", industry="Retail & CPG", touchpoints=["in-store", "short links"],
                 results=["76K+ Customer Connections: Generated over the course of the summer campaign"],
                 source_url="https://www.flowcode.com/case-study/athletic-retailer")]


def test_an_idea_without_a_precedent_gets_the_closest_case_study_with_a_number_and_a_link():
    from flowscout.nodes.rep_kit import pick_case
    o = rich_opps()[2]
    o.precedent = None
    o.owner = Owner(role="Events / brand marketing", idea_type="events")
    o.title, o.touchpoint = "TOP 14 matchday Flowcodes for rugby fans", "TOP 14 matchday signage and fan content"
    brand, result, url = pick_case(o, _cases())
    assert brand == "Pittsburgh Penguins" and any(ch.isdigit() for ch in result) and url.endswith("pittsburgh-penguins")
    o.title, o.touchpoint = "Dealer showroom display code", "Authorized dealer showrooms and in-store displays"
    o.owner = Owner(role="Dealer", idea_type="dealer_retail")
    assert pick_case(o, _cases())[0] == "Athletic Retailer"
    assert pick_case(o, [c for c in _cases() if not c.results]) is None  # no number: say there is none


def test_the_ask_needs_a_date_and_the_template_gives_one_within_110_words():
    from flowscout.nodes.rep_kit import MAX_BODY_WORDS, _rule_misses
    assert MAX_BODY_WORDS == 110
    assert "no_date" in _rule_misses("s", "Can you see it? Would you pilot it on one link and track sign-ups?")
    assert "no_date" not in _rule_misses("s", "Can you see it? Would you pilot it on one link, track sign-ups and "
                                              "start by the end of January?")
    o = rich_opps()
    out, _, _ = run([], o=o)
    for k in out["rep_kits"]:
        body = k.emails[0].body.split("Case study:")[0]
        assert len(body.split()) <= 110 and "no_date" not in _rule_misses(k.emails[0].subject, body)


def test_a_failing_draft_is_rewritten_once_with_the_reason_before_the_template():
    from flowscout.cache import PageCache
    from flowscout.deps import Deps
    from flowscout.nodes.rep_kit import RepKitSet, rep_kit
    from tests.fakes import FakeLLM
    o = rich_opps()
    bad = kit(o[0].id, contact_name="Claudia M***", email_body=GOOD.replace(", and start by the end of January", ""))
    good = kit(o[0].id, contact_name="Claudia M***", email_body=GOOD)
    llm = FakeLLM(parse_responses={"RepKitSet": [RepKitSet(kits=[bad]), RepKitSet(kits=[good])]})
    from tests.test_rep_kit import CAMPAIGNS
    out = rep_kit({"opportunities": o, "contacts": CONTACTS, "campaigns": CAMPAIGNS, "errors": []},
                  Deps(llm=llm, conn=None, cache=PageCache("/nonexistent"), catalog=None, segment=None))
    assert len(llm.calls) == 2 and "previous draft failed" in llm.calls[1]["user"]
    assert _k(out, o[0].id).source == "model" and _k(out, o[0].id).emails[0].body.startswith("Hi Claudia")


def test_a_live_page_never_dates_the_activity_line_and_a_dated_claim_goes_first():
    from flowscout.nodes.rep_kit import _activity
    live = Source(url="https://navimow.com/products/x4", date=date(2026, 11, 29), quote="q", verified_via="fetched",
                  date_basis="live_page")
    dated = Source(url="https://www.engadget.com/x4", date=date(2026, 1, 6), quote="q", verified_via="fetched")
    sig = lambda i, s: Signal(id=i, claim="c", channel="c", touchpoint="t", controlled_by="brand",  # noqa: E731
                              confidence="high", source=s)
    o = rich_opps()[0]
    o.whats_happening_cited = [CitedSentence(sentence="The X4 page lists late-December shipping.", signal_ids=["l"]),
                               CitedSentence(sentence="X4 pre-orders opened on January 16.", signal_ids=["d"])]
    o.sources = [live, dated]
    acts = _activity(o, {"l": sig("l", live), "d": sig("d", dated)}, "navimow.com")
    assert acts[0] == ("X4 pre-orders opened on January 16.", date(2026, 1, 6))
    assert acts[1] == ("The X4 page lists late-December shipping.", None)


def test_one_question_before_the_ask():
    from flowscout.nodes.rep_kit import _rule_misses
    three = ("Navimow signed the deal. Can you tell who fans are? Which surfaces do you control? Would you pilot it "
             "on one placement, track one number and start by the end of January?")
    assert "extra_questions" in _rule_misses("s", three)
    assert "extra_questions" not in _rule_misses("s", GOOD)


def test_a_case_result_reads_as_part_of_the_sentence():
    from flowscout.nodes.rep_kit import _result_phrase
    assert _result_phrase("Over 3,200 scans from in-arena fans") == "over 3,200 scans from in-arena fans"
    assert _result_phrase("76K+ Customer Connections") == "76K+ Customer Connections"
    assert _result_phrase("NFL Shop generated $25,000") == "NFL Shop generated $25,000"


# ---- final owner spec (Nov 29, last step): the gap question names something from the idea

def test_a_generic_gap_question_is_rejected_and_an_idea_specific_one_passes():
    from flowscout.nodes.rep_kit import GAP_QUESTIONS, gap_miss
    o = rich_opps()[0]
    o.title = "TOP 14 Navimow Pitch Ranking: matchday Flowcodes to a French garden-match hub"
    o.touchpoint = "TOP 14 rugby official supplier and Navimow Pitch Ranking"
    generic = f"Hi Ryan, Navimow signed the TOP 14 deal. {GAP_QUESTIONS['events']} Would you pilot it?"
    specific = ("Hi Ryan, Navimow signed the TOP 14 deal. Which TOP 14 surfaces does Navimow control this season? "
                "Would you pilot it?")
    assert gap_miss(o, generic) and not gap_miss(o, specific)


def test_the_prompt_asks_for_an_idea_specific_gap_question():
    from flowscout.nodes.rep_kit import SYSTEM
    assert "specific to this idea" in SYSTEM and "which TOP 14 surfaces does Navimow control this season?" in SYSTEM


def test_a_case_study_result_label_is_not_an_ungrounded_name():
    from flowscout.cache import PageCache
    from flowscout.catalog.build import Case
    from flowscout.deps import Deps
    from flowscout.nodes.rep_kit import RepKitSet, rep_kit
    from tests.fakes import FakeLLM
    from tests.test_rep_kit import CAMPAIGNS
    o = rich_opps()
    o[0].precedent = None
    from flowscout.catalog.build import load_catalog
    cat = load_catalog().model_copy(update={"cases": [Case(
        brand="Athletic Retailer", industry="Retail & CPG", touchpoints=["in-store"],
        results=["76K+ Customer Connections: over the summer"],
        source_url="https://www.flowcode.com/case-study/athletic-retailer")]})
    body = GOOD.replace("Flowcodes® on the counter card open a FlowHub.",
                        "Flowcodes® on the counter card open a FlowHub. Athletic Retailer saw 76K+ Customer "
                        "Connections with Flowcode.").replace("Which X3 dealers heard the most interest?",
                                                              "Which X3 dealers heard the most interest?")
    good = kit(o[0].id, contact_name="Claudia M***", email_body=body, precedents_named=["Athletic Retailer"])
    llm = FakeLLM(parse_responses={"RepKitSet": [RepKitSet(kits=[good])]})
    out = rep_kit({"opportunities": o, "contacts": CONTACTS, "campaigns": CAMPAIGNS, "errors": []},
                  Deps(llm=llm, conn=None, cache=PageCache("/nonexistent"), catalog=cat, segment=None))
    assert _k(out, o[0].id).source == "model", out.get("errors")


# ---- owner, Dec 1: emails read like a person wrote them (plain words, a natural time, a soft ask)

def test_a_soft_human_ask_with_a_natural_time_passes_the_rules():
    from flowscout.nodes.rep_kit import _rule_misses
    human = ("Hi Claudia,\n\nI saw Seacoast matches i Series models to each lawn. That's the conversation a buyer needs."
             "\n\nA Flowcode display could run the same match as a quick quiz. Which Seacoast showroom display could "
             "carry it? Would Seacoast and one other dealer try it this spring?")
    assert _rule_misses("Seacoast's yard-matching, on the showroom floor", human) == []
    assert "no_date" in _rule_misses("s", "Which X3 dealers heard the most interest? Would you try it?")
    assert "no_pilot" in _rule_misses("s", "Which X3 dealers heard the most interest? Would you use it this spring?")


def test_emails_carry_no_trademark_symbols():
    o = rich_opps()
    body = GOOD.replace("Flowcodes® on the counter card open a FlowHub.",
                        "Flowcodes® on the counter card open a FlowHubs™ page.")
    out, _, _ = run([kit(o[0].id, contact_name="Claudia M***", email_body=body)], o=o)
    for k in out["rep_kits"]:
        e = k.emails[0]
        assert not any(ch in e.subject + e.body for ch in "®™") and k.email_body == e.body


def test_the_prompt_asks_for_a_human_email():
    from flowscout.nodes.rep_kit import SYSTEM
    for rule in ("written the way", "plain words", "no ™ or ®", "never open with a full date", "Paragraph 3"):
        assert rule in SYSTEM


def test_template_asks_softly_with_a_month():
    from flowscout.nodes.rep_kit import pilot_ask
    assert pilot_ask("dealer_retail", date(2026, 12, 1)) == \
        "Would you and one or two dealers try it, starting in January?"
    assert "track one number" not in pilot_ask("events", date(2026, 12, 1))


def test_paragraph_breaks_survive_cleaning_and_a_flat_body_is_split():
    from flowscout.nodes.rep_kit import _body, paragraphs
    kept = _body("Hi Ryan,\n\nCongrats on the TOP 14 deal.  It can't show who has a garden.\n\nA code could help."
                 "\n\nWhich surfaces do you control? Would you try it this season?")
    assert kept.split("\n\n") == ["Hi Ryan,", "Congrats on the TOP 14 deal. It can't show who has a garden.",
                                  "A code could help.", "Which surfaces do you control? Would you try it this season?"]
    flat = ("Hi Ryan, Congrats on the TOP 14 deal. What it can't show yet is who has a garden. A code on signage could "
            "open a short page. The Penguins drew over 3,200 scans. Which surfaces do you control this season? "
            "Would you try one placement, starting in January?")
    assert paragraphs(flat).split("\n\n") == [
        "Hi Ryan,", "Congrats on the TOP 14 deal. What it can't show yet is who has a garden.",
        "A code on signage could open a short page. The Penguins drew over 3,200 scans.",
        "Which surfaces do you control this season? Would you try one placement, starting in January?"]
    assert paragraphs(kept) == kept
