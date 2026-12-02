"""Account-plan rules computed by code, never by the model: campaign status and pitch window, contact
freshness, and which contact fits which opportunity."""
import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from flowscout.models import BuyingRole, Campaign, CampaignStatus, Contact, Opportunity

RECENT_DAYS = 90
PLAN_LEAD_DAYS = 60
STALE_MONTHS = 24  # leadership roles change slowly and public mentions are rare


def campaign_status(c: Campaign, today: date) -> CampaignStatus:
    """live / upcoming / recent (ended <= 90 days ago) / past. recent and past need a stated end date: a
    campaign that started but has no stated end is unknown ("started <date>, end not stated"), as is one
    with no dates. always_on is live. A campaign whose newest cited source is over 12 months old is past: an old
    article can't show it is still running (rubric R8)."""
    from flowscout.config import MAX_SOURCE_AGE_DAYS

    stated_current = c.end is not None and c.end >= today  # an end date stated in the text beats an old page date
    if c.latest_source is not None and (today - c.latest_source).days > MAX_SOURCE_AGE_DAYS and not stated_current:
        return "past"
    if c.kind == "always_on":
        return "live"
    if c.start is not None and c.start > today:
        return "upcoming"
    if c.end is None:
        return "unknown"
    if c.end >= today:
        return "live"
    return "recent" if (today - c.end).days <= RECENT_DAYS else "past"


def refresh_campaigns(campaigns: list[Campaign], today: date) -> list[Campaign]:
    """Status and pitch window as of `today`: what the brief and web page show. The stored values are only
    a cache from the run date and go stale."""
    return [c.model_copy(update={"status": campaign_status(c, today), "pitch_window": pitch_window(c, campaigns, today)})
            for c in campaigns]


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\b(?:19|20)\d{2}\b", "", name.lower())).strip()


def _add_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + years, day=28)


_RECURRING = re.compile(r"(?i:\b(?:black friday|cyber monday|prime day|spring sale|summer sale|holiday sale|"
                        r"equip expo(?:sition)?)\b)|\b(?:CES|IFA)\b")
_BIENNIAL_EVENT = re.compile(r"\bgalabau\b", re.IGNORECASE)
_EDITION_KINDS = ("sale", "event", "launch", "sponsorship")


def is_recurring(c: Campaign) -> bool:
    return c.kind in _EDITION_KINDS and bool(
        _RECURRING.search(c.name) or (c.kind == "event" and _BIENNIAL_EVENT.search(c.name)))


def pitch_window(c: Campaign, campaigns: list[Campaign], today: date) -> str:
    """Use sourced future dates first. Estimate repeat editions only from a known or observed cadence."""
    status = campaign_status(c, today)
    if status == "upcoming":
        return f"Pitch now — starts {c.start.isoformat()}"
    key = _key(c.name)
    starts = sorted({x.start for x in campaigns if x.start and x.kind == c.kind and _key(x.name) == key})
    confirmed = next((start for start in starts if start > today), None)
    if confirmed and confirmed != c.start:
        return f"Plan for the confirmed next edition on {confirmed.isoformat()}."
    if is_recurring(c):
        if status == "live" and c.kind != "always_on":
            return "Live now — pitch for the follow-up"
        if status in ("recent", "past") and c.start is not None:
            cadence = 2 if c.kind == "event" and _BIENNIAL_EVENT.search(c.name) else 1
            nxt = _add_year(max(starts, default=c.start), cadence)
            while nxt < today:
                nxt = _add_year(nxt, cadence)
            plan_by = nxt - timedelta(days=PLAN_LEAD_DAYS)
            by = "pitch now" if plan_by <= today else f"pitch by {plan_by.isoformat()}"
            return f"Next edition expected around {nxt.strftime('%B %Y')} (estimate) — {by}"
    years = sorted({s.year for s in starts})
    intervals = {b - a for a, b in zip(years, years[1:])}
    if not key or status not in ("recent", "past") or len(intervals) != 1:
        return ""
    cadence = intervals.pop()
    nxt = max(starts)
    while nxt < today:
        nxt = _add_year(nxt, cadence)
    plan_by = nxt - timedelta(days=PLAN_LEAD_DAYS)
    by = "pitch now" if plan_by <= today else f"plan by {plan_by.isoformat()}"
    return f"Next edition expected around {nxt:%B %Y} (estimate) — {by}"


_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MON = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?(?!\d)"
_DATE_SPAN = re.compile(
    rf"(?<![\w])({_MON})\.?\s+{_DAY}"
    rf"(?:\s*(?:-|–|—|to|through|thru|until)\s*(?:({_MON})\.?\s+)?{_DAY})?"
    rf"(?:,?\s+((?:19|20)\d{{2}})(?!\d))?")
SIX_MONTHS = 183


@dataclass(frozen=True)
class DateSpan:
    """A date or date range found in text. `end` is None for a single date; `pos` is where it starts."""
    start: date
    end: date | None
    pos: int


_FUTURE = re.compile(r"\b(will|runs|run|is|are|takes place|upcoming|join|visit|coming|starts|begins|opens|"
                     r"kicks off|through|until|ends)\b")
_PAST = re.compile(r"\b(showed|was|were|ran|brought|took place|recap|wrapped|last|earlier|debuted|unveiled|"
                   r"launched|announced|ended|closed|held)\b")


def _direction(text: str) -> str:
    """Tense of the sentence around a year-less date. Listings without a tense ("Equip Expo: Oct 20-23") are
    announcements, so they read forward; only past wording reads back."""
    t = text.lower()
    if _PAST.search(t) and not _FUTURE.search(t):
        return "past"
    return "future"


def _resolve(month: int, day: int, year: int | None, ref: date | None, today: date,
             direction: str = "nearest") -> date | None:
    """A full date from a month/day: the stated year, else a year chosen from the source date by tense — future
    wording ("runs", "will", "is") takes the first such date on or after the source, past wording ("showed",
    "ran", "was") the last one on or before it, otherwise the nearest; an undated source takes the run year
    only within six months of the run date."""
    try:
        if year is not None:
            return date(year, month, day)
        if ref is not None:
            cands = [date(y, month, day) for y in (ref.year - 1, ref.year, ref.year + 1)]
            if direction == "future":
                return min((d for d in cands if d >= ref), default=None)
            if direction == "past":
                return max((d for d in cands if d <= ref), default=None)
            return min(cands, key=lambda d: abs((d - ref).days))
        d = date(today.year, month, day)
        return d if abs((d - today).days) <= SIX_MONTHS else None
    except ValueError:
        return None


def find_date_ranges(text: str, ref: date | None, today: date) -> list[DateSpan]:
    """Ranges and partial dates in a text: "Jan 6-9", "January 6-9, 2026", "September 4 to 8, 2026", "June 23
    through July 8", "Oct 20". A missing year comes from the cited source's date `ref` (or, undated, the run
    year when within six months of `today`). Text is matched case-insensitively."""
    out = []
    for m in _DATE_SPAN.finditer(text.lower()):
        m1, d1, m2, d2, yr = m.groups()
        month1 = _MONTHS[m1[:3]]
        month2 = _MONTHS[m2[:3]] if m2 else month1
        year = int(yr) if yr else None
        start_year = year - 1 if year and d2 and month2 < month1 else year
        direction = _direction(text)
        start = _resolve(month1, int(d1), start_year, ref, today, direction)
        if start is None:
            continue
        if not d2:
            out.append(DateSpan(start, None, m.start()))
            continue
        end = _resolve(month2, int(d2), year, ref, today, direction)
        if end is not None and end < start:
            end = _resolve(month2, int(d2), start.year + 1, None, today)
        if end is not None:
            out.append(DateSpan(start, end, m.start()))
    return out


_KEY = (r"(?:CEO|COO|CMO|CTO|CFO|GM|VP|SVP|EVP|President|Co-?[Ff]ounder|Founder|General Manager|Managing Director|"
        r"Director|Head of|Vice President|Chief|Manager|Lead|Officer)")
_NAME = r"[A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-z'’-]+(?: [A-Z][a-z'’-]+)?"
_PERSON_TITLE = re.compile(
    rf"{_NAME}(?:,| is| was| serves as)\s+(?:(?:the|a|an|its|their|our) )?(?:[A-Za-z&/-]+ ){{0,3}}?{_KEY}\b"
    rf"|{_KEY}\b(?: of [A-Z]\w+(?: [A-Z]\w+)?)?,?\s+{_NAME}")


def person_title_mentions(text: str) -> list[str]:
    """Cheap pre-filter for contact mining: snippets where a capitalized two/three-token name sits next to a
    title keyword. A hint for the model only; verification stays with the contact checks."""
    return [m.group(0) for m in _PERSON_TITLE.finditer(text or "")]


def looks_like_person_with_title(text: str) -> bool:
    return bool(person_title_mentions(text))


def _months_back(today: date, months: int) -> date:
    n = today.year * 12 + today.month - 1 - months
    year, month = n // 12, n % 12 + 1
    return date(year, month, min(today.day, calendar.monthrange(year, month)[1]))


def contact_is_stale(last_seen: date | None, today: date) -> bool:
    """No dated source, or the newest one is older than 24 months: the contact is hidden everywhere."""
    return last_seen is None or last_seen < _months_back(today, STALE_MONTHS)


def visible_contacts(contacts: list[Contact], today: date | None = None) -> list[Contact]:
    """What the brief, web page, rep kit and exports show: stale contacts stay in the run JSON only. With
    `today`, staleness is re-checked as of that day (a stored run ages)."""
    return [c for c in contacts if not c.stale and not (today and contact_is_stale(c.last_seen, today))]


_PARTNER = re.compile(r"sponsor|partnership|co-?market|\bleague\b|\bclub\b")
_RETAIL = re.compile(r"retail|shelf|\bstores?\b|dealer|showroom|home depot|lowe|best buy|amazon|walmart|costco|"
                     r"\baisle\b|display")
_CRM = re.compile(r"\bcrm\b|owner|registration|loyalty|e-?mail|\bsms\b|\bapp\b|e-?commerce|\bdtc\b|"
                  r"web ?store|online store|re-?order|subscription|account")


def role_for_opportunity(opp: Opportunity) -> BuyingRole:
    """The buying role that owns an opportunity's touchpoint: retail -> channel_retail, sponsorship ->
    partnerships, owner/CRM -> ecommerce_crm, otherwise marketing."""
    text = f"{opp.touchpoint} {opp.title}".lower()
    if _PARTNER.search(text) or opp.controlled_by == "partner":
        return "partnerships"
    if opp.controlled_by == "retailer" or _RETAIL.search(text):
        return "channel_retail"
    if _CRM.search(text):
        return "ecommerce_crm"
    return "marketing"


def best_contact(contacts: list[Contact], opp: Opportunity) -> Contact | None:
    """The best-fit non-stale contact: the opportunity's role first, then marketing, then an executive; the
    most recently seen, then the most sources, wins. Agencies are never an opportunity's contact."""
    live = [c for c in contacts if not c.stale and c.buying_role != "agency"]
    for role in dict.fromkeys([role_for_opportunity(opp), "marketing", "executive"]):
        pool = [c for c in live if c.buying_role == role]
        if pool:
            return max(pool, key=lambda c: (c.last_seen or date.min, len(c.signal_ids)))
    return None


def link_contacts(contacts: list[Contact], opps: list[Opportunity]) -> list[Contact]:
    """Copies of the contacts with opportunity_ids set: each opportunity gets its one best-fit contact."""
    ids: dict[int, list[str]] = {}
    for o in sorted(opps, key=lambda o: o.rank):
        c = best_contact(contacts, o)
        if c is not None:
            ids.setdefault(id(c), []).append(o.id)
    return [c.model_copy(update={"opportunity_ids": ids.get(id(c), [])}) for c in contacts]
