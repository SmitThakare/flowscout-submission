"""B: people finding. Each person needs a name, title, company, URL, date and an exact quote naming them with their
title, found on the page. Confidence: verified (official or conference source, <= 12 months, quote on the page),
likely (older, trade press, or search citation), else role only. Never LinkedIn, people-search sites or guesses.
Titles map to buying roles with a keyword table; one person per role per idea."""
from datetime import date

from flowscout.models import Contact, Signal, Source
from flowscout.people import assign_people, person_evidence, role_strengths, source_kind

TODAY = date(2026, 11, 27)
DOMAIN = "navimow.com"


def sig(sid, url, quote, d=date(2026, 9, 1), via="fetched", excerpt=""):
    return Signal(id=sid, claim="c", channel="people", touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url=url, date=d, quote=quote, verified_via=via, excerpt=excerpt))


def contact(name, title, sid):
    return Contact(name=name, title=title, org="Navimow", signal_ids=[sid], last_seen=date(2026, 9, 1))


def test_source_kinds_and_forbidden_hosts():
    assert source_kind("https://navimow.com/blogs/newsroom/x", DOMAIN) == "official"
    assert source_kind("https://www.prnewswire.com/news-releases/x", DOMAIN) == "official"
    assert source_kind("https://www.ces.tech/speakers/jane-doe", DOMAIN) == "conference"
    assert source_kind("https://www.ifa-berlin.com/speakers/x", DOMAIN) == "conference"
    assert source_kind("https://www.powerequipmenttrade.com/x", DOMAIN) == "trade_press"
    for bad in ("https://www.linkedin.com/in/someone", "https://www.linkedin.com/company/navimow",
                "https://www.zoominfo.com/p/x", "https://rocketreach.co/x", "https://www.apollo.io/people/x",
                "https://theorg.com/org/navimow", "https://www.facebook.com/x"):
        assert source_kind(bad, DOMAIN) == "forbidden", bad


def test_verified_needs_an_official_recent_on_page_quote_with_name_and_title():
    s = sig("pr", "https://navimow.com/blogs/newsroom/a",
            "\"Fields deserve better,\" said George Ren, CEO at Segway Navimow.")
    ev = person_evidence(contact("George Ren", "CEO at Segway Navimow", "pr"), {"pr": s}, DOMAIN, TODAY)
    assert ev["confidence"] == "verified" and ev["on_page"]
    assert "George Ren" in ev["quote"] and "CEO" in ev["quote"]
    assert ev["url"] == s.source.url and ev["date"] == date(2026, 9, 1)


def test_trade_press_old_or_snippet_only_is_likely():
    q = "Ryan Kong, General Manager of Segway Navimow's Europe Division, called the deal a milestone."
    trade = sig("t", "https://fairsonline.org/x", q)
    old = sig("o", "https://navimow.com/blogs/newsroom/old", q, d=date(2025, 3, 1))
    snip = sig("s", "https://navimow.com/blogs/newsroom/s", q, via="search_citation")
    c = contact("Ryan Kong", "General Manager of Segway Navimow's Europe Division", "t")
    for s in (trade, old, snip):
        ev = person_evidence(c.model_copy(update={"signal_ids": [s.id]}), {s.id: s}, DOMAIN, TODAY)
        assert ev["confidence"] == "likely", s.source.url


def test_no_quote_with_name_and_title_or_a_forbidden_source_means_role_only():
    no_title = sig("a", "https://navimow.com/blogs/newsroom/a", "George Ren spoke at the launch.")
    li = sig("b", "https://www.linkedin.com/in/george-ren", "George Ren, CEO at Segway Navimow")
    for s in (no_title, li):
        ev = person_evidence(contact("George Ren", "CEO at Segway Navimow", s.id), {s.id: s}, DOMAIN, TODAY)
        assert ev is None


def test_the_quote_may_come_from_the_page_excerpt_sentence():
    s = sig("pr", "https://navimow.com/blogs/newsroom/a", "Navimow named No. 1 brand.",
            excerpt="Navimow named No. 1 brand. \"This is a milestone,\" said George Ren, CEO at Segway Navimow. More.")
    ev = person_evidence(contact("George Ren", "CEO at Segway Navimow", "pr"), {"pr": s}, DOMAIN, TODAY)
    assert ev["confidence"] == "verified" and ev["quote"].startswith("\"This is a milestone,\" said George Ren")


def test_the_quote_is_one_clean_sentence_even_across_page_line_breaks():
    s = sig("t", "https://www.androidauthority.com/x", "x",
            excerpt="January 8, 2026\n\nWe spoke with Calvin Chen, President and CTO of Navimow, about the lineup.")
    ev = person_evidence(contact("Calvin Chen", "President and CTO", "t"), {"t": s}, DOMAIN, TODAY)
    assert ev["quote"] == "We spoke with Calvin Chen, President and CTO of Navimow, about the lineup."


def test_keyword_table_maps_titles_to_roles():
    assert max(role_strengths("CEO at Segway Navimow"), key=role_strengths("CEO at Segway Navimow").get) \
        == "economic_buyer"
    assert "technical_evaluator" in role_strengths("President and CTO")
    assert max(role_strengths("Senior Product Marketing Manager"),
               key=role_strengths("Senior Product Marketing Manager").get) == "champion"
    assert "blocker" in role_strengths("Legal Counsel, Privacy")
    assert role_strengths("Lawn enthusiast") == {}


def people():
    by_id = {
        "ceo": sig("ceo", "https://navimow.com/blogs/newsroom/a", "said George Ren, CEO at Segway Navimow."),
        "cto": sig("cto", "https://www.androidauthority.com/x", "Calvin Chen, President and CTO at Navimow, said.",
                   via="search_citation"),
        "eu": sig("eu", "https://fairsonline.org/x",
                  "Ryan Kong, General Manager of Segway Navimow's Europe Division, said."),
        "pm": sig("pm", "https://www.prnewswire.com/news-releases/x",
                  "said Ana Ruiz, Product Marketing Manager at Navimow."),
    }
    contacts = [contact("George Ren", "CEO at Segway Navimow", "ceo"),
                contact("Calvin Chen", "President and CTO", "cto"),
                contact("Ryan Kong", "General Manager of Segway Navimow's Europe Division", "eu"),
                contact("Ana Ruiz", "Product Marketing Manager", "pm")]
    return contacts, by_id


ROLE_TITLES = {"economic_buyer": "Head of Marketing", "champion": "Product Marketing Manager",
               "technical_evaluator": "CRM Manager", "blocker": "Legal Counsel"}


def test_one_person_per_role_per_idea_strongest_confidence_first():
    contacts, by_id = people()
    roles = {r.role: r for r in assign_people(ROLE_TITLES, contacts, by_id, DOMAIN,
                                              "Shelf codes at Home Depot", TODAY)}
    assert roles["economic_buyer"].person == "George Ren" and roles["economic_buyer"].confidence == "verified"
    assert roles["champion"].person == "Ana Ruiz" and roles["champion"].verified
    assert roles["technical_evaluator"].person == "Calvin Chen" and roles["technical_evaluator"].confidence == "likely"
    assert roles["blocker"].person is None and roles["blocker"].confidence == "role_only"
    assert roles["blocker"].title == "Legal Counsel"
    names = [r.person for r in roles.values() if r.person]
    assert len(names) == len(set(names))  # one role per person per idea


def test_a_regional_leader_is_used_only_for_ideas_in_their_region():
    contacts, by_id = people()
    contacts = [c for c in contacts if c.name == "Ryan Kong"]
    us = {r.role: r for r in assign_people(ROLE_TITLES, contacts, by_id, DOMAIN, "Home Depot shelf in the US", TODAY)}
    eu = {r.role: r for r in assign_people(ROLE_TITLES, contacts, by_id, DOMAIN, "GaLaBau booth in Europe", TODAY)}
    assert us["economic_buyer"].person is None
    assert eu["economic_buyer"].person == "Ryan Kong" and eu["economic_buyer"].confidence == "likely"
