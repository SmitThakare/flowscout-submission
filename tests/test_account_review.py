"""Review round 1: name/title proximity, org and region checks, campaign date cues, render-time status."""
from datetime import date

from flowscout.account import refresh_campaigns
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.models import Campaign, Company
from flowscout.nodes.account_intel import (AccountDraft, CampaignDraft, ContactDraft, PartnerDraft,
                                           account_intel)
from tests.fakes import FakeLLM
from tests.test_account import cd, sig

TODAY = date(2026, 11, 23)
CO = Company(input="Navimow", name="Navimow", domain=None, parent="Segway", segment="x")


def node(tmp_path, signals, contacts=(), campaigns=(), partners=()):
    llm = FakeLLM(parse_responses={"AccountDraft": [AccountDraft(
        campaigns=list(campaigns), contacts=list(contacts), partners=list(partners))]})
    deps = Deps(llm=llm, conn=None, cache=PageCache(tmp_path / "c"), catalog=None, segment=None, offline=True)
    return account_intel({"company": CO, "signals": signals}, deps=deps, today=TODAY)


def psig(quote, sid="people-0", d=date(2026, 10, 1)):
    return sig(sid, "people", "https://news.example/pr", quote, d)


def test_title_must_sit_in_the_same_sentence_as_the_name(tmp_path):
    s = psig("Jane Roe, VP Marketing, said launch. John Smith, CEO, added support at Navimow.")
    out = node(tmp_path, [s], [cd("Jane Roe", "VP Marketing", ["people-0"]),
                               cd("John Smith", "VP Marketing", ["people-0"]),
                               cd("John Smith", "CEO", ["people-0"], role="executive")])
    assert {(c.name, c.title) for c in out["contacts"]} == {("Jane Roe", "VP Marketing"), ("John Smith", "CEO")}
    assert "account_intel:contact_dropped:1" in out["errors"]


def test_title_far_from_name_drops_the_contact(tmp_path):
    s = psig("Jane Doe spoke at the Navimow event on Tuesday. " + "The crowd was large. " * 8
             + "Marketing Director is an open role at Navimow.")
    out = node(tmp_path, [s], [cd("Jane Doe", "Marketing Director", ["people-0"])])
    assert out["contacts"] == [] and "account_intel:contact_dropped:1" in out["errors"]


def test_org_must_be_company_parent_or_partner_and_in_the_text(tmp_path):
    s = psig("Jane Doe, Marketing Director at Navimow, said hi. Pat Lee, CMO at Acme Corp, agreed.")
    out = node(tmp_path, [s], [cd("Jane Doe", "Marketing Director", ["people-0"], org="Navimow"),
                               cd("Pat Lee", "CMO", ["people-0"], org="Acme Corp"),  # not company/parent/partner
                               cd("Jane Doe", "Marketing Director", ["people-0"], org="Segway")])  # not in the text
    assert [c.name for c in out["contacts"]] == ["Jane Doe"] and out["contacts"][0].org == "Navimow"
    assert "account_intel:contact_dropped:2" in out["errors"]


def test_region_kept_only_when_stated_near_the_name(tmp_path):
    s = psig("Jane Doe, Marketing Director for North America at Navimow, said hi. Pat Lee, CMO at Navimow, agreed.")
    out = node(tmp_path, [s], [cd("Jane Doe", "Marketing Director", ["people-0"], region="North America"),
                               cd("Pat Lee", "CMO", ["people-0"], region="Europe", role="executive")])
    assert {c.name: c.region for c in out["contacts"]} == {"Jane Doe": "North America", "Pat Lee": None}


def test_middle_initial_is_the_same_person(tmp_path):
    s = psig("Jane A. Doe, Marketing Director at Navimow, said hi. Jane Doe, Marketing Director, agreed.")
    out = node(tmp_path, [s], [cd("Jane A. Doe", "Marketing Director", ["people-0"]),
                               cd("Jane Doe", "Marketing Director", ["people-0"])])
    assert [c.name for c in out["contacts"]] == ["Jane A. Doe"]


def test_iso_dates_survive_contact_data_stripping(tmp_path):
    s = psig("Jane Doe, Marketing Director at Navimow, said hi.")
    out = node(tmp_path, [s], [cd("Jane Doe", "Marketing Director", ["people-0"],
                                  relevance="Updated 2026-11-23 for the 2026 launch. Call 555 123 4567.")])
    assert out["contacts"][0].relevance == "Updated 2026-11-23 for the 2026 launch."


def csig(quote, d=date(2026, 3, 1), claim="c"):
    return sig("press-0", "press", "https://news.example/a", quote, d, claim=claim)


def cdraft(kind="launch", start=None, end=None, name="Spring line"):
    return CampaignDraft(name=name, kind=kind, start=start, end=end, channels=[], signal_ids=["press-0"])


def test_publish_date_supports_start_only_and_only_for_launch_or_event(tmp_path):
    s = csig("Navimow announced the Spring line.")
    out = node(tmp_path, [s], campaigns=[cdraft("launch", date(2026, 3, 1), date(2026, 3, 1)),
                                         cdraft("sale", date(2026, 3, 1), None, "Spring sale")])
    launch, sale = out["campaigns"]
    assert launch.start == date(2026, 3, 1) and launch.end is None  # the article date is never an end date
    assert sale.start is None and sale.end is None


def test_stated_dates_need_a_start_or_end_cue_in_the_same_sentence(tmp_path):
    s = csig("The Spring sale runs March 10, 2026 through March 20, 2026. Press day was March 5, 2026.", d=None)
    out = node(tmp_path, [s], campaigns=[
        cdraft("sale", date(2026, 3, 10), date(2026, 3, 20), "Spring sale"),
        cdraft("sale", date(2026, 3, 20), date(2026, 3, 10), "Other"),  # swapped: the cues say otherwise
        cdraft("sale", date(2026, 3, 5), None, "Gala"),  # a date with no cue and no campaign name
    ])
    a, b, c = out["campaigns"]
    assert (a.start, a.end) == (date(2026, 3, 10), date(2026, 3, 20))
    assert (b.start, b.end) == (None, None) and c.start is None


def test_campaign_and_partner_text_has_contact_data_stripped(tmp_path):
    s = csig("Agency Co built it.")
    out = node(tmp_path, [s], campaigns=[cdraft(name="Spring line. Email a@b.com")],
               partners=[PartnerDraft(name="Agency Co", role="agency",
                                      what_they_did="Built the booth. Call 555 123 4567.", signal_ids=["press-0"])])
    assert out["campaigns"][0].name == "Spring line."
    assert out["partners"][0].what_they_did == "Built the booth."


def test_status_and_pitch_window_are_recomputed_from_today():
    c = Campaign(id="camp-1", name="Sale", kind="sale", start=date(2026, 12, 1), end=date(2026, 12, 5),
                 signal_ids=["s"], status="recent", pitch_window="stale cache")
    (fresh,) = refresh_campaigns([c], TODAY)
    assert fresh.status == "upcoming" and fresh.pitch_window == "Pitch now — starts 2026-12-01"
    (later,) = refresh_campaigns([c], date(2027, 6, 1))
    assert later.status == "past" and later.pitch_window == ""
