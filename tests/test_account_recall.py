"""Review round 2: recall fixes for rep-kit prose grounding and contact title/org checks."""
import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.models import Company, Contact, Opportunity, Signal, Source
from flowscout.nodes.account_intel import AccountDraft, account_intel
from flowscout.nodes.rep_kit import RepKitSet, rep_kit
from tests.fakes import FakeLLM
from tests.test_account import cd, sig
from tests.test_rep_kit import kit
from tests.test_render import make_opp

TODAY = date(2026, 11, 23)
CO = Company(input="Navimow", name="Navimow", domain="navimow.com", parent="Segway", segment="x")
DANA = Contact(name="Dana Lee", title="Marketing Director", org="Navimow", buying_role="marketing",
               signal_ids=["s"], last_seen=date(2026, 10, 1))


def kit_run(drafts, contacts=(DANA,), signals=(), opps=None):
    llm = FakeLLM(parse_responses={"RepKitSet": [RepKitSet(kits=drafts)]})
    deps = Deps(llm=llm, conn=None, cache=PageCache("/nonexistent"), catalog=None, segment=None)
    return rep_kit({"company": CO, "opportunities": opps or [make_opp(1, "new")], "contacts": list(contacts),
                    "signals": list(signals), "errors": []}, deps=deps)


def body(text, **kw):
    return kit("opp-1", contact_name="Dana Lee", email_body=text, campaigns_named=[], **kw)


def vsig(sid, quote):
    return Signal(id=sid, claim="c", channel="retail", touchpoint="x", controlled_by="brand", confidence="high",
                  source=Source(url="https://news.example/a", date=date(2026, 10, 1), quote=quote,
                                verified_via="fetched", title="Page"))


def test_names_from_verified_signal_quotes_and_the_retail_calendar_are_grounded():
    s = vsig("retail-0", "Cyber Week Specials run on Amazon for Navimow owners.")
    out = kit_run([body("Hi Dana, your Cyber Week Specials could carry a code.")], signals=[s])
    assert len(out["rep_kits"]) == 1
    out = kit_run([body("Hi Dana, your Black Friday and Prime Day promos could reuse one code.")])
    assert len(out["rep_kits"]) == 1  # retail-calendar names need no signal
    out = kit_run([body("Hi Dana, your Cyber Week Specials could carry a code.")])  # no signal behind it
    assert "repkit:ungrounded:opp-1:name:Cyber Week Specials" in out["errors"]


def test_first_name_after_a_sentence_starter_is_fine_but_an_invented_name_is_not():
    out = kit_run([body("Hi Dana, short note. Ask Dana which display could pilot this.")])
    assert len(out["rep_kits"]) == 1
    out = kit_run([body("Hi Dana, short note. Ask Mark Lee which display could pilot this.")])
    assert "repkit:ungrounded:opp-1:name:Mark Lee" in out["errors"]
    out = kit_run([body("Hi Dana, short note. Thanks Mark Lee for the intro.")])
    assert "repkit:ungrounded:opp-1:name:Mark Lee" in out["errors"]


def test_a_capitalized_phrase_is_not_one_name_across_acronyms_or_numbers():
    o = make_opp(1, "new")
    o.whats_happening = "The H5 Pro was shown at IFA 2026."
    out = kit_run([body("Hi Dana, the H5 Pro IFA 2026 video could carry a code.")], opps=[o])
    assert len(out["rep_kits"]) == 1


# ---- contacts

def run_contacts(tmp_path, signals, contacts, page=None, company=CO):
    cache = PageCache(tmp_path / "c")
    for s in signals:
        if page is not None:
            cache.put(s.source.url, 200, page, datetime.now(timezone.utc))
    llm = FakeLLM(parse_responses={"AccountDraft": [AccountDraft(campaigns=[], contacts=contacts, partners=[])]})
    deps = Deps(llm=llm, conn=None, cache=cache, catalog=None, segment=None, offline=True)
    return account_intel({"company": company, "signals": signals}, deps=deps, today=TODAY)


def page_sig(url="https://news.example/leaders", quote="Jane Doe leads marketing at Navimow."):
    return sig("people-0", "people", url, quote, date(2026, 10, 1))


def test_title_on_the_line_after_the_name_on_a_leadership_page(tmp_path):
    page = "Leadership\nJane Doe\nVP Marketing\nJohn Smith\nCEO\n"
    out = run_contacts(tmp_path, [sig("people-0", "people", "https://news.example/l",
                                      "Jane Doe and John Smith lead Navimow.", date(2026, 10, 1))],
                       [cd("Jane Doe", "VP Marketing", ["people-0"]),
                        cd("John Smith", "CEO", ["people-0"], role="executive"),
                        cd("John Smith", "VP Marketing", ["people-0"])], page=page)
    assert {(c.name, c.title) for c in out["contacts"]} == {("Jane Doe", "VP Marketing"), ("John Smith", "CEO")}


def test_org_accepted_on_the_companys_own_domain(tmp_path):
    q = "Jane Doe, Marketing Director, said hi."
    own = page_sig("https://www.navimow.com/leadership", q)
    out = run_contacts(tmp_path, [own], [cd("Jane Doe", "Marketing Director", ["people-0"])])
    assert [c.name for c in out["contacts"]] == ["Jane Doe"]
    other = page_sig("https://news.example/x", q)
    out = run_contacts(tmp_path, [other], [cd("Jane Doe", "Marketing Director", ["people-0"])])
    assert out["contacts"] == []


def test_org_accepted_within_300_characters_of_the_name_in_page_text(tmp_path):
    s = page_sig(quote="Jane Doe, Marketing Director, said hi.")
    near = "Jane Doe, Marketing Director, said hi. " + "x" * 150 + " Navimow"
    far = "Jane Doe, Marketing Director, said hi. " + "x" * 400 + " Navimow"
    ok = run_contacts(tmp_path, [s], [cd("Jane Doe", "Marketing Director", ["people-0"])], page=near)
    assert [c.name for c in ok["contacts"]] == ["Jane Doe"]
    no = run_contacts(tmp_path, [s], [cd("Jane Doe", "Marketing Director", ["people-0"])], page=far)
    assert no["contacts"] == []


# ---- the reviewer's probe, against the stored Navimow run

DB = Path(__file__).resolve().parent.parent / "data" / "flowscout.db"
PROBE = {
    "opp-1": ["Hi Dana, I saw Navimow sells through Home Depot and Lowe's. A display Flowcode could let shoppers "
              "take the Which Navimow fits your yard quiz.",
              "Ask Dana which Home Depot display program could pilot this. Smart Rules personalize by model.",
              "Your Prime Day sale on Amazon and Black Friday promos could reuse the same code."],
    "opp-4": ["Hi Dana, the H5 Pro IFA 2026 video links to z.navimow.com. We could swap in a FlowURL on PR "
              "Newswire releases and YouTube videos."],
    "opp-2": ["Hi Dana, after Equip Expo and GaLaBau your team collects badge lists. A 60-day pilot with "
              "API-minted Flowcodes could help.", "The Terranox PM1400 shown at Equip Expo could use a mailer to dealers."],
}


@pytest.mark.skipif(not DB.exists(), reason="stored Navimow run not available")
def test_reviewer_probe_on_the_stored_navimow_run():
    row = sqlite3.connect(DB).execute(
        "select run_json from runs where run_id='navimow-20261123T051933-2e7f'").fetchone()
    if row is None:
        pytest.skip("run not stored")
    d = json.loads(row[0])
    opps = sorted((Opportunity(**o) for o in d["opportunities"]), key=lambda o: o.rank)
    signals = [Signal(**s) for s in d["signals"]]
    dana = DANA.model_copy(update={"name": "Dana Smith"})
    drafts = []
    for o in opps[:3]:
        text = PROBE.get(o.id, ["Hi Dana, a short note."])
        drafts.append(kit(o.id, contact_name="Dana Smith", email_body=text[0], talk_track=text[1:2] + ["b", "c"][: 3],
                          campaigns_named=[], products_named=[]))
    out = kit_run(drafts, contacts=[dana], signals=signals, opps=opps)
    misses = [e for e in out.get("errors", []) if e.startswith("repkit:ungrounded")]
    assert misses == []
