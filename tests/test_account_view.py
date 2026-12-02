from datetime import date

from flowscout.models import Campaign, Contact
from flowscout.render.account_view import key_numbers, next_moves, opportunity_campaign, timeline
from tests.test_render import make_run

TODAY = date(2026, 11, 23)


def camp(cid, name, start=None, end=None, signals=("retail-0",), kind="sale"):
    return Campaign(id=cid, name=name, kind=kind, start=start, end=end, signal_ids=list(signals))


def person(name="Ana Ruiz", stale=False, opp_ids=("opp-1",), role="channel_retail"):
    return Contact(name=name, title="Head of Retail", org="Navimow", buying_role=role, signal_ids=["retail-0"],
                   last_seen=date(2026, 10, 1), stale=stale, opportunity_ids=list(opp_ids))


def run_with(campaigns=(), contacts=()):
    run = make_run(3)
    run.campaigns = list(campaigns)
    run.contacts = list(contacts)
    return run


def test_next_moves_uses_linked_visible_contact_and_campaign():
    c = camp("c1", "Black Friday 2026", date(2026, 11, 4), date(2026, 12, 2))
    run = run_with([c, camp("c2", "Other", signals=("zzz",))], [person()])
    moves = next_moves(run, TODAY)
    assert len(moves) == 3 and moves[0].rank == 1 and moves[0].opportunity_id == "opp-1"
    assert moves[0].contact.name == "Ana Ruiz"
    assert moves[0].campaign.name == "Black Friday 2026"
    assert moves[0].pitch == moves[0].campaign.pitch_window


def test_next_moves_skips_stale_contact():
    run = run_with([], [person(stale=True)])
    m = next_moves(run, TODAY)[0]
    assert m.contact is None and m.role_hint == "channel/retail lead"
    assert m.campaign is None and m.pitch == ""


def test_next_moves_prioritizes_actionable_campaign_without_changing_opportunity_rank():
    run = run_with([camp("late", "Timing unclear"),
                    camp("live", "Dealer program", signals=("dealer",), kind="always_on")])
    run.opportunities[2].signal_ids = ["dealer"]
    assert [m.rank for m in next_moves(run, TODAY)] == [3, 1, 2]
    assert [o.rank for o in run.opportunities] == [1, 2, 3]


def test_next_moves_recomputes_status_at_render_time():
    # stored status says live and "pitch now", but it ended long ago: no pitch window today
    c = camp("c1", "Spring", date(2025, 3, 1), date(2025, 4, 1)).model_copy(
        update={"status": "live", "pitch_window": "pitch now"})
    m = next_moves(run_with([c], []), TODAY)[0]
    assert m.pitch == ""


def test_opportunity_campaign_ties_prefer_live_then_upcoming():
    past = camp("c1", "Old", date(2025, 1, 1), date(2025, 2, 1))
    upcoming = camp("c2", "Soon", date(2027, 1, 1), date(2027, 2, 1))
    live = camp("c3", "Now", date(2026, 11, 1), date(2026, 12, 1))
    run = run_with([past, upcoming, live])
    assert opportunity_campaign(run, run.opportunities[0], TODAY).id == "c3"
    run = run_with([past, upcoming])
    assert opportunity_campaign(run, run.opportunities[0], TODAY).id == "c2"
    none = run_with([camp("x", "X", signals=("nope",))])
    assert opportunity_campaign(none, none.opportunities[0], TODAY) is None


def test_timeline_window_and_clipping():
    cs = [camp("a", "BF", date(2026, 11, 4), date(2026, 12, 2)),
          camp("b", "Long", date(2026, 1, 1), date(2026, 6, 30)),
          camp("c", "Undated"),
          camp("d", "Ancient", date(2024, 3, 1), date(2024, 4, 1)),
          camp("e", "StartOnly", date(2026, 9, 10)),
          camp("f", "EndOnly", end=date(2026, 8, 5))]
    tl = timeline(run_with(cs), TODAY)
    assert tl.months[0] == "May 26" and tl.months[-1] == "Apr 27" and len(tl.months) == 12
    bars = {b.campaign.id: b for b in tl.bars}
    assert (bars["a"].start_col, bars["a"].span) == (6, 2)
    assert (bars["b"].start_col, bars["b"].span) == (0, 2)
    assert (bars["e"].start_col, bars["e"].span) == (4, 1)
    assert (bars["f"].start_col, bars["f"].span) == (3, 1)
    assert [c.id for c in tl.undated] == ["c"]
    assert "d" not in bars


def test_key_numbers():
    cs = [camp("a", "A", date(2026, 11, 1), date(2026, 12, 1)),
          camp("b", "B", date(2027, 1, 1), date(2027, 2, 1)),
          camp("c", "C", date(2024, 1, 1), date(2024, 2, 1))]
    kn = key_numbers(run_with(cs, [person(), person("Old", stale=True)]), TODAY)
    assert list(kn) == ["Opportunities", "Live or upcoming campaigns", "Current contacts", "Est. FlowIDs/mo (top 3)"]
    assert kn["Opportunities"] == "3"
    assert kn["Live or upcoming campaigns"] == "2"
    assert kn["Current contacts"] == "1"
    assert kn["Est. FlowIDs/mo (top 3)"] == "300–900"


def test_kit_is_current_checks_recipient_and_every_named_person():
    from flowscout.models import Objection, Partner, RepKit
    from flowscout.render.account_view import kit_is_current

    def kit(**kw):
        base = dict(opportunity_id="opp-1", contact_name=None, email_subject="Shelf idea",
                    email_body="Hello there, a short note.", talk_track=["a"],
                    objections=[Objection(objection="Cost", answer="Pilot one store")], pilot="One store")
        return RepKit(**{**base, **kw})

    run = run_with([], [person(), person("Stella Stale", stale=True)])
    run.partners = [Partner(name="Agency Co", role="agency", what_they_did="Booth", signal_ids=["retail-0"],
                            contact_names=["Sam Lee"])]
    assert kit_is_current(kit(), run, TODAY)
    assert kit_is_current(kit(contact_name="Ana Ruiz", email_body="Hi Ana Ruiz, a note."), run, TODAY)
    assert not kit_is_current(kit(contact_name="Stella Stale"), run, TODAY)
    assert not kit_is_current(kit(email_body="Hello, Stella Stale suggested we talk."), run, TODAY)
    assert not kit_is_current(kit(talk_track=["Ask Sam Lee at Agency Co"]), run, TODAY)  # no Contact record
    assert not kit_is_current(kit(objections=[Objection(objection="Cost", answer="Stella Stale ran one")]),
                              run, TODAY)
    assert kit_is_current(kit(email_body="Hello, Sam Leesburg store."), run, TODAY)  # whole names only


def test_live_campaign_beats_a_past_one_sharing_more_sources():
    from flowscout.models import Campaign
    from flowscout.render.account_view import opportunity_campaign
    from tests.test_render import make_run

    run = make_run(1)
    run.opportunities[0].signal_ids = ["a", "b", "c", "d", "e"]
    run.campaigns = [Campaign(id="p", name="Prime Day 2026", kind="sale", start=date(2026, 6, 23), end=date(2026, 7, 8),
                              signal_ids=["a", "b", "c"]),
                     Campaign(id="l", name="Black Friday 2026", kind="sale", start=date(2026, 11, 4),
                              end=date(2026, 12, 2), signal_ids=["d"])]
    assert opportunity_campaign(run, run.opportunities[0], date(2026, 11, 23)).name == "Black Friday 2026"


def test_an_idea_with_no_shared_source_links_to_the_campaign_its_title_names():
    run = run_with([camp("top14", "TOP 14 official supplier deal", signals=("nope",)),
                    camp("ces", "Navimow CES 2026 product launch and booth", signals=("nope2",))])
    o = run.opportunities[0].model_copy(update={"title": "TOP 14 Navimow Pitch Ranking: matchday Flowcodes"})
    assert opportunity_campaign(run, o, TODAY).id == "top14"
    o = o.model_copy(update={"title": "Navimow 2026 product page codes"})  # only company words and a year: no link
    assert opportunity_campaign(run, o, TODAY) is None


def test_the_idea_card_links_its_campaign_and_the_campaign_lists_the_idea(tmp_path):
    from tests.test_account_page import account_run, page
    run = account_run()
    top = sorted(run.opportunities, key=lambda o: o.rank)[0]
    c = opportunity_campaign(run, top, date.today())
    assert c is not None
    html = page(tmp_path, run)
    assert f'href="#camp-{c.id}"' in html and f'id="camp-{c.id}"' in html
