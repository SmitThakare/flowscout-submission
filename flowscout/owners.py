"""Owner per idea (Stage A): the idea type picks the role, the roster picks the person.

Idea type -> owner role:
- dealer/retail -> dealer/channel sales director or channel marketing
- online/promo -> e-commerce/digital
- events -> events/brand
- packaging/on-box -> product/product marketing
- CRM/FlowID data -> marketing operations
- company-wide -> CEO / general management (the ONLY case for a CEO)

Region: an EU idea goes to a person in that region (a country lead for a country idea), else to the EU general manager
(or a country GM); a US idea to US marketing or the North America GM. A person from another region is never used.
No match -> role only; never a CEO default.
"""
import re

from flowscout.models import Opportunity, Owner, RosterPerson
from flowscout.roster import region_tags

# (type, owner role, idea pattern, title keywords with strength)
TYPES: list[tuple[str, str, str, list[tuple[str, int]]]] = [
    ("company_wide", "CEO / general management",
     r"company[- ]wide|brand[- ]wide|across (?:all|every) (?:channels?|touchpoints?)|all channels",
     [("chief executive", 3), ("ceo", 3), ("president", 2), ("founder", 2)]),
    ("packaging", "Product / product marketing lead",
     r"box|packag\w*|on-box|labels?|battery-label|inserts?|manuals?|device|setup|set-up|registration|warranty|sku",
     [("product marketing", 3), ("product manager", 3), ("product management", 3), ("product", 2)]),
    ("dealer_retail", "Dealer / channel sales director or channel marketing",
     r"dealers?|dealer-unique|retail\w*|stores?|in-store|counter|pickup|distributors?|home depot|lowe's|best buy|"
     r"walmart|malls?",
     [("dealer", 3), ("channel", 3), ("distributor", 3), ("retail", 3), ("trade marketing", 2), ("sales director", 2),
      ("director of sales", 2)]),
    ("events", "Events / brand marketing",
     r"trade shows?|shows?|booths?|expo|exposition|ces|ifa|galabau|conferences?|fairs?|events?|tournaments?|"
     r"masters|match(?:es)?|sponsor\w*|partnership|pop-ups?|demo stations?",
     [("events", 3), ("event", 3), ("sponsorship", 3), ("brand", 2), ("partnerships", 2), ("partnership", 2),
      ("communications", 2)]),
    ("online_promo", "E-commerce / digital marketing",
     r"prime day|black friday|cyber monday|sales?|promo\w*|discounts?|email|social|shorts|youtube|videos?|amazon|"
     r"e-?commerce|online|website|pixel|cashback|ugc|newsletter|testimonials?",
     [("e-commerce", 3), ("ecommerce", 3), ("digital", 3), ("online", 3), ("growth", 2), ("social", 2),
      ("performance marketing", 2), ("content", 1)]),
    ("crm", "Marketing operations / CRM",
     r"crm|lead routing|marketing ops|hubspot|salesforce|lead capture|first-party data",
     [("marketing operations", 3), ("marketing ops", 3), ("crm", 3), ("martech", 3), ("marketing technology", 3)]),
]
_ORDER = {t[0]: n for n, t in enumerate(TYPES)}
_GM = [("general manager", 3), ("managing director", 3), ("country manager", 3), ("head of", 1), ("gm", 3)]
_US_MARKETING = [("marketing", 3), ("general manager", 3), ("gm", 3)]
_US_RETAILERS = re.compile(r"\b(?:home depot|lowe's|best buy|walmart|costco|target\.com|menards|tractor supply)\b",
                           re.I)
_CONF = {"verified": 2, "likely": 1}


def _has(text: str, kw: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(kw)}(?![\w-])", text or "", re.I) is not None


def _strength(title: str, kws: list[tuple[str, int]]) -> int:
    """Sum of the matching role words: "Director of Sales, Distributor & Dealer Channel" fits a dealer idea better
    than "Director of Retail Sales"."""
    return sum(w for kw, w in kws if _has(title, kw))


def _hits(pattern: str, text: str) -> int:
    return len(set(m.group(0).lower() for m in re.finditer(rf"\b(?:{pattern})\b", text or "", re.I)))


def idea_type(o: Opportunity) -> str:
    """The idea's type from its title (weight 3), touchpoint (2) and play (1); company-wide wins when named."""
    if re.search(rf"\b(?:{TYPES[0][2]})\b", f"{o.title} {o.flowcode_play}", re.I):
        return "company_wide"
    best, best_score = "online_promo", 0
    for t, _, pat, _ in TYPES[1:]:
        s = 3 * _hits(pat, o.title) + 2 * _hits(pat, o.touchpoint) + _hits(pat, o.flowcode_play)
        if s > best_score:
            best, best_score = t, s
    return best


# US venues and "City, ST" places (case-sensitive state codes after a comma)
_US_VENUES = re.compile(r"\b(?:equip expo(?:sition)?|las vegas|louisville)\b", re.I)
_US_STATE = re.compile(r",\s(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|"
                       r"NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\b")


def _regions_in(text: str) -> set[str]:
    us = _US_RETAILERS.search(text) or _US_VENUES.search(text) or _US_STATE.search(text)
    return region_tags(text) | ({"us"} if us else set())


def idea_regions(o: Opportunity) -> set[str]:
    """Regions named in the title and touchpoint. When those span both the US and Europe, the touchpoint decides if it
    names one side ("Equip Exposition booths" for "the next Equip Expo or GaLaBau"), else the claims do ("showrooms
    (US and EU)" for a New Hampshire dealer)."""
    regions = _regions_in(f"{o.title} {o.touchpoint}")
    if {"us", "eu"} <= regions:
        tp = _regions_in(o.touchpoint)
        if "us" in tp and "eu" not in tp:
            return {"us"}
        if "eu" in tp and "us" not in tp:
            return regions - {"us"}
        claims = _regions_in(o.whats_happening)
        if "us" in claims and "eu" not in claims:
            return {"us"}
        if "eu" in claims and "us" not in claims:
            return regions - {"us"}
    return regions


def _person_regions(p: RosterPerson) -> set[str]:
    return region_tags(f"{p.title} {p.region or ''}")


def _rank(people: list[tuple[RosterPerson, int, int]]) -> RosterPerson | None:
    """(person, keyword strength, region overlap): confidence, then region fit, then strength, then newest."""
    if not people:
        return None
    people.sort(key=lambda x: (-_CONF[x[0].confidence], -x[2], x[0].provider == "apollo", -x[1],
                               -(x[0].source_date.toordinal() if x[0].source_date else 0)))
    return people[0][0]


_CEO = re.compile(r"\b(?:ceo|chief executive|president|founder)\b", re.I)


def related_people(o: Opportunity, roster: list[RosterPerson], limit: int = 4) -> list[RosterPerson]:
    """Everyone in the roster whose title fits the idea type (and whose region doesn't clash), best fit first; the
    CEO only for company-wide ideas. The owner is not repeated here."""
    t = idea_type(o)
    kws = next(k for name, _, _, k in TYPES if name == t)
    regions = idea_regions(o)
    owner = o.owner.person.name if o.owner is not None and o.owner.person is not None else None
    out = []
    for p in roster:
        if p.name == owner or (t != "company_wide" and _CEO.search(p.title)):
            continue
        pr = _person_regions(p)
        if pr and regions and not (pr & regions):
            continue
        s = _strength(p.title, kws)
        if s:
            out.append((s, _CONF[p.confidence], p))
    out.sort(key=lambda x: (-x[0], -x[1]))
    return [p for _, _, p in out[:limit]]


def pick_owner(o: Opportunity, roster: list[RosterPerson]) -> Owner:
    t = idea_type(o)
    role, kws = next((r, k) for name, r, _, k in TYPES if name == t)
    regions = idea_regions(o)

    def fits(p):  # (region fit, allowed): a person from another region is never used
        pr = _person_regions(p)
        if pr and not regions:
            return -1, True  # a regional lead is a narrower fit for an idea with no region
        if not pr or not regions:
            return 0, True
        overlap = len(pr & regions)
        # regions the person covers beyond the idea's make them a narrower fit ("DACH" for an EU-wide idea); so does
        # covering only part of an idea that spans the US and Europe
        missing = len({"eu", "us"} & regions - pr)
        return (overlap - 0.5 * len(pr - regions) - 0.5 * missing, True) if overlap else (0, False)

    typed = []
    for p in roster:
        s = _strength(p.title, kws)
        overlap, ok = fits(p)
        if s and ok:
            typed.append((p, s, overlap))
    in_region = [x for x in typed if x[2] > 0]  # a partial regional fit (0 or less) waits for the no-region tier
    pick = _rank(in_region)
    if pick:
        return Owner(role=role, idea_type=t, person=pick, reason=f"{t.replace('_', ' ')} idea, same region")
    if regions & {"eu", "us"}:
        gm_kws = _US_MARKETING if "us" in regions else _GM  # a US idea: US marketing or the NA GM
        regional = []
        for p in roster:
            overlap, _ = fits(p)
            s = _strength(p.title, gm_kws)
            if s and overlap >= 1:  # the regional lead must cover the idea's whole region
                regional.append((p, s, overlap))
        pick = _rank(regional)
        if pick:
            label = "US marketing / North America GM" if gm_kws is _US_MARKETING else "regional general manager"
            return Owner(role=role, idea_type=t, person=pick, reason=f"{'US' if 'us' in regions else 'EU'} idea: "
                                                                    f"{label}")
    pick = _rank(typed)
    if pick:
        return Owner(role=role, idea_type=t, person=pick, reason=f"{t.replace('_', ' ')} idea")
    if regions == {"us"}:  # a US idea with no US person: the US role, never a person from another region
        return Owner(role=f"US {role[0].lower()}{role[1:]}", idea_type=t, reason="US idea, no US person found: role only")
    return Owner(role=role, idea_type=t, reason="no matching person found: role only")


# "Ask the Head of E-commerce to ...", or a name this rewrite put there before ("Ask Freya Z. (Digital ...) to ...")
_ASK = re.compile(r"\b([Aa])sk (?:the (?P<role>[^.;]+?)|(?P<named>[A-Z][^.;()]*?\.? \([^()]+\)))"
                  r"(?=\s+(?:to|which|whether|how|if|when|what|who|for|about)\b)")
_LEADISH = re.compile(r"(?:lead|director|management|crm)$")


def _short(name: str) -> str:
    return re.sub(r"\b(\w)\*+\w*$", r"\1.", name or "")


def owner_next_step(step: str, owner: Owner | None) -> str:
    """The next step addresses the idea's owner from the roster ("Ask Freya Z. (Digital Marketing Manager) to ..."),
    never a role the model made up ("the Head of E-commerce"); with no named person, the owner role, said plainly."""
    if not step or owner is None:
        return step
    if owner.person is not None:
        who = f"{_short(owner.person.name)} ({owner.person.title})"
    else:
        role = re.sub(r"^us ", "US ", owner.role.lower().replace(" / ", " or "))
        who = f"the {role}{'' if _LEADISH.search(role) else ' lead'} (no named person yet)"
    return _ASK.sub(lambda m: f"{m.group(1)}sk {who}", step, count=1)
