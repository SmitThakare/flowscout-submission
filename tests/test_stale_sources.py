"""A2 (rubric R8): a campaign or idea resting only on sources older than 12 months is never shown as current."""
from datetime import date

from flowscout.account import campaign_status
from flowscout.models import Campaign, Signal, Source
from flowscout.nodes.account_intel import _campaigns, CampaignDraft
from flowscout.nodes.rank import timely
from tests.test_render import make_run

TODAY = date(2026, 11, 27)


def camp(kind="always_on", latest=None, start=None, end=None):
    return Campaign(id="c", name="Online-to-offline pickup", kind=kind, start=start, end=end, signal_ids=["s"],
                    latest_source=latest)


def test_a_campaign_whose_newest_source_is_over_12_months_old_is_past():
    assert campaign_status(camp(latest=date(2025, 5, 28)), TODAY) == "past"
    assert campaign_status(camp(kind="launch", latest=date(2025, 5, 28)), TODAY) == "past"  # was "unknown"
    assert campaign_status(camp(kind="event", latest=date(2025, 5, 28), start=date(2027, 1, 6)), TODAY) == "past"


def test_dates_stated_in_the_text_beat_an_old_page_date():
    # run 9de3: "Black Friday 2026 offers", Nov 4 - Dec 2 2026 stated on the page, page metadata dated 2025-11-05
    bf = camp(kind="sale", latest=date(2025, 11, 5), start=date(2026, 11, 4), end=date(2026, 12, 2))
    assert campaign_status(bf, TODAY) == "live"
    upcoming = camp(kind="event", latest=date(2025, 3, 1), start=date(2027, 1, 6), end=date(2027, 1, 9))
    assert campaign_status(upcoming, TODAY) == "upcoming"


def test_recent_sources_and_old_saved_runs_keep_their_status():
    assert campaign_status(camp(latest=date(2026, 10, 1)), TODAY) == "live"
    assert campaign_status(camp(latest=None), TODAY) == "live"  # runs saved before this field


def sig(sid, d):
    return Signal(id=sid, claim="c", channel="retail", touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url=f"https://e.example/{sid}", date=d, quote="q", verified_via="fetched"))


def test_account_intel_records_the_newest_cited_source_date():
    by_id = {"a": sig("a", date(2025, 5, 28)), "b": sig("b", date(2025, 3, 1))}
    out = _campaigns([CampaignDraft(name="O2O pickup", kind="always_on", start=None, end=None, channels=[],
                                    signal_ids=["a", "b"])], by_id, TODAY, [])
    assert out[0].latest_source == date(2025, 5, 28) and out[0].status == "past"


def test_an_idea_tied_only_to_a_stale_campaign_is_not_timely():
    run = make_run(1)
    o = run.opportunities[0]
    s = sig("a", date(2025, 5, 28))
    o.signal_ids = ["a"]
    o.sources = [s.source]
    stale = camp(latest=date(2025, 5, 28)).model_copy(update={"signal_ids": ["a"]})
    assert timely(o, {"a": s}, [stale], [], TODAY) is False
