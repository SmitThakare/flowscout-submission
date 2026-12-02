"""account_intel: campaigns, people to contact and partners, from verified signals only.

One cheap-model parse drafts all three. Code owns everything that must be true: signal ids must exist;
campaign dates must be stated next to a start/end cue (or, for a launch or event start, be the source's
publish date); a contact's name must appear verbatim in a verified quote of a cited signal, with the title
in the same sentence (quote or cached page text), the org in the text and the org one of the company, its
parent or a partner; emails and phone numbers are stripped; status and pitch window are computed from `today`.
"""
import re
from datetime import date
from urllib.parse import urlparse

from pydantic import BaseModel

from flowscout.account import (campaign_status, contact_is_stale, find_date_ranges, person_title_mentions,
                               pitch_window)
from flowscout.config import CHEAP_MODEL
from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.models import (BuyingRole, Campaign, CampaignKind, Company, Contact, Partner, PartnerRole,
                              Signal)
from flowscout.nodes.source_check import _date_patterns
from flowscout.scoring import is_weak_source
from flowscout.text import normalize, quote_in_text

SYSTEM = """You build an account plan for a Flowcode sales rep from one company's verified signals.
Use ONLY the signals given; never add facts, dates, names or titles from memory.

campaigns: marketing campaigns, sales, launches, sponsorships, events, community programs or always-on \
programs. Each cites at least one signal id. start/end only when a cited signal states them in its text \
(next to words like from, starts, through, until, ends); otherwise null. channels: where it runs (retail, \
social, TV, events...).

contacts: consider every signal, whatever its channel; the "Contact candidates" list marks quotes where a name \
sits next to a title. Public, work-related people only (press-release quotes, news interviews, conference speaker \
pages, company leadership pages), at the company, its parent or its agencies and partners. A contact's \
name, title and org must be written in the cited signal's quote, the name and title in the same sentence, \
copied exactly. Never emails, phone numbers, personal profiles or guessed details. buying_role is one of: \
marketing (CMO, VP/Head of Marketing, Brand Director), channel_retail (channel, retail partnerships, \
dealer development), partnerships (partnerships, sponsorships), ecommerce_crm (e-commerce, DTC, CRM, \
growth), regional_gm (regional general managers), product (product marketing), executive, agency (a person \
at an agency or partner, org = that firm), other. relevance: one short line on why this person matters to \
Flowcode. region: the market they cover, only if the quote says so, else null.

partners: agencies, retailers, dealers, technology, media and sponsorship partners the company works \
with, from case studies and partnership signals; what_they_did in one sentence, each citing signal ids."""
USER = ("Company: {name}\nToday: {today}\n\nVerified signals (id | channel | date | claim | quote | url):\n{signals}\n\n"
        "Contact candidates (id | name and title as written):\n{candidates}\n")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# A phone number: +country code, or 3-3-4 / 3-4 digit groups; never an ISO date or a year.
_PHONE = re.compile(r"(?<![\w-])(?:\+\d[\d\s().-]{7,}\d|\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}|\d{3}[\s.-]\d{4})(?![\w-])")
_SENTENCE = re.compile(r"(?<=[.!?])(?<!\b[A-Z]\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\bInc\.)"
                       r"(?<!\bCo\.)(?<!\bJr\.)(?<!\bSr\.)\s+|\n+")
_START_BEFORE = re.compile(r"(?:from|starts?|starting|begins?|launch(?:es|ed|ing)?|opens?|kicks off|runs)"
                           r"\s+(?:on |the )?$")
_END_BEFORE = re.compile(r"(?:through|thru|until|till|ends?|ending|closes?|runs to|to|-)\s*(?:on |by |the )?$")


class CampaignDraft(BaseModel):
    name: str
    kind: CampaignKind
    start: date | None
    end: date | None
    channels: list[str]
    signal_ids: list[str]


class ContactDraft(BaseModel):
    name: str
    title: str
    org: str
    region: str | None
    focus: str
    buying_role: BuyingRole
    signal_ids: list[str]
    relevance: str


class PartnerDraft(BaseModel):
    name: str
    role: PartnerRole
    what_they_did: str
    signal_ids: list[str]


class AccountDraft(BaseModel):
    campaigns: list[CampaignDraft]
    contacts: list[ContactDraft]
    partners: list[PartnerDraft]


def _line(s: Signal) -> str:
    when = s.source.date.isoformat() if s.source.date else "undated"
    return f"{s.id} | {s.channel} | {when} | {s.claim} | {s.source.quote} | {s.source.url}"


def _candidates(signals: list[Signal]) -> str:
    """Signals of any channel whose quote or claim puts a name next to a title: the model's contact leads."""
    rows = []
    for s in signals:
        found = list(dict.fromkeys(person_title_mentions(s.source.quote) + person_title_mentions(s.claim)))
        if found:
            rows.append(f"{s.id} | {'; '.join(found[:3])}")
    return "\n".join(rows) or "(none)"


def segments(text: str) -> list[str]:
    """Sentences and lines of a text."""
    return [s for s in _SENTENCE.split(text or "") if s.strip()]


def _strip_contact_data(text: str) -> str:
    """Drop any sentence that carries an email address or phone number."""
    kept = [s for s in _SENTENCE.split(text.strip()) if not (_EMAIL.search(s) or _PHONE.search(s))]
    return " ".join(kept).strip()


def _has(phrase: str, text: str) -> bool:
    """The phrase appears verbatim (markdown/quote tolerant) and on word boundaries."""
    p = normalize(phrase)
    return bool(p) and quote_in_text(phrase, text) and bool(
        re.search(rf"(?<!\w){re.escape(p)}(?!\w)", normalize(text)))


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _name_key(name: str) -> str:
    """Normalized name without middle initials: "Jane A. Doe" and "Jane Doe" are the same person."""
    return " ".join(t for t in _norm(name).split() if len(t) > 1)


def _span_stated(d: date, field: str, name: str, cited: list[Signal], today: date) -> bool:
    """Ranges and partial dates ("Jan 6-9", "Oct 20", "June 23 through July 8"): a range states both its start
    and its end; a single date follows the same start/end cue rules as a full date."""
    nname = _norm(name)
    for s in cited:
        for text in (s.claim, s.source.quote):
            for seg in segments(text):
                n = normalize(seg)
                for sp in find_date_ranges(n, s.source.date, today):
                    if sp.end is not None:
                        if d == (sp.start if field == "start" else sp.end):
                            return True
                    elif d == sp.start:
                        before = n[max(0, sp.pos - 30):sp.pos]
                        is_end = bool(_END_BEFORE.search(before))
                        if field == "end" and is_end:
                            return True
                        if field == "start" and not is_end and (
                                _START_BEFORE.search(before) or (nname and nname in _norm(n))):
                            return True
    return False


def _derived_range(name: str, cited: list[Signal], today: date) -> tuple[date, date] | None:
    """A range in a sentence that names the campaign, for a campaign the model left without dates."""
    nname = _norm(name)
    for s in cited:
        for text in (s.claim, s.source.quote):
            for seg in segments(text):
                if nname and nname in _norm(seg):
                    for sp in find_date_ranges(normalize(seg), s.source.date, today):
                        if sp.end is not None:
                            return sp.start, sp.end
    return None


def _date_stated(d: date, field: str, name: str, kind: str, cited: list[Signal], today: date) -> bool:
    """A start/end date is kept only if the source's publish date is a launch/event start, or it is written in
    a sentence of a cited claim or quote right after a start (from, starts, begins, launches, opens, kicks
    off, runs) or end (through, until, ends, closes, runs to, to, -) cue, or, for a start, in a sentence
    that names the campaign."""
    if field == "start" and kind in ("launch", "event") and any(s.source.date == d for s in cited):
        return True
    pats = [re.compile(rf"(?<![\w-]){p}(?![\w-])") for p in _date_patterns(d)[:3]]  # day precision only
    cue = _START_BEFORE if field == "start" else _END_BEFORE
    nname = _norm(name)
    for s in cited:
        for text in (s.claim, s.source.quote):
            for seg in segments(text):
                n = normalize(seg)
                for p in pats:
                    for m in p.finditer(n):
                        before = n[max(0, m.start() - 30):m.start()]
                        is_end = bool(_END_BEFORE.search(before))
                        if field == "end" and is_end:
                            return True
                        if field == "start" and not is_end and (
                                _START_BEFORE.search(before) or (nname and nname in _norm(n))):
                            return True
    return _span_stated(d, field, name, cited, today)


def _page_text(sig: Signal, deps: Deps) -> str:
    try:
        page = deps.cache.get(sig.source.url)
    except Exception:  # noqa: BLE001
        return ""
    return f"{page.text}\n{page.full_text}" if page is not None else ""


def _campaigns(drafts: list[CampaignDraft], by_id: dict[str, Signal], today: date, notes: list[str]) -> list[Campaign]:
    out: list[Campaign] = []
    dropped = date_dropped = 0
    for d in drafts:
        ids = [i for i in dict.fromkeys(d.signal_ids) if i in by_id]
        name = _strip_contact_data(d.name)
        if not ids or not name:
            dropped += 1
            continue
        cited = [by_id[i] for i in ids]
        start = d.start if d.start and _date_stated(d.start, "start", name, d.kind, cited, today) else None
        end = d.end if d.end and _date_stated(d.end, "end", name, d.kind, cited, today) else None
        if d.start is None and d.end is None:
            start, end = _derived_range(name, cited, today) or (None, None)
        if start and end and end < start:
            start = end = None
        if (start, end) != (d.start, d.end):
            date_dropped += 1
        dates = [s.source.date for s in cited if s.source.date]
        out.append(Campaign(id=f"camp-{len(out) + 1}", name=name, kind=d.kind, start=start, end=end,
                            channels=d.channels, signal_ids=ids, latest_source=max(dates) if dates else None))
    out = [c.model_copy(update={"status": campaign_status(c, today), "pitch_window": pitch_window(c, out, today)})
           for c in out]
    if dropped:
        notes.append(f"account_intel:campaign_dropped:{dropped}")
    if date_dropped:
        notes.append(f"account_intel:campaign_date_dropped:{date_dropped}")
    return out


def _org_allowed(org: str, allowed: list[str]) -> bool:
    o = _norm(org)
    return bool(o) and any(o == a or o in a or a in o for a in map(_norm, allowed) if a)


LABEL_LINE_WORDS = 6  # a leadership-page name line: just the name (and maybe a few words)
ORG_WINDOW = 300


def _label_neighbor(text: str, name: str) -> list[str]:
    """Leadership-page layout ("Jane Doe" newline "VP Marketing"): for a short line holding the name, the next
    non-empty line, else the previous non-empty one. Never a line beyond a blank, never within a sentence."""
    lines = (text or "").split("\n")
    out = []
    for i, line in enumerate(lines):
        if _has(name, line) and len(line.split()) <= LABEL_LINE_WORDS:
            for j in (i + 1, i - 1):
                if 0 <= j < len(lines) and lines[j].strip():
                    out.append(lines[j])
                    break
    return out


def _near_chars(name: str, org: str, text: str) -> bool:
    n, o, nm = normalize(text), normalize(org), normalize(name)
    return bool(o and nm) and any(o in n[max(0, m.start() - ORG_WINDOW):m.end() + ORG_WINDOW]
                                  for m in re.finditer(re.escape(nm), n))


def _own_domain(url: str, company: Company | None) -> bool:
    """The page is on the company's (or its parent's) own domain."""
    if company is None:
        return False
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if company.domain and (host == company.domain or host.endswith("." + company.domain)):
        return True
    labels = host.split(".")
    label = labels[-2] if len(labels) >= 2 else host
    return any(label == re.sub(r"[^a-z0-9]", "", n.lower()) for n in (company.name, company.parent) if n)


def _supports(d: ContactDraft, name: str, title: str, s: Signal, deps: Deps,
              company: Company | None = None, own_org: bool = False) -> tuple[bool, bool]:
    """(supports, region_stated): the signal's verified quote holds the name; the title is in a sentence with
    the name (or on the next line of a leadership page); the org is in the quote, within 300 characters of
    the name in the page text, or (for the company or its parent) the page is on their own domain."""
    quote = s.source.quote
    if not s.source.verified_via or not _has(name, quote):
        return False, False
    page = _page_text(s, deps)
    q_near = [g for g in segments(quote) if _has(name, g)]
    p_near = [g for g in segments(page) if _has(name, g)]
    near = q_near + p_near
    if not any(_has(title, g) for g in near + _label_neighbor(quote, name) + _label_neighbor(page, name)):
        return False, False
    if not (_has(d.org, quote) or any(_has(d.org, g) for g in p_near) or _near_chars(name, d.org, page)
            or (own_org and _own_domain(s.source.url, company))):
        return False, False
    region = bool(d.region) and (_has(d.region, quote) or any(_has(d.region, g) for g in near))
    return True, region


def _contacts(drafts: list[ContactDraft], by_id: dict[str, Signal], deps: Deps, today: date,
              allowed_orgs: list[str], notes: list[str], company: Company | None = None) -> list[Contact]:
    merged: dict[str, Contact] = {}
    dropped = 0
    for d in drafts:
        name = re.sub(r"\s+", " ", d.name).strip()
        title = re.sub(r"\s+", " ", _strip_contact_data(d.title)).strip()
        support: list[Signal] = []
        region_ok = False
        own_org = company is not None and _org_allowed(d.org, [x for x in (company.name, company.parent) if x])
        if (len(name.split()) >= 2 and not re.search(r"[@\d]", name) and title
                and _org_allowed(d.org, allowed_orgs)):
            for i in dict.fromkeys(d.signal_ids):
                s = by_id.get(i)
                ok, reg = _supports(d, name, title, s, deps, company, own_org) if s else (False, False)
                if ok:
                    support.append(s)
                    region_ok = region_ok or reg
        if not any(not is_weak_source(s.source.url) for s in support):  # a personal profile never stands alone
            dropped += 1
            continue
        new = Contact(name=name, title=title, org=d.org.strip(),
                      region=(_strip_contact_data(d.region or "") or None) if region_ok else None,
                      focus=_strip_contact_data(d.focus), buying_role=d.buying_role,
                      signal_ids=[s.id for s in support], relevance=_strip_contact_data(d.relevance))
        old = merged.get(_name_key(name))
        if old is None:
            merged[_name_key(name)] = new
            continue
        merged[_name_key(name)] = old.model_copy(update={
            "signal_ids": list(dict.fromkeys(old.signal_ids + new.signal_ids)),
            "region": old.region or new.region, "focus": old.focus or new.focus,
            "relevance": old.relevance or new.relevance,
            "buying_role": old.buying_role if old.buying_role != "other" else new.buying_role})
    out = []
    stale = 0
    for c in merged.values():
        seen = [by_id[i].source.date for i in c.signal_ids if by_id[i].source.date is not None]
        last = max(seen, default=None)
        is_stale = contact_is_stale(last, today)
        stale += is_stale
        out.append(c.model_copy(update={"last_seen": last, "stale": is_stale}))
    if dropped:
        notes.append(f"account_intel:contact_dropped:{dropped}")
    if stale:
        notes.append(f"account_intel:contact_stale:{stale}")
    return out


def _partners(drafts: list[PartnerDraft], by_id: dict[str, Signal], notes: list[str]) -> list[Partner]:
    out: list[Partner] = []
    dropped = 0
    for d in drafts:
        ids = [i for i in dict.fromkeys(d.signal_ids) if i in by_id]
        name = _strip_contact_data(d.name)
        if not ids or not name or any(_norm(name) == _norm(p.name) for p in out):
            dropped += 1
            continue
        out.append(Partner(name=name, role=d.role, what_they_did=_strip_contact_data(d.what_they_did),
                           signal_ids=ids, alternate_entry=d.role == "agency"))
    if dropped:
        notes.append(f"account_intel:partner_dropped:{dropped}")
    return out


def _link_agencies(contacts: list[Contact], partners: list[Partner]) -> tuple[list[Contact], list[Partner]]:
    """An agency contact belongs to the partner whose name matches the contact's org."""
    names: dict[str, list[str]] = {}
    linked = []
    for c in contacts:
        match = next((p for p in partners if c.buying_role == "agency" and _norm(c.org)
                      and (_norm(c.org) in _norm(p.name) or _norm(p.name) in _norm(c.org))), None)
        if match is not None:
            c = c.model_copy(update={"partner": match.name})
            if not c.stale:
                names.setdefault(match.name, []).append(c.name)
        linked.append(c)
    return linked, [p.model_copy(update={"contact_names": names.get(p.name, [])}) for p in partners]


def account_intel(state: RunState, deps: Deps, today: date | None = None) -> dict:
    today = today or date.today()
    signals = state.get("signals") or []
    if not signals:
        return {"campaigns": [], "contacts": [], "partners": []}
    by_id = {s.id: s for s in signals}
    company = state.get("company")
    draft = deps.llm.parse(
        model=CHEAP_MODEL, system=SYSTEM,
        user=USER.format(name=company.name if company else "the company", today=today.isoformat(),
                         signals="\n".join(_line(s) for s in signals), candidates=_candidates(signals)),
        schema=AccountDraft)
    notes: list[str] = []
    campaigns = _campaigns(draft.campaigns, by_id, today, notes)
    partners = _partners(draft.partners, by_id, notes)
    allowed_orgs = [x for x in [company.name if company else None, company.parent if company else None,
                                *[p.name for p in partners]] if x]
    contacts = _contacts(draft.contacts, by_id, deps, today, allowed_orgs, notes, company)
    contacts, partners = _link_agencies(contacts, partners)
    out: dict = {"campaigns": campaigns, "contacts": contacts, "partners": partners}
    if notes:
        out["errors"] = list(state.get("errors") or []) + notes
    return out
