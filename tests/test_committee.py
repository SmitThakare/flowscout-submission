"""Buying committee and "Who to contact" (practitioner practice, not research). People rules are in
tests/test_people.py; these tests pin the committee wiring, the eval metrics and the page."""
from datetime import date

from flowscout.committee import assign_committee, committee_eval, official_source
from flowscout.models import Contact, Signal, Source
from tests.test_account_page import account_run

TODAY = date(2026, 11, 27)
ROLES = {"economic_buyer": "VP of Marketing", "technical_evaluator": "Head of IT",
         "champion": "Channel Marketing Manager", "blocker": "Retail Partnerships Director"}


def sig(sid, url, quote, d=date(2026, 9, 1), via="fetched"):
    return Signal(id=sid, claim="c", channel="people", touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url=url, date=d, quote=quote, verified_via=via))


def contact(name, title, sid):
    return Contact(name=name, title=title, org="Navimow", signal_ids=[sid], last_seen=date(2026, 9, 1))


ANA = "\"Dealers matter,\" said Ana Ruiz, Senior Channel Marketing Manager, Europe."


def test_official_source_means_company_site_or_press_wire_with_a_date():
    assert official_source("https://navimow.com/blogs/newsroom/x", date(2026, 1, 1), "navimow.com")
    assert official_source("https://www.prnewswire.com/news-releases/x", date(2026, 1, 1), "navimow.com")
    assert not official_source("https://www.tmcnet.com/x", date(2026, 1, 1), "navimow.com")
    assert not official_source("https://navimow.com/pages/about", None, "navimow.com")  # no date


def test_roles_get_a_person_with_confidence_and_the_rest_stay_role_only():
    by_id = {"pr": sig("pr", "https://www.prnewswire.com/news-releases/a", ANA),
             "tm": sig("tm", "https://www.tmcnet.com/a", "Ryan Kong, VP of Marketing, spoke.")}
    contacts = [contact("Ana Ruiz", "Senior Channel Marketing Manager, Europe", "pr"),
                contact("Ryan Kong", "VP of Marketing", "tm")]
    roles = {r.role: r for r in assign_committee(ROLES, contacts, by_id, "navimow.com", "Dealer displays in Europe",
                                                 TODAY)}
    assert roles["champion"].verified and roles["champion"].person == "Ana Ruiz"
    assert roles["champion"].quote.startswith("\"Dealers matter,\" said Ana Ruiz")
    assert roles["economic_buyer"].person == "Ryan Kong" and roles["economic_buyer"].confidence == "likely"
    assert roles["technical_evaluator"].confidence == "role_only" and roles["technical_evaluator"].title == "Head of IT"
    assert len(roles) == 4


def test_committee_eval_reports_verified_likely_and_quote_on_page_shares():
    run = account_run()
    by_id = {"pr": sig("pr", "https://www.prnewswire.com/news-releases/a", ANA),
             "tm": sig("tm", "https://www.tmcnet.com/a", "Ryan Kong, VP of Marketing, spoke.", via="search_citation")}
    run.signals = list(run.signals) + list(by_id.values())
    run.opportunities[0].buying_committee = assign_committee(
        ROLES, [contact("Ana Ruiz", "Senior Channel Marketing Manager, Europe", "pr"),
                contact("Ryan Kong", "VP of Marketing", "tm")], by_id, "navimow.com", "", TODAY)
    rep = committee_eval(run)
    assert rep["roles"] == 4 and rep["verified"] == 1 and rep["rate"] == 0.25
    assert rep["likely"] == 1 and rep["likely_rate"] == 0.25
    assert rep["people_quote_on_page"] == 0.5  # Ana's quote was on the page, Ryan's only in a search snippet


def test_the_plan_page_no_longer_shows_the_committee_quote_block(tmp_path):
    """Owner review Nov 29: the "Who to contact (practitioner practice)" block with long quotes is gone; each idea
    shows a compact People line instead (tests/test_ui_v3.py)."""
    from tests.test_account_page import page
    run = account_run()
    by_id = {"pr": sig("pr", "https://www.prnewswire.com/news-releases/a", ANA)}
    run.signals = list(run.signals) + list(by_id.values())
    for o in run.opportunities:
        o.buying_committee = assign_committee(ROLES, [contact("Ana Ruiz", "Senior Channel Marketing Manager, Europe",
                                                              "pr")], by_id, "navimow.com", "", TODAY)
    html = page(tmp_path, run)
    above = html[:html.index('id="appendix"')]  # the evidence list in Research details keeps every quote
    assert 'class="committee"' not in html and "Dealers matter" not in above
