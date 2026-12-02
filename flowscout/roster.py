"""Company-level people roster (Stage A), built once per run from two sources:

1. public people: account_intel's contacts, kept only with an allowed public source quoting them with their title
   (flowscout/people.py: press releases, newsroom/leadership pages, conference speaker pages, trade press; never
   LinkedIn or people-search sites);
2. Apollo People Search suggestions (optional, APOLLO_API_KEY): name + title only.

Apollo masks most last names ("Ryan Ko***g"). A masked name is unmasked only when exactly one public person has the
same first name, a last name that fits the mask, and a compatible title (a shared role word) or region. A name is never
guessed: an unmatched Apollo person is shown as "First L***" with provider "apollo".

Confidence (owner rule, Nov 29): verified ("confirmed, public source") = named with their title in an allowed public
source dated within 12 months (with or without Apollo); likely = Apollo-only or an older source. Only name, title, region, source/provider and date are stored.
"""
import re
from datetime import date

from flowscout.enrichment import EnrichedPerson
from flowscout.models import Contact, RosterPerson
from flowscout.people import person_evidence

# tag -> (pattern, parent tag)
_REGIONS: list[tuple[str, str, str | None]] = [
    ("france", r"france|french|top 14|ligue nationale de rugby|lnr", "eu"),
    ("dach", r"dach|germany|german|austria|switzerland", "eu"),
    ("uk", r"uk|united kingdom|britain|british", "eu"),
    ("italy", r"italy|italian", "eu"),
    ("spain", r"spain|spanish", "eu"),
    ("portugal", r"portugal", "eu"),
    ("nordics", r"nordics?|sweden|norway|denmark|finland", "eu"),
    ("benelux", r"benelux|bnl|netherlands|belgium", "eu"),
    ("iberia", r"iberia", "eu"),
    ("ireland", r"ireland|irish", "eu"),
    ("poland", r"poland|polish", "eu"),
    ("romania", r"romania", "eu"),
    ("eu", r"europe|european|eu|emea|galabau|ifa", None),
    # outside the EU and the US: a person tagged only with these never owns an EU or US idea
    ("turkey", r"turkey|türkiye|turkiye", None),
    ("russia", r"russia|ru", None),
    ("taiwan", r"taiwan", "apac"),
    ("china", r"china|chinese|mainland", "apac"),
    ("korea", r"korea|korean", "apac"),
    ("japan", r"japan|japanese", "apac"),
    ("australia", r"australia|anz|new zealand", "apac"),
    ("india", r"india", "apac"),
    ("apac", r"apac|asia|asia-pacific", None),
    ("latam", r"latam|latin america|brazil|mexico", None),
    ("mena", r"mena|middle east|uae|saudi", None),
]
_US = re.compile(r"\b(?:U\.S\.|US|USA)\b|\b(?:united states|north america|americas|na)\b", re.I)
_LABELS = {"france": "France", "dach": "DACH", "uk": "UK", "italy": "Italy", "spain": "Spain", "portugal": "Portugal",
           "nordics": "Nordics", "benelux": "Benelux", "iberia": "Iberia", "ireland": "Ireland", "poland": "Poland",
           "romania": "Romania", "eu": "Europe", "us": "US", "turkey": "Turkey", "russia": "Russia",
           "taiwan": "Taiwan", "china": "China", "korea": "Korea", "japan": "Japan", "australia": "Australia",
           "india": "India", "apac": "APAC", "latam": "LATAM", "mena": "MENA"}
_MASK = re.compile(r"^([A-Za-zÀ-ÿ'-]*)\*+([A-Za-zÀ-ÿ'-]*)$")
# words that carry a title's meaning (shared by two titles of the same job)
_TITLE_WORDS = {"general", "manager", "marketing", "channel", "dealer", "sales", "product", "brand", "digital",
                "commerce", "ecommerce", "events", "event", "partnerships", "director", "ceo", "chief", "president",
                "operations", "crm", "retail", "distributor", "growth", "communications", "engineering", "compliance"}


def region_tags(text: str) -> set[str]:
    out = set()
    for tag, pat, parent in _REGIONS:
        if re.search(rf"\b(?:{pat})\b", text or "", re.I):
            out.add(tag)
            if parent:
                out.add(parent)
    if _US.search(text or ""):
        out.add("us")
    return out


def region_label(text: str) -> str | None:
    tags = region_tags(text)
    specific = [_LABELS[t] for t, _, parent in _REGIONS if t in tags and parent]
    broad = [_LABELS[t] for t, _, parent in _REGIONS if t in tags and not parent and t != "eu" and t != "apac"]
    if specific or broad:
        return ", ".join(specific + broad + (["US"] if "us" in tags else []))
    if "eu" in tags:
        return "Europe" + (", US" if "us" in tags else "")
    if "apac" in tags:
        return "APAC"
    return "US" if "us" in tags else None


_ORG_NOISE = {"group", "inc", "ltd", "llc", "ab", "co", "corp", "corporation", "company", "technology", "technologies",
              "beijing", "the", "gmbh", "sa", "plc", "holdings", "international", "global"}


def same_org(org: str, company: str | None, domain: str | None = None) -> bool:
    """True when a contact's org is the company itself (or a unit of it), not a partner, agency or sponsor."""
    if not org or not company:
        return True
    words = lambda s: {w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in _ORG_NOISE and len(w) > 1}  # noqa
    root = (domain or "").lower().removeprefix("www.").split(".")[0]
    return bool(words(org) & words(company)) or (bool(root) and root in org.lower().replace(" ", ""))


def masked_parts(name: str) -> tuple[str, str, str] | None:
    """("Ryan", "Ko", "g") for "Ryan Ko***g"; None when the name isn't masked."""
    parts = name.split()
    if len(parts) < 2:
        return None
    m = _MASK.match(parts[-1])
    return (" ".join(parts[:-1]), m.group(1), m.group(2)) if m else None


def display_name(name: str) -> str:
    """"Ryan K***" for a masked "Ryan Ko***g"; an unmasked name is unchanged."""
    mp = masked_parts(name)
    if mp is None:
        return name
    first, prefix, suffix = mp
    initial = (prefix or suffix or "")[:1].upper()
    return f"{first} {initial}***" if initial else f"{first} ***"


def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", (title or "").lower()) if w in _TITLE_WORDS}


def _compatible(a_title: str, b_title: str) -> bool:
    shared_words = _words(a_title) & _words(b_title) - {"manager", "director"}  # too generic on their own
    return bool(shared_words) or bool(region_tags(a_title) & region_tags(b_title))


def unmask(p: EnrichedPerson, public: list[RosterPerson]) -> RosterPerson | None:
    """The one public person this masked Apollo suggestion is, or None (no match, or more than one)."""
    mp = masked_parts(p.name)
    if mp is None:
        return None
    first, prefix, suffix = mp
    fits = []
    for q in public:
        parts = q.name.split()
        if len(parts) < 2 or " ".join(parts[:-1]).lower() != first.lower():
            continue
        last = parts[-1].lower()
        if len(last) <= len(prefix) + len(suffix) or not last.startswith(prefix.lower()) \
                or not last.endswith(suffix.lower()):
            continue
        if _compatible(p.title, q.title):
            fits.append(q)
    return fits[0] if len(fits) == 1 else None


def _clean_quote(q: str) -> str:
    return re.sub(r"\s+([,.;:!?])", r"\1", " ".join((q or "").split()))


LIKELY_MAX_DAYS = 730
CONFIRMED_MAX_DAYS = 365


def public_confidence(p: RosterPerson, today: date) -> RosterPerson:
    """Confirmed when an allowed public source names them with their title within 12 months; Apollo-only stays likely.
    Also re-applies the rule to rosters saved before it."""
    if p.provider == "apollo" or not p.source_url or p.source_date is None:
        return p
    conf = "verified" if (today - p.source_date).days <= CONFIRMED_MAX_DAYS else "likely"
    return p.model_copy(update={"confidence": conf})


def _aged(p: RosterPerson, today: date) -> RosterPerson | None:
    """A public person from an earlier run, re-dated against today: verified only within 12 months, kept up to 24."""
    if p.provider == "apollo" or p.source_date is None or not p.source_url:
        return None
    age = (today - p.source_date).days
    if age > LIKELY_MAX_DAYS:
        return None
    return public_confidence(p.model_copy(update={"provider": "public"}), today)


def build_roster(contacts: list[Contact], by_id: dict, company_domain: str | None, apollo: list[EnrichedPerson],
                 today: date, company: str | None = None, known: list[RosterPerson] = ()) -> list[RosterPerson]:
    """`known`: public people from earlier runs of the same company (the roster is per company, not per run)."""
    public: list[RosterPerson] = []
    for c in contacts:
        if c.stale or any(p.name == c.name for p in public):
            continue
        if c.partner or c.buying_role == "agency" or not same_org(c.org, company, company_domain):
            continue  # a partner's, agency's or sponsor's person is not the company's own
        ev = person_evidence(c, by_id, company_domain, today)
        if ev is None:
            continue
        public.append(RosterPerson(name=c.name, title=c.title, region=c.region or region_label(c.title),
                                   source_url=ev["url"], source_date=ev["date"], provider="public",
                                   confidence=ev["confidence"], quote=_clean_quote(ev["quote"])))
        public[-1] = public_confidence(public[-1], today)
    for k in known:  # this run's own evidence wins; an earlier run adds people it didn't find
        aged = _aged(k, today)
        if aged is not None and not any(p.name.lower() == aged.name.lower() for p in public):
            public.append(aged)
    out = list(public)
    seen = {(p.name.lower(), p.title.lower()) for p in out}
    for a in apollo:
        match = unmask(a, public)
        if match is None and masked_parts(a.name) is None:  # Apollo gave the full name: the same public person?
            match = next((q for q in public if q.name.lower() == a.name.lower()), None)
        if match is not None:
            i = out.index(match) if match in out else -1
            if i >= 0 and out[i].provider == "public":
                region = out[i].region or region_label(a.title)
                out[i] = out[i].model_copy(update={"provider": "public+apollo", "region": region})
            continue
        name = display_name(a.name)
        key = (name.lower(), a.title.lower())
        if key in seen or not a.title.strip():
            continue
        seen.add(key)
        out.append(RosterPerson(name=name, title=a.title, region=region_label(a.title), source_date=a.date,
                                provider="apollo", confidence="likely"))
    return out
