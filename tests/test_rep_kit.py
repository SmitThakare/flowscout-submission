"""rep_kit node (top 3 opportunities, grounded) plus the people-channel plan and budget."""
from datetime import date

from flowscout.cache import PageCache
from flowscout.config import MAX_SEARCHES
from flowscout.deps import Deps
from flowscout.models import Campaign, Contact
from flowscout.nodes.plan_queries import CHANNELS, MAX_PLAN_QUERIES, cap_plan
from flowscout.nodes.research import _fallback_plan
from flowscout.nodes.rep_kit import ObjectionDraft, RepKitDraft, RepKitSet, rep_kit
from tests.fakes import FakeLLM
from tests.test_render import make_opp

CONTACTS = [
    Contact(name="Jane Doe", title="Marketing Director", org="Navimow", buying_role="marketing",
            signal_ids=["s"], last_seen=date(2026, 10, 1)),
    Contact(name="John Roe", title="Head of Channel", org="Navimow", buying_role="channel_retail",
            signal_ids=["s"], last_seen=date(2024, 1, 1), stale=True),
]
CAMPAIGNS = [Campaign(id="camp-1", name="Black Friday 2026 sale", kind="sale", signal_ids=["s"])]


def opps(n=4):
    out = [make_opp(i, "new") for i in range(1, n + 1)]
    for o in out:
        o.flowcode_products = ["Flowcodes®", "FlowHubs™"]
    return out


def kit(oid, **kw):
    base = dict(opportunity_id=oid, contact_name="Jane Doe", email_subject="X3 shelf idea",
                email_body="Hi Jane, a short note about the Navimow shelf idea. Can you see who scans the shelf "
                           "today? Would you pilot it on one placement, track one number: sign-ups, and start in January?",
                talk_track=["a", "b", "c"], objections=[ObjectionDraft(objection="o1", answer="a1"),
                                                         ObjectionDraft(objection="o2", answer="a2")],
                pilot="Pilot one store set.", campaigns_named=["Black Friday 2026 sale"],
                products_named=["Flowcodes®"], precedents_named=[])
    base.update(kw)
    return RepKitDraft(**base)


def run(drafts, contacts=CONTACTS, o=None, signals=None):
    llm = FakeLLM(parse_responses={"RepKitSet": [RepKitSet(kits=drafts)]})
    deps = Deps(llm=llm, conn=None, cache=PageCache("/nonexistent"), catalog=None, segment=None)
    o = o or opps()
    state = {"opportunities": o, "contacts": contacts, "campaigns": CAMPAIGNS, "errors": ["earlier"]}
    if signals is not None:
        state["signals"] = signals
    out = rep_kit(state, deps=deps)
    return out, llm, o


def test_one_strong_medium_call_for_top_three():
    o = opps()
    out, llm, _ = run([kit(x.id) for x in o], o=o)
    assert len(llm.calls) == 1 and llm.calls[0]["model"] == "claude-opus-5-5" and llm.calls[0]["effort"] == "medium"
    assert [k.opportunity_id for k in out["rep_kits"]] == [o[0].id, o[1].id, o[2].id]  # the 4th is not kitted
    assert o[3].id not in llm.calls[0]["user"] or "Title 4" not in llm.calls[0]["user"]


def test_stale_contacts_never_reach_the_prompt_or_a_kit():
    out, llm, _ = run([kit("opp-1", contact_name="John Roe", email_body="Hi there, a short note.")])
    assert "John Roe" not in llm.calls[0]["user"]
    k = out["rep_kits"][0]  # not a visible contact: dropped, logged
    assert k.contact_name != "John Roe" and all("John Roe" not in e.body for e in k.emails)
    assert "repkit:ungrounded:opp-1:contact" in out["errors"]


def test_unknown_campaign_product_or_precedent_rejects_the_kit():
    for what, bad in [("campaign", dict(campaigns_named=["Fake Summer Fest"])),
                      ("product", dict(products_named=["FlowMagic"])),
                      ("precedent", dict(precedents_named=["Acme Rockets"]))]:
        out, _, _ = run([kit("opp-1", **bad)])
        assert out["rep_kits"][0].source == "template"  # A3: the grounded template replaces it
        assert f"repkit:ungrounded:opp-1:{what}" in out["errors"]


def test_hype_words_stripped_and_contact_data_removed_and_body_capped():
    body = ("We will revolutionize your shelf and unlock a game-changer, leveraging synergy that is seamless. "
            "Write to me at rep@flowcode.com or +1 555 123 4567. " + "word " * 200)
    out, _, _ = run([kit("opp-1", email_body=body, talk_track=["Unlock reach", "b", "c", "d"])])
    k = out["rep_kits"][0]
    text = " ".join([k.email_body, *k.talk_track]).lower()
    for w in ["revolutioniz", "unlock", "game-changer", "leverag", "synerg", "seamless"]:
        assert w not in text
    assert "@" not in k.email_body and "555" not in k.email_body
    assert len(k.email_body.split()) <= 110 and len(k.talk_track) == 3


def test_failure_leaves_rep_kits_empty_but_contacts_still_linked():
    deps = Deps(llm=FakeLLM(), conn=None, cache=PageCache("/nonexistent"), catalog=None, segment=None)
    out = rep_kit({"opportunities": opps(1), "contacts": CONTACTS, "errors": []}, deps=deps)
    assert [k.source for k in out["rep_kits"]] == ["template"] and out["errors"][0].startswith("rep_kit: ")
    assert [c.opportunity_ids for c in out["contacts"]] == [["opp-1"], []]  # stale John is never linked


def test_no_opportunities_means_no_call():
    llm = FakeLLM()
    deps = Deps(llm=llm, conn=None, cache=PageCache("/nonexistent"), catalog=None, segment=None)
    assert rep_kit({"opportunities": [], "contacts": CONTACTS}, deps=deps)["rep_kits"] == [] and llm.calls == []


def test_kit_uses_linked_contact_when_model_names_none():
    out, _, _ = run([kit("opp-1", contact_name=None)])
    assert out["rep_kits"][0].contact_name == "Jane Doe"


# ---- people channel and budget

def test_people_channel_budget_and_cap():
    assert "people" in CHANNELS and MAX_SEARCHES == 23 and MAX_PLAN_QUERIES == 18
    plan = cap_plan([("people", [f"q{i}" for i in range(8)]), ("retail", ["a", "b", "c"])])
    assert len(plan["people"]) == 5 and len(plan["retail"]) == 2


def test_fallback_plan_includes_people_queries_from_channels_md():
    from flowscout.models import Company
    plan = _fallback_plan(Company(input="Navimow", name="Navimow", domain="navimow.com", parent=None, segment="x"))
    assert 1 <= len(plan["people"]) <= 5 and all("Navimow" in q for q in plan["people"])
    assert sum(len(q) for q in plan.values()) <= MAX_PLAN_QUERIES
