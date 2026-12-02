"""Account-plan helpers (campaign status, pitch window, contact staleness, opportunity->contact linking) and
the account_intel node."""
from datetime import date

import pytest

from flowscout.account import (campaign_status, contact_is_stale, link_contacts, pitch_window,
                               role_for_opportunity, visible_contacts)
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.models import Campaign, Company, Contact, Signal, Source
from flowscout.nodes.account_intel import (AccountDraft, CampaignDraft, ContactDraft, PartnerDraft,
                                           account_intel)
from tests.fakes import FakeLLM
from tests.test_render import make_opp

TODAY = date(2026, 11, 23)
CO = Company(input="Navimow", name="Navimow", domain=None, parent=None, segment="x")


def camp(name="Spring sale", kind="sale", start=None, end=None, cid="camp-1"):
    return Campaign(id=cid, name=name, kind=kind, start=start, end=end, signal_ids=["s"])


@pytest.mark.parametrize("c,expected", [
    (camp(start=date(2026, 12, 1), end=date(2026, 12, 5)), "upcoming"),
    (camp(start=date(2026, 11, 20), end=date(2026, 11, 30)), "live"),
    (camp(start=date(2026, 11, 23), end=date(2026, 11, 23)), "live"),
    (camp(start=date(2026, 9, 1), end=date(2026, 9, 30)), "recent"),  # ended 54 days ago
    (camp(start=date(2026, 5, 1), end=date(2026, 8, 25)), "recent"),  # ended 90 days ago
    (camp(start=date(2026, 5, 1), end=date(2026, 8, 24)), "past"),  # ended 91 days ago
    (camp(start=date(2026, 10, 1)), "unknown"),  # start only: end not stated
    (camp(start=date(2025, 10, 1)), "unknown"),
    (camp(end=date(2026, 12, 1)), "live"),
    (camp(), "unknown"),
    (camp(kind="always_on"), "live"),
])
def test_campaign_status(c, expected):
    assert campaign_status(c, TODAY) == expected


def test_pitch_window_upcoming_is_pitch_now():
    c = camp(start=date(2026, 12, 1), end=date(2026, 12, 5))
    assert pitch_window(c, [c], TODAY) == "Pitch now — starts 2026-12-01"


def test_pitch_window_seasonal_plans_60_days_before_next_start():
    prior = camp("Black Friday 2025", start=date(2025, 11, 28), end=date(2025, 12, 1), cid="c0")
    this = camp("Black Friday 2026", start=date(2026, 11, 20), end=date(2026, 11, 30), cid="c1")
    # this year's run is live: the next occurrence is projected from the latest start (a year on), minus 60 days
    w = pitch_window(this, [prior, this], TODAY)
    assert w == "Live now — pitch for the follow-up"
    ended = camp("Black Friday 2026", start=date(2026, 11, 20), end=date(2026, 11, 30), cid="c1")
    assert pitch_window(ended, [prior, ended], date(2026, 12, 15)) == (
        "Next edition expected around November 2027 (estimate) — pitch by 2027-09-21")
    plain_a = camp("Garden Fest", "community", date(2025, 5, 1), date(2025, 5, 3), "a")
    plain_b = camp("Garden Fest", "community", date(2026, 5, 1), date(2026, 5, 3), "b")
    assert pitch_window(plain_b, [plain_a, plain_b], TODAY) == (
        "Next edition expected around May 2027 (estimate) — plan by 2027-03-02")


def test_pitch_window_one_off_has_none():
    c = camp("Only sale", start=date(2026, 9, 1), end=date(2026, 9, 5))
    assert pitch_window(c, [c], TODAY) == ""


def test_contact_staleness_hides_old_and_undated():
    assert contact_is_stale(None, TODAY) is True
    assert contact_is_stale(date(2024, 11, 23), TODAY) is False  # 24 months
    assert contact_is_stale(date(2025, 5, 1), TODAY) is False  # 18 months: still shown
    assert contact_is_stale(date(2024, 11, 1), TODAY) is True
    assert contact_is_stale(date(2026, 11, 1), TODAY) is False


def _contact(name, role, last=date(2026, 10, 1), stale=False, ids=("s1",)):
    return Contact(name=name, title="t", org="Navimow", buying_role=role, signal_ids=list(ids),
                   last_seen=last, stale=stale)


def test_visible_contacts_drops_stale():
    cs = [_contact("A B", "marketing"), _contact("C D", "marketing", stale=True)]
    assert [c.name for c in visible_contacts(cs)] == ["A B"]


@pytest.mark.parametrize("touchpoint,controlled,title,role", [
    ("Home Depot shelf display", "retailer", "Shelf quiz", "channel_retail"),
    ("Event sponsorship", "partner", "UFL sponsorship activation", "partnerships"),
    ("Owner app registration", "brand", "Owner CRM registration journey", "ecommerce_crm"),
    ("Product box", "brand", "Box-top QR", "marketing"),
])
def test_role_for_opportunity(touchpoint, controlled, title, role):
    o = make_opp(1, "new")
    o.touchpoint, o.controlled_by, o.title = touchpoint, controlled, title
    assert role_for_opportunity(o) == role


def test_link_picks_best_fit_non_stale_contact_and_never_a_stale_one():
    o = make_opp(1, "new")
    o.touchpoint, o.controlled_by, o.title = "Home Depot shelf", "retailer", "Shelf quiz"
    contacts = [_contact("Old Retail", "channel_retail", stale=True, last=date(2024, 1, 1)),
                _contact("New Retail", "channel_retail", last=date(2026, 9, 1)),
                _contact("Fresh Retail", "channel_retail", last=date(2026, 10, 15)),
                _contact("Mark Eting", "marketing")]
    linked = {c.name: c.opportunity_ids for c in link_contacts(contacts, [o])}
    assert linked == {"Old Retail": [], "New Retail": [], "Fresh Retail": [o.id], "Mark Eting": []}


def test_link_falls_back_to_marketing_when_role_missing():
    o = make_opp(1, "new")
    o.touchpoint, o.controlled_by, o.title = "Home Depot shelf", "retailer", "Shelf quiz"
    linked = link_contacts([_contact("Mark Eting", "marketing"), _contact("Agent", "agency")], [o])
    assert [c.opportunity_ids for c in linked] == [[o.id], []]  # agencies are never an opportunity's contact


# ---- account_intel node

def sig(sid, channel, url, quote, d, claim="c", via="fetched"):
    return Signal(id=sid, claim=claim, channel=channel, touchpoint="x", controlled_by="brand", confidence="high",
                  source=Source(url=url, date=d, quote=quote, verified_via=via))


SIGNALS = [
    sig("people-0", "people", "https://news.example/pr", "Jane Doe, Marketing Director at Navimow, said the X3 "
        "launches at Home Depot.", date(2026, 10, 1)),
    sig("people-1", "people", "https://www.linkedin.com/in/janedoe", "Jane Doe Marketing Director Navimow. "
        "Pat Weak, Brand Manager at Navimow.", date(2026, 10, 2)),
    sig("people-2", "people", "https://news.example/old", "John Roe, Head of Channel at Navimow, spoke.",
        date(2024, 1, 1)),
    sig("press-0", "press", "https://news.example/bf", "The Black Friday sale runs November 20, 2026 through "
        "November 30, 2026 at Home Depot.", date(2026, 11, 1)),
    sig("case-0", "case_studies", "https://agency.example/navimow", "Agency Co built the Navimow booth; Sam Lee, "
        "Account Director at Agency Co, led the project.", date(2026, 9, 1)),
    sig("page-0", "people", "https://navimow.example/leadership", "Our leadership team.", date(2026, 10, 5)),
]


def cd(name, title, ids, role="marketing", region=None, relevance="", org="Navimow"):
    return ContactDraft(name=name, title=title, org=org, region=region, focus="", buying_role=role,
                        signal_ids=ids, relevance=relevance)


def draft():
    return AccountDraft(
        campaigns=[
            CampaignDraft(name="Black Friday 2026 sale", kind="sale", start=date(2026, 11, 20),
                          end=date(2026, 11, 30), channels=["retail"], signal_ids=["press-0"]),
            CampaignDraft(name="Holiday push", kind="launch", start=date(2026, 12, 25), end=None, channels=[],
                          signal_ids=["press-0"]),
            CampaignDraft(name="Ghost campaign", kind="event", start=None, end=None, channels=[],
                          signal_ids=["nope-9"]),
        ],
        contacts=[
            cd("Jane Doe", "Marketing Director", ["people-0", "people-1"],
               relevance="Owns the X3 launch. Reach her at jane@navimow.com or +1 (555) 123-4567."),
            cd("jane  DOE", "marketing director", ["people-0"], region="North America"),  # duplicate, merged
            cd("Mark Ghost", "CMO", ["people-0"]),  # name not in any cited quote
            cd("Jane Doe", "Chief Executive", ["people-0"]),  # title not in the quote or page
            cd("Pat Weak", "Brand Manager", ["people-1"]),  # only a personal profile
            cd("John Roe", "Head of Channel", ["people-2"], role="channel_retail"),  # stale
            cd("Sam Lee", "Account Director", ["case-0"], role="agency", org="Agency Co"),
        ],
        partners=[PartnerDraft(name="Agency Co", role="agency", what_they_did="Built the Navimow booth",
                               signal_ids=["case-0"]),
                  PartnerDraft(name="Nobody", role="media", what_they_did="x", signal_ids=["zzz"])])


def deps(tmp_path, llm):
    return Deps(llm=llm, conn=None, cache=PageCache(tmp_path / "c"), catalog=None, segment=None, offline=True)


def run_node(tmp_path, d=None, signals=SIGNALS):
    llm = FakeLLM(parse_responses={"AccountDraft": [d or draft()]})
    return account_intel({"company": CO, "signals": signals, "errors": ["earlier"]}, deps=deps(tmp_path, llm),
                         today=TODAY), llm


def test_campaigns_dates_from_cited_text_status_and_ids(tmp_path):
    out, llm = run_node(tmp_path)
    cs = {c.name: c for c in out["campaigns"]}
    assert set(cs) == {"Black Friday 2026 sale", "Holiday push"}  # unknown signal id: dropped
    bf = cs["Black Friday 2026 sale"]
    assert (bf.start, bf.end, bf.status, bf.id) == (date(2026, 11, 20), date(2026, 11, 30), "live", "camp-1")
    hp = cs["Holiday push"]
    assert hp.start is None and hp.status == "unknown"  # 2026-12-25 is in no cited text: never invented
    assert llm.calls[0]["model"] == "claude-haiku-5-5" and llm.calls[0]["schema"] == "AccountDraft"
    assert "account_intel:campaign_date_dropped:1" in out["errors"]
    assert "account_intel:campaign_dropped:1" in out["errors"]
    assert out["errors"][0] == "earlier"


def test_contacts_verified_deduped_and_stripped(tmp_path):
    out, _ = run_node(tmp_path)
    by = {c.name: c for c in out["contacts"]}
    assert set(by) == {"Jane Doe", "John Roe", "Sam Lee"}
    jane = by["Jane Doe"]
    assert jane.signal_ids == ["people-0", "people-1"] and jane.region is None  # region not in the quote: dropped
    assert jane.last_seen == date(2026, 10, 2) and jane.stale is False
    assert "@" not in jane.relevance and "555" not in jane.relevance
    assert "account_intel:contact_dropped:3" in out["errors"]  # Mark Ghost, wrong title, personal profile only


def test_stale_contacts_flagged_kept_and_logged(tmp_path):
    out, _ = run_node(tmp_path)
    john = next(c for c in out["contacts"] if c.name == "John Roe")
    assert john.stale is True and john.last_seen == date(2024, 1, 1)
    assert "account_intel:contact_stale:1" in out["errors"]
    assert [c.name for c in visible_contacts(out["contacts"])] == ["Jane Doe", "Sam Lee"]


def test_undated_contact_is_stale(tmp_path):
    s = sig("people-9", "people", "https://news.example/u", "Ann Undated, Marketing Director at Navimow, spoke.", None)
    d = AccountDraft(campaigns=[], partners=[], contacts=[cd("Ann Undated", "Marketing Director", ["people-9"])])
    out, _ = run_node(tmp_path, d, [s])
    assert out["contacts"][0].stale is True and out["contacts"][0].last_seen is None


def test_title_may_come_from_cached_page_text(tmp_path):
    from datetime import datetime, timezone
    s = sig("people-8", "people", "https://news.example/p", "Lee Page leads partnerships at Navimow.",
            date(2026, 10, 1))
    cache = PageCache(tmp_path / "c")
    cache.put(s.source.url, 200, "Lee Page, Director of Partnerships, Navimow", datetime.now(timezone.utc))
    d = AccountDraft(campaigns=[], partners=[], contacts=[
        cd("Lee Page", "Director of Partnerships", ["people-8"], role="partnerships")])
    llm = FakeLLM(parse_responses={"AccountDraft": [d]})
    out = account_intel({"company": CO, "signals": [s]}, deps=Deps(llm=llm, conn=None, cache=cache, catalog=None, segment=None,
                                                    offline=True), today=TODAY)
    assert [c.name for c in out["contacts"]] == ["Lee Page"]


def test_agency_contact_linked_to_partner_both_ways(tmp_path):
    out, _ = run_node(tmp_path)
    (partner,) = out["partners"]
    assert partner.name == "Agency Co" and partner.alternate_entry is True and partner.contact_names == ["Sam Lee"]
    sam = next(c for c in out["contacts"] if c.name == "Sam Lee")
    assert sam.buying_role == "agency" and sam.partner == "Agency Co"
    assert "account_intel:partner_dropped:1" in out["errors"]


def test_no_signals_means_no_call(tmp_path):
    llm = FakeLLM()
    out = account_intel({"signals": []}, deps=deps(tmp_path, llm), today=TODAY)
    assert out == {"campaigns": [], "contacts": [], "partners": []} and llm.calls == []
