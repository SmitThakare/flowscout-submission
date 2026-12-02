"""Live-run fix 5: people extraction per named person, contact mining across all channels, campaign date
ranges and partial dates, recurring pitch windows."""
from datetime import date

import pytest

from flowscout.account import find_date_ranges, looks_like_person_with_title, pitch_window
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.models import Campaign, Company
from flowscout.nodes.account_intel import AccountDraft, account_intel
from tests.fakes import FakeLLM
from tests.test_account import cd, sig
from tests.test_account_review import cdraft, csig, node

TODAY = date(2026, 11, 23)
CO = Company(input="Navimow", name="Navimow", domain=None, parent="Segway", segment="x")


# ---- 2. contact mining across channels

@pytest.mark.parametrize("quote,found", [
    ("Segway said George Ren, CEO of Segway Navimow, will visit.", True),
    ("CEO George Ren said the robot ships in May.", True),
    ("Jane Doe is Head of Marketing at Navimow.", True),
    ("Navimow's North America GM said the X3 ships in May.", False),  # no name
    ("The Navimow X3 launches at Home Depot in March.", False),
])
def test_person_with_title_heuristic(quote, found):
    assert looks_like_person_with_title(quote) is found


GEORGE = "The X3 ships in May, said George Ren, CEO of Segway Navimow, in an interview."


def test_launch_channel_signal_with_a_named_ceo_yields_a_contact(tmp_path):
    s = sig("launches-0", "launches", "https://www.techradar.com/ceo", GEORGE, date(2026, 10, 1))
    out = node(tmp_path, [s], [cd("George Ren", "CEO", ["launches-0"], role="executive", org="Segway Navimow")])
    assert [(c.name, c.title) for c in out["contacts"]] == [("George Ren", "CEO")]


def test_prompt_lists_contact_candidates_from_every_channel(tmp_path):
    s = sig("launches-0", "launches", "https://www.techradar.com/ceo", GEORGE, date(2026, 10, 1))
    plain = sig("launches-1", "launches", "https://www.techradar.com/x3", "The X3 ships in May.", date(2026, 10, 1))
    llm = FakeLLM(parse_responses={"AccountDraft": [AccountDraft(campaigns=[], contacts=[], partners=[])]})
    d = Deps(llm=llm, conn=None, cache=PageCache(tmp_path / "c"), catalog=None, segment=None, offline=True)
    account_intel({"company": CO, "signals": [s, plain]}, deps=d, today=TODAY)
    tail = llm.calls[0]["user"].split("Contact candidates")[1]
    assert "launches-0" in tail and "launches-1" not in tail


# ---- 3. campaign dates

SRC = date(2026, 10, 1)


@pytest.mark.parametrize("text,ref,expected", [
    ("CES runs Jan 6–9 in Las Vegas.", SRC, [(date(2027, 1, 6), date(2027, 1, 9))]),
    ("CES runs January 6-9, 2026 in Las Vegas.", SRC, [(date(2026, 1, 6), date(2026, 1, 9))]),
    ("Equip Expo is Oct 20-23 in Louisville.", date(2026, 3, 1), [(date(2026, 10, 20), date(2026, 10, 23))]),
    ("IFA is held September 4 to 8, 2026.", SRC, [(date(2026, 9, 4), date(2026, 9, 8))]),
    ("The sale runs June 23 through July 8.", date(2026, 5, 20), [(date(2026, 6, 23), date(2026, 7, 8))]),
    ("Dec 28 - Jan 3 holiday window", date(2026, 11, 1), [(date(2026, 12, 28), date(2027, 1, 3))]),
])
def test_find_date_ranges(text, ref, expected):
    assert [(r.start, r.end) for r in find_date_ranges(text, ref, TODAY)] == expected


def test_undated_source_takes_the_run_year_only_within_six_months():
    near = find_date_ranges("Equip Expo is Oct 20-23.", None, TODAY)
    assert [(r.start, r.end) for r in near] == [(date(2026, 10, 20), date(2026, 10, 23))]
    assert find_date_ranges("CES is Jan 6-9.", None, TODAY) == []  # run-year January is 10 months back


@pytest.mark.parametrize("quote,d,s,e", [
    ("CES runs Jan 6–9 in Las Vegas.", date(2026, 10, 1), date(2027, 1, 6), date(2027, 1, 9)),
    ("CES runs January 6-9, 2026 in Las Vegas.", date(2026, 1, 2), date(2026, 1, 6), date(2026, 1, 9)),
    ("Equip Expo: Oct 20-23 in Louisville.", date(2026, 3, 1), date(2026, 10, 20), date(2026, 10, 23)),
    ("IFA is September 4 to 8, 2026 in Berlin.", date(2026, 3, 1), date(2026, 9, 4), date(2026, 9, 8)),
    ("The sale runs June 23 through July 8.", date(2026, 5, 20), date(2026, 6, 23), date(2026, 7, 8)),
])
def test_campaign_node_keeps_partial_and_range_dates(tmp_path, quote, d, s, e):
    out = node(tmp_path, [csig(quote, d=d)], campaigns=[cdraft("event", s, e, "CES")])
    assert (out["campaigns"][0].start, out["campaigns"][0].end) == (s, e)


def test_campaign_node_derives_dates_the_model_left_empty_when_the_segment_names_it(tmp_path):
    out = node(tmp_path, [csig("Equip Expo 2026 takes place Oct 20-23 in Louisville.", d=date(2026, 3, 1))],
               campaigns=[cdraft("event", None, None, "Equip Expo")])
    assert (out["campaigns"][0].start, out["campaigns"][0].end) == (date(2026, 10, 20), date(2026, 10, 23))


def test_range_dates_not_in_the_text_are_still_dropped(tmp_path):
    out = node(tmp_path, [csig("CES runs Jan 6–9 in Las Vegas.", d=date(2026, 10, 1))],
               campaigns=[cdraft("event", date(2027, 1, 7), date(2027, 1, 9), "CES")])
    assert out["campaigns"][0].start is None


# ---- 4. pitch windows

def camp(name, kind="event", start=None, end=None):
    return Campaign(id="camp-1", name=name, kind=kind, start=start, end=end, signal_ids=["s"])


def pw(c, today=TODAY):
    return pitch_window(c, [c], today)


def test_recurring_past_event_gets_an_estimated_next_edition():
    c = camp("CES", start=date(2026, 1, 6), end=date(2026, 1, 9))
    assert pw(c) == "Next edition expected around January 2027 (estimate) — pitch now"


def test_recurring_next_edition_pitch_by_is_60_days_before():
    c = camp("Equip Expo", start=date(2026, 10, 20), end=date(2026, 10, 23))
    assert pw(c) == "Next edition expected around October 2027 (estimate) — pitch by 2027-08-21"


def test_live_and_upcoming_wording():
    live = camp("Black Friday 2026", "sale", date(2026, 11, 20), date(2026, 11, 30))
    assert pw(live) == "Live now — pitch for the follow-up"
    up = camp("IFA", "event", date(2026, 12, 4), date(2026, 12, 8))
    assert pw(up) == "Pitch now — starts 2026-12-04"


def test_non_recurring_or_undated_or_other_kinds_have_no_next_edition():
    assert pw(camp("Navimow X3 reveal", "launch", date(2026, 1, 6), date(2026, 1, 9))) == ""
    assert pw(camp("CES")) == ""
    assert pw(camp("Summer reading club", "community", date(2026, 6, 1), date(2026, 6, 9))) == ""
    assert pw(camp("Holiday", "always_on", date(2026, 6, 1))) == ""


def test_next_edition_is_always_marked_as_an_estimate():
    for name in ["Prime Day", "Cyber Monday", "Spring Sale", "Summer Sale", "Holiday Sale"]:
        out = pw(camp(name, "sale", date(2026, 3, 1), date(2026, 3, 5)))
        assert "(estimate)" in out and out.startswith("Next edition expected around March 2027")


def test_pitch_window_does_not_assume_annual_renewal():
    past = camp("Owning the Turf 2026", "sponsorship", date(2026, 5, 15), date(2026, 6, 13))
    assert pw(past) == ""
    past = camp("GaLaBau 2026", start=date(2026, 9, 15), end=date(2026, 9, 18))
    assert "September 2028 (estimate)" in pw(past)
    future = camp("GaLaBau 2028", start=date(2028, 9, 12), end=date(2028, 9, 15))
    assert pitch_window(past, [past, future], TODAY) == "Plan for the confirmed next edition on 2028-09-12."


def test_start_only_campaign_does_not_get_an_estimated_renewal():
    assert pw(camp("CES 2026", start=date(2026, 1, 6))) == ""


def test_yearless_date_follows_tense():
    from datetime import date

    from flowscout.account import find_date_ranges

    # A recap published in October 2026 that says "Jan 6-9" means CES 2026, not January 2027.
    (span,) = find_date_ranges("Navimow showed its lineup at CES, Jan 6-9.", date(2026, 10, 15), date(2026, 11, 23))
    assert span.start == date(2026, 1, 6) and span.end == date(2026, 1, 9)
    # Past wording in a January source points back to last December.
    (past,) = find_date_ranges("The sale ended Dec 5.", date(2026, 1, 10), date(2026, 11, 23))
    assert past.start == date(2025, 12, 5)
