"""Fix 1d: a past event can't be the lead 'why now' unless the idea links to a dated future trigger."""
from datetime import date

from flowscout.models import Campaign, Signal, Source
from flowscout.nodes.rank import rank, timely
from flowscout.segments import load_active_segment
from tests.test_render import make_run

TODAY = date(2026, 11, 26)


def test_dated_triggers_come_from_the_segment_config_with_sources():
    triggers = load_active_segment().triggers
    names = {t["name"]: t for t in triggers}
    assert names["CES 2027"]["date"] == date(2027, 1, 6) and names["CES 2027"]["url"] == "https://www.ces.tech/"
    # the Feb 18, 2027 EU battery QR date could not be checked on an official page (Nov 29): no timing trigger
    assert "EU battery QR label" not in names
    assert "GS1 Sunrise 2027" in names


def sig(sid, d):
    return Signal(id=sid, claim="c", channel="events", touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url=f"https://n.example/{sid}", date=d, quote="q", verified_via="fetched"))


def _state(segment):
    run = make_run(2)
    old, fresh = sorted(run.opportunities, key=lambda o: o.rank)
    old.title, old.fit_score, old.signal_ids = "CES 2026 booth enter-to-win", 30, ["s_old"]
    fresh.title, fresh.fit_score, fresh.signal_ids = "Black Friday dealer display", 10, ["s_new"]
    signals = [sig("s_old", date(2026, 1, 6)), sig("s_new", date(2026, 11, 10))]
    return {"opportunities": [old, fresh], "signals": signals, "campaigns": [], "errors": []}, old, fresh


class Deps:
    def __init__(self):
        self.segment = load_active_segment()


def test_a_past_only_idea_ranks_below_a_timely_one_even_with_a_higher_score():
    st, old, fresh = _state(None)
    out = rank(st, Deps(), today=TODAY)["opportunities"]
    assert [o.title for o in out] == ["Black Friday dealer display", "CES 2026 booth enter-to-win"]
    assert out[0].timely is True and out[1].timely is False


def test_timeliness_beats_score_in_the_order():
    from flowscout.nodes.rank import timely as _  # noqa: F401
    st, old, fresh = _state(None)
    st["signals"][0].source.date = date(2026, 8, 20)  # 98 days old: timely, high fit
    st["signals"][1].source.date = date(2025, 12, 1)  # nearly a year old: not timely, low fit
    out = rank(st, Deps(), today=TODAY)["opportunities"]
    assert [o.timely for o in out] == [True, False]


def test_a_future_trigger_or_a_live_campaign_makes_an_old_idea_timely():
    triggers = load_active_segment().triggers
    st, old, _ = _state(None)
    by_id = {s.id: s for s in st["signals"]}
    assert timely(old.model_copy(update={"title": "CES 2026 booth into a CES 2027 pre-order draw"}), by_id, [],
                  triggers, TODAY)
    live = Campaign(id="c1", name="Dealer program", kind="always_on", signal_ids=["s_old"], start=date(2026, 11, 1),
                    end=date(2026, 12, 31))
    assert timely(old, by_id, [live], triggers, TODAY)
    assert not timely(old, by_id, [], triggers, TODAY)
