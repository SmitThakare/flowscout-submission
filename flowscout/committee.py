"""Buying-committee roles per idea (item 9). PRACTITIONER PRACTICE, not research: B2B sales teams map an economic buyer,
a technical evaluator, a champion and a likely blocker for each deal.

journeys_and_match names the role titles the idea needs (packaging → packaging or product lead; CRM sync → CRM or
marketing ops). Code then attaches a person only when it can verify one: a contact account_intel verified against a
quote, whose title matches the role, confirmed on an official company source (the company's own site or a
press-release wire) with a URL and a date. One person fills at most one role, strongest title match first.
"""
import re
from datetime import date
from urllib.parse import urlparse

from flowscout.models import CommitteeRole, CompanyRun, Contact

ROLES = ["economic_buyer", "technical_evaluator", "champion", "blocker"]
PRESS_WIRES = {"prnewswire.com", "prnewswire.co.uk", "prnewswire.de", "prnewswire.fr", "businesswire.com",
               "businesswire.de", "globenewswire.com", "accessnewswire.com", "mynewsdesk.com", "cision.com",
               "news.cision.com", "presseportal.de"}
_GENERIC = {"head", "of", "the", "and", "vp", "vice", "president", "director", "manager", "senior", "sr", "lead",
            "chief", "officer", "global", "team", "general", "europe", "emea", "us", "na", "apac", "group", "bu",
            "division", "at", "for", "in"}


def official_source(url: str | None, d: date | None, company_domain: str | None) -> bool:
    if not url or d is None:
        return False
    host = (urlparse(url).hostname or "").removeprefix("www.")
    own = bool(company_domain) and (host == company_domain or host.endswith("." + company_domain))
    return own or any(host == w or host.endswith("." + w) for w in PRESS_WIRES)


def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", title.lower()) if w not in _GENERIC and len(w) > 1}


def assign_committee(roles: dict[str, str], contacts: list[Contact], by_id: dict, company_domain: str | None,
                     idea_text: str = "", today: date | None = None) -> list[CommitteeRole]:
    """One person per role per idea, with confidence (see flowscout/people.py)."""
    from flowscout.people import assign_people

    return assign_people(roles, contacts, by_id, company_domain, idea_text, today or date.today())


def committee_eval(run: CompanyRun) -> dict:
    roles = [r for o in run.opportunities for r in o.buying_committee]
    verified = sum(r.verified for r in roles)
    likely = sum(r.confidence == "likely" for r in roles)
    people = [r for r in roles if r.person]
    return {"ideas_with_committee": sum(1 for o in run.opportunities if o.buying_committee), "roles": len(roles),
            "verified": verified, "rate": verified / len(roles) if roles else None,
            "likely": likely, "likely_rate": likely / len(roles) if roles else None,
            "people_quote_on_page": sum(r.quote_on_page for r in people) / len(people) if people else None,
            "verified_examples": [{"role": r.role, "person": r.person, "title": r.person_title, "url": r.source_url,
                                   "date": str(r.source_date)} for r in roles if r.verified][:3]}
