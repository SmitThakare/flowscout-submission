"""The web account-plan page: section order, overview, people, rep kit, empty states, filter behaviour."""
import html as htmllib
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.models import Campaign, Contact, Objection, Partner, RepKit
from flowscout.segments import load_active_segment
from flowscout.storage import connect, save_run
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_render import make_run

TODAY = date(2026, 11, 23)
KIT_BODY = '<b>"hi"</b>\nline2'


def account_run(rich=True):
    run = make_run(7)
    if not rich:
        return run
    run.campaigns = [
        Campaign(id="c1", name="Holiday Sale 2026", kind="sale", start=date(2026, 12, 4), end=date(2026, 12, 31),
                 channels=["retail"], signal_ids=["retail-0"]),
        Campaign(id="c2", name="Spring Garden Launch", kind="launch", start=date(2027, 2, 1), end=date(2027, 3, 15),
                 signal_ids=["zzz"]),
        Campaign(id="c3", name="Dealer Day", kind="event", signal_ids=["zzz"])]
    run.contacts = [
        Contact(name="Ana Ruiz", title="Head of Retail", org="Navimow", region="EMEA", buying_role="channel_retail",
                signal_ids=["retail-0"], relevance="Runs the dealer programme", last_seen=date(2026, 10, 1),
                opportunity_ids=["opp-1"]),
        Contact(name="Ben Okafor", title="CRM Director", org="Navimow", buying_role="ecommerce_crm",
                signal_ids=["retail-0"], last_seen=date(2026, 9, 1)),
        Contact(name="Stella Stale", title="VP Sales", org="Navimow", buying_role="channel_retail",
                signal_ids=["retail-0"], last_seen=date(2024, 1, 1), stale=True, opportunity_ids=["opp-1"])]
    run.partners = [Partner(name="Agency Co", role="agency", what_they_did="Built the booth",
                            signal_ids=["retail-0"], alternate_entry=True)]
    run.rep_kits = [RepKit(opportunity_id="opp-1", contact_name="Ana Ruiz", email_subject="X3 shelf idea",
                           email_body=KIT_BODY, talk_track=["one", "two"],
                           objections=[Objection(objection="Too costly", answer="Pilot one store")],
                           pilot="Pilot one store set.")]
    return run


def page(tmp_path, run, query="", today=TODAY):
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    save_run(conn, run)
    with TestClient(create_app(deps, today=lambda: today)) as c:
        r = c.get(f"/runs/navimow-1{query}")
    conn.close()
    assert r.status_code == 200
    return r.text


@pytest.fixture
def html(tmp_path):
    return page(tmp_path, account_run())


def test_sections_in_order(html):
    ids = ["overview", "opportunities", "campaigns", "people", "partners", "rep-kit", "appendix"]
    pos = [html.index(f'id="{i}"') for i in ids]
    assert pos == sorted(pos)
    nav = html[html.index('class="plan-nav"'):]
    nav = nav[:nav.index("</nav>")]
    for i in ids:
        assert f'href="#{i}"' in nav


def test_overview_next_moves_and_numbers(html):
    ov = html[html.index('id="overview"'):html.index('id="opportunities"')]
    assert "Your next three moves" in ov
    first = ov[ov.index("Your next three moves"):]
    assert "Ana Ruiz" in first and "pitch" in first.lower() and "Holiday Sale 2026" in first
    side = html[html.index('class="side"'):html.index('id="overview"')]  # key numbers live in the sidebar
    for label in ["Opportunities", "Live or upcoming campaigns", "Current contacts", "Est. FlowIDs/mo (top 3)"]:
        assert label in side
    assert "No current contact found — start with" in ov  # moves 2 and 3 have no linked contact


def test_stale_contact_never_rendered(html):
    assert "Stella Stale" not in html
    assert "moved on" not in html.lower()
    assert "Ben Okafor" in html and "(model note)" in html


def test_rep_kit_escaped_and_copyable(html):
    kit = html[html.index('id="rep-kit"'):html.index('id="appendix"')]
    assert "&lt;b&gt;" in kit and "<b>" not in kit
    assert "Draft for review — check before sending" in kit
    m = re.search(r'<button[^>]*data-copy-target="([^"]+)"', kit)
    assert m
    pre = re.search(rf'<pre[^>]*id="{re.escape(m.group(1))}"[^>]*>(.*?)</pre>', kit, re.S)
    assert pre and htmllib.unescape(pre.group(1)) == KIT_BODY


def test_flowhub_variants_stay_in_one_product_tag(tmp_path):
    run = account_run()
    run.opportunities[0].flowcode_products = ["Flowcodes®", "FlowHubs™"]
    run.opportunities[0].flowhub_variants = ["ShopperHub", "FanHub"]
    web = page(tmp_path, run)
    assert '<span class="prod">Flowcodes®</span>' in web
    assert '<span class="prod">FlowHubs™ (ShopperHub, FanHub)</span>' in web


def test_lead_follows_next_moves_even_when_filter_hides_the_card(tmp_path):
    run = account_run()
    for opportunity in run.opportunities[:-1]:
        opportunity.signal_ids = ["unlinked"]
    run.opportunities[6].signal_ids = ["retail-0"]
    run.opportunities[6].play_type = "new"
    web = page(tmp_path, run, "?play_type=proven")
    lead = web[web.index('id="lead"'):web.index('id="opportunities"')]
    assert 'id="lead-title">Title 7</p>' in lead
    assert 'href="/runs/navimow-1#opp-opp-7"' in lead


def test_old_run_renders_empty_states(tmp_path):
    h = page(tmp_path, account_run(rich=False))
    for text in ["No campaigns found in this research.", "No current public contacts found.",
                 "No partners found.", "Rep kit not generated for this run."]:
        assert text in h


def test_aged_recipients_and_partner_contacts_are_hidden_in_both_briefs(tmp_path):
    from flowscout.render.markdown import render_markdown

    run = account_run()
    run.rep_kits[0].email_body = "Hi Ana, interested in a pilot?"
    run.partners[0].contact_names = ["Sam Lee"]
    run.contacts.append(Contact(name="Sam Lee", title="Account Director", org="Agency Co",
                                buying_role="agency", partner="Agency Co", signal_ids=["retail-0"],
                                last_seen=TODAY))
    current = page(tmp_path, run)
    assert 'href="/runs/navimow-1/hubspot-contacts.csv"' in current
    assert "Contacts: Sam Lee" in current

    aged = date(2029, 1, 1)
    aged_path = tmp_path / "aged"
    aged_path.mkdir()
    web = page(aged_path, run, today=aged)
    md = render_markdown(run, today=aged)
    for brief in (web, md):
        assert "Refresh the account research" in brief
        assert "Sam Lee" not in brief and "Hi Ana" not in brief
    assert 'data-copy-target="kit-opp-1"' not in web


@pytest.mark.parametrize("body", ["Hello, Stella Stale mentioned the shelf test.", "Hi Stella,\nReady to pilot?"])
def test_draft_naming_an_aged_contact_is_hidden_even_without_a_recipient(tmp_path, body):
    from flowscout.render.markdown import render_markdown

    run = account_run()
    run.rep_kits[0].contact_name = None
    run.rep_kits[0].email_body = body
    web = page(tmp_path, run)
    md = render_markdown(run, today=TODAY)
    for brief in (web, md):
        assert "Refresh the account research" in brief and "Stella" not in brief
    assert 'data-copy-target="kit-opp-1"' not in web


def test_campaign_without_dates_listed_not_drawn(html):
    camps = html[html.index('id="campaigns"'):html.index('id="people"')]
    assert "Dealer Day" in camps and "dates not stated" in camps
    assert camps.count('class="tl-bar') == 2


def test_filter_keeps_overview(tmp_path):
    h = page(tmp_path, account_run(), "?play_type=new")
    ov = h[h.index('id="overview"'):h.index('id="opportunities"')]
    opps = h[h.index('id="opportunities"'):h.index('id="campaigns"')]
    for t in ["Title 1", "Title 2", "Title 3"]:
        assert t in ov
    assert "Title 1" not in opps and "Title 2" not in opps and "Title 3" in opps


def test_appendix_collapsed(html):
    assert '<details id="appendix"' in html
    for h2 in ["Touchpoint map", "Evidence", "Run notes"]:
        assert html.index(f"<h2>{h2}</h2>") > html.index('<details id="appendix"')
    assert "open" not in html[html.index('<details id="appendix"'):].split(">", 1)[0]


def test_each_idea_rendered_once(html):
    opps = html[html.index('id="opportunities"'):html.index('id="campaigns"')]
    assert opps.count('class="idea"') == 7
    for i in range(1, 8):
        assert html.count(f'id="opp-opp-{i}"') == 1
    ov = html[html.index('id="overview"'):html.index('id="opportunities"')]
    assert 'class="idea"' not in ov and 'class="opp"' not in ov


def test_moves_link_to_their_idea(html):
    ov = html[html.index('id="overview"'):html.index('id="opportunities"')]
    assert ov.count('See the idea') == 3
    assert 'href="#opp-opp-' in ov
