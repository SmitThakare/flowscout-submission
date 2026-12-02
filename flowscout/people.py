"""People finding (B). PRACTITIONER PRACTICE, not research: who to contact per idea, with proof.

A person is usable only with an exact quote that names them with their title, from an allowed public, work-related
source: the company's own newsroom/press releases and leadership pages, press-release wires, conference speaker
pages (CES, IFA, Equip Exposition, GaLaBau), trade-press interviews and partner announcements. Never LinkedIn,
people-search sites or guessed emails/phones.

Confidence:
- verified: official or conference source, dated within 12 months, quote found on the page;
- likely: any other allowed source within 24 months (trade press, older, or a search-citation snippet);
- role only: no person meets the bar; the idea still names the role title.

Titles map to the four buying roles with a keyword table; one person per role per idea, one role per person per idea,
and a regional leader is used only for ideas in their region.
"""
import re
from datetime import date
from urllib.parse import urlparse

from flowscout.committee import PRESS_WIRES, ROLES
from flowscout.config import MAX_SOURCE_AGE_DAYS
from flowscout.models import CommitteeRole, Contact
from flowscout.scoring import is_weak_source

CONFERENCE_HOSTS = {"ces.tech", "ifa-berlin.com", "ifa-berlin.de", "equipexposition.com", "galabau-messe.com",
                    "galabau.info", "nuernbergmesse.de"}
PEOPLE_SEARCH = {"linkedin.com", "zoominfo.com", "rocketreach.co", "apollo.io", "lusha.com", "signalhire.com",
                 "contactout.com", "theorg.com", "spokeo.com", "peoplefinders.com", "whitepages.com"}
LIKELY_MAX_DAYS = 730

# keyword -> strength (3 = defines the role, 1 = weak hint), matched on word boundaries, case-insensitive
ROLE_KEYWORDS: dict[str, list[tuple[str, int]]] = {
    "economic_buyer": [("chief executive", 3), ("ceo", 3), ("president", 3), ("general manager", 3), ("gm", 3),
                       ("managing director", 3), ("cmo", 3), ("chief marketing", 3), ("vice president", 2),
                       ("vp", 2), ("head of", 2), ("director", 1)],
    "champion": [("product marketing", 3), ("marketing manager", 3), ("brand", 2), ("growth", 2), ("social", 2),
                 ("community", 2), ("e-commerce", 2), ("ecommerce", 2), ("partnership", 2), ("partnerships", 2),
                 ("channel", 2), ("trade marketing", 2), ("marketing", 1)],
    "technical_evaluator": [("cto", 3), ("chief technology", 3), ("technology", 2), ("engineering", 2), ("crm", 2),
                            ("marketing operations", 2), ("digital", 1), ("data", 1), ("it", 1),
                            ("product manager", 1)],
    "blocker": [("legal", 3), ("counsel", 3), ("privacy", 3), ("compliance", 3), ("procurement", 3), ("cfo", 3),
                ("data protection", 3), ("finance", 2)],
}
_EU = re.compile(r"\b(europe|european|eu|emea|uk|germany|dach|france|galabau|ifa)\b", re.I)
_US_CASE = re.compile(r"\b(U\.S\.|US|USA)\b")  # "us" in lower case is a pronoun
_SENT = re.compile(r"(?<=[.!?])\s+(?=[\"“A-Z])")
_CONF = {"verified": 2, "likely": 1}


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _on(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def source_kind(url: str, company_domain: str | None) -> str:
    """official / conference / trade_press / forbidden."""
    host = _host(url)
    if not host or _on(host, PEOPLE_SEARCH) or is_weak_source(url):
        return "forbidden"
    if (company_domain and _on(host, [company_domain.lower().removeprefix("www.")])) or _on(host, PRESS_WIRES):
        return "official"
    if _on(host, CONFERENCE_HOSTS):
        return "conference"
    return "trade_press"


def _has(text: str, kw: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(kw)}(?![\w-])", text, re.I) is not None


def role_strengths(title: str) -> dict[str, int]:
    out = {}
    for role, kws in ROLE_KEYWORDS.items():
        s = max((w for kw, w in kws if _has(title, kw)), default=0)
        if s:
            out[role] = s
    return out


def _title_in(sentence: str, title: str) -> bool:
    kws = [kw for kws in ROLE_KEYWORDS.values() for kw, _ in kws if _has(title, kw)]
    return any(_has(sentence, kw) for kw in kws) if kws else title.lower() in sentence.lower()


def _quote_sentence(name: str, title: str, texts: list[str]) -> str | None:
    for text in texts:
        for block in re.split(r"\n\s*\n|\n", text or ""):  # page line breaks end a sentence too
            for s in _SENT.split(block):
                if name.lower() in s.lower() and _title_in(s, title):
                    return re.sub(r"\s+([,.;:!?])", r"\1", " ".join(s.split()))  # "Ren , CEO" -> "Ren, CEO"
    return None


def person_evidence(c: Contact, by_id: dict, company_domain: str | None, today: date) -> dict | None:
    """The best proof for one person, or None when no allowed source quotes them with their title."""
    best = None
    for sid in c.signal_ids:
        s = by_id.get(sid)
        if s is None or s.source.date is None:
            continue
        kind = source_kind(s.source.url, company_domain)
        age = (today - s.source.date).days
        if kind == "forbidden" or age > LIKELY_MAX_DAYS:
            continue
        quote = _quote_sentence(c.name, c.title, [s.source.quote, s.source.excerpt])
        if not quote:
            continue
        on_page = s.source.verified_via in ("fetched", "archive")
        conf = "verified" if kind in ("official", "conference") and age <= MAX_SOURCE_AGE_DAYS and on_page \
            else "likely"
        ev = {"confidence": conf, "url": s.source.url, "date": s.source.date, "quote": quote, "on_page": on_page,
              "kind": kind}
        if best is None or (_CONF[conf], s.source.date) > (_CONF[best["confidence"]], best["date"]):
            best = ev
    return best


def _regions(text: str) -> set[str]:
    out = set()
    if _EU.search(text):
        out.add("eu")
    if _US_CASE.search(text) or re.search(r"\b(united states|north america|americas|home depot|lowe's|walmart|"
                                          r"best buy)\b", text, re.I):
        out.add("us")
    return out


def assign_people(roles: dict[str, str], contacts: list[Contact], by_id: dict, company_domain: str | None,
                  idea_text: str, today: date) -> list[CommitteeRole]:
    idea_regions = _regions(idea_text)
    cands = []
    for c in contacts:
        if c.stale:
            continue
        ev = person_evidence(c, by_id, company_domain, today)
        if ev is None:
            continue
        person_regions = _regions(c.title)
        if person_regions and idea_regions and not (person_regions & idea_regions):
            continue
        cands.append((c, ev, role_strengths(c.title)))
    taken: set[str] = set()
    out = []
    for r in ROLES:
        if not roles.get(r):
            continue
        options = [(c, ev, st[r]) for c, ev, st in cands if r in st and c.name not in taken]
        options.sort(key=lambda x: (-_CONF[x[1]["confidence"]], -x[2], -x[1]["date"].toordinal()))
        if options:
            c, ev, _ = options[0]
            taken.add(c.name)
            out.append(CommitteeRole(role=r, title=roles[r], person=c.name, person_title=c.title, person_org=c.org,
                                     source_url=ev["url"], source_date=ev["date"], quote=ev["quote"],
                                     quote_on_page=ev["on_page"], confidence=ev["confidence"],
                                     verified=ev["confidence"] == "verified"))
        else:
            out.append(CommitteeRole(role=r, title=roles[r]))
    return out
