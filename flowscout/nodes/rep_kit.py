"""rep_kit: after rank, link each opportunity to its best-fit contact and write a rep kit for the top 3.

One strong-model call (effort medium). The model may only name visible contacts, campaigns and precedents
from this run and Flowcode products from the catalog. Code rejects a kit that declares anything else, and
checks the prose too: every capitalized multi-word name must be a known name (or in the opportunity's own
text), every number must come from the opportunity, its campaign, its estimate or its precedent, and the
greeting must be the contact.
"""
import re
from datetime import date

from pydantic import BaseModel

from flowscout.account import link_contacts, visible_contacts
from flowscout.catalog.build import _docs_proof, _pkey, _product_aliases
from flowscout.catalog.context import allowed_variants
from flowscout.catalog.knowledge import resolve_product
from flowscout.config import STRONG_MODEL
from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.models import Contact, EmailVariant, Objection, Opportunity, RepKit
from flowscout.nodes.account_intel import _norm, _strip_contact_data
from flowscout.nodes.ideate import _products

TOP_N = 3
MAX_BODY_WORDS = 110
SUBJECT_MAX = 80  # characters

SYSTEM = """You write a sales rep kit for Flowcode, for one opportunity at a time. Plain, specific, no hype.
Never use the words revolutionize, game-changer, unlock, leverage, synergy or seamless.

Per opportunity:
- For past or recent campaigns, propose a retrospective or ask about the next activation. When timing or placement rights are unknown, ask for confirmation before proposing deployment. If a QR or onboarding flow already exists, ask what it measures and propose a specific improvement to that flow.
- contact_name: the owner listed for that opportunity, or null when only a role is listed. Greet only the owner, by \
first name; when only a role is listed, open with "Hello," and no name.
- ONE email (email_subject, email_body) to that owner, written the way a thoughtful rep writes to one person they \
respect: warm, direct, plain words, no jargon. A draft a rep reviews before sending. At most 110 words, three short \
paragraphs after the greeting (separated by blank lines), no sign-off, no email addresses or phone numbers. Leave \
champion_subject and champion_body empty.
  Subject: short (under 9 words), about their current activity in plain words, e.g. "Navimow Pitch Ranking: turning \
rugby fans into garden leads". No full dates, no ™ or ®.
  Paragraph 1: their sourced activity in your own words, as someone who noticed it ("Congrats on the TOP 14 deal.", \
"I saw Seacoast matches..."); a month or year only where it helps; never open with a full date. Then, in one plain \
sentence, what that activity can't tell them yet (no claim about their business beyond the sources).
  Paragraph 2: the Flowcode play in plain words a marketer would use: a code or link on X opens a short page where \
people do Y, so the company learns Z. Describe products; no ™ or ®. Then one real Flowcode customer precedent in half a \
sentence with its result as given, from the precedent listed for that opportunity (name it in precedents_named; code \
adds the case-study link). When the precedent is "none", say there is no direct precedent yet.
  Paragraph 3: ONE question specific to this idea that names its own asset, partner, place or season, e.g. "which \
TOP 14 surfaces does Navimow control this season?" or "who would print and place the display?"; never a generic "can \
you see who scans today?". Then a soft, small ask to try it (one placement, one link or 1-2 dealers) with a natural \
time ("this spring", "this season", "at your next match", or a month), e.g. "would you try it at a single match this \
season?". At most these two questions. Keep the pilot's metric for the pilot field, not the email.
  No hype, at most one short friendly phrase. No generic meeting ask: never "a 20-minute call", "a quick call" or \
"book a meeting".
  No unsourced claims, no pricing, and no date that contradicts a source: never put a date on something the evidence \
says is undated. No hall, booth or stand numbers.
- talk_track: exactly 3 short bullets.
- objections: 2 or 3 {objection, answer} pairs.
- pilot: one sentence with a controllable placement, a customer action and a measurable outcome. Ask who owns the placement or data if unknown. Keep checkout access, cross-device identity, CRM deployment and revenue measurement out of the first phase unless confirmed.
Name only: the listed contacts, the listed campaigns, Flowcode products from the list, precedents from the \
list, the company and the facts in the opportunity line. Declare every campaign, product and precedent you \
name in campaigns_named, products_named and precedents_named. Use only numbers that appear in the \
opportunity line, a campaign or a precedent; invent no numbers, dates, people or partners."""
USER = """Company: {name}

Contacts (name | title | buying role):
{contacts}

Campaigns (name | status | pitch window):
{campaigns}

Flowcode products: {products}

Flowcode precedents (brand | result):
{precedents}

Opportunities (id | title | what's happening | Flowcode play | products | buyer role | next step | linked contact):
{opps}

Per opportunity: owner, dated activity, precedent and pilot ask:
{details}
"""


class RepKitDraft(BaseModel):
    opportunity_id: str
    contact_name: str | None
    email_subject: str
    email_body: str
    talk_track: list[str]
    objections: list[Objection]
    pilot: str
    campaigns_named: list[str]
    products_named: list[str]
    precedents_named: list[str]
    champion_subject: str = ""
    champion_body: str = ""


ObjectionDraft = Objection


class RepKitSet(BaseModel):
    kits: list[RepKitDraft]


_HYPE = re.compile(r"\b(?:revolutioni[sz]\w*|revolutionary|game[- ]chang\w*|unlock\w*|leverag\w*|synerg\w*|"
                   r"seamless\w*)\s*", re.I)


def clean(text: str) -> str:
    """Contact data and hype words removed (the word is deleted, not swapped); sentences re-capitalized."""
    text = _strip_contact_data(text)
    if not _HYPE.search(text):
        return text
    text = re.sub(r"\s+([,.;:!?])", r"\1", _HYPE.sub("", text)).strip()
    text = re.sub(r"\s{2,}", " ", text)
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)


_OPENING = re.compile(r"^((?:Hi|Hello|Dear)\b[^,.!?\n]{0,40},)\s*")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def paragraphs(body: str) -> str:
    """A body with no paragraph breaks, laid out like a person writes: the greeting on its own line, then the context
    (the first two sentences), the play and its proof, and the closing questions. A body with breaks is kept as is."""
    if "\n\n" in body or not body.strip():
        return body
    m = _OPENING.match(body)
    greeting, rest = (m.group(1), body[m.end():]) if m else ("", body)
    sentences = [s for s in _SENTENCE.split(rest.strip()) if s]
    n = len(sentences)
    while n and sentences[n - 1].endswith("?"):
        n -= 1
    head, asks = sentences[:n], sentences[n:]
    parts = [greeting, " ".join(head[:2]), " ".join(head[2:]), " ".join(asks)]
    return "\n\n".join(p for p in parts if p)


def _body(text: str) -> str:
    """Cleaned, at most 110 words, paragraph breaks kept (or added)."""
    out, n = [], 0
    for p in re.split(r"\n\s*\n", text or ""):
        words = clean(p).split()
        if words and n < MAX_BODY_WORDS:
            out.append(" ".join(words[:MAX_BODY_WORDS - n]))
            n += len(words)
    return paragraphs("\n\n".join(out))


# ---- prose grounding

_GREETING = re.compile(r"\b(?:Hi|Hello|Dear|Hey)\s+([A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)?)")
_CAPSEQ = re.compile(r"(?<![\w])[A-Z][\w®™'-]*(?:[ \t]+[A-Z][\w®™'-]*)+")
_ACRONYM = re.compile(r"[A-Z]{2,}[\u00ae\u2122]?")
_NUMBER = re.compile(r"(?<![\w.])\$?(\d[\d,]*(?:\.\d+)?)(?:\s?%|[KkMmBb]\b)?(?![\w-])")
_ANY_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_STOP = {"the", "a", "an", "in", "on", "at", "for", "we", "our", "your", "with", "this", "that", "it", "if", "and",
         "but", "so", "to", "by", "from", "as", "is", "can", "could", "would", "will", "hi", "hello", "dear",
         "hey", "thanks", "best", "worth", "pilot", "one", "they", "you", "i", "what", "how", "why", "when",
         "let", "happy", "quick", "short", "most", "many", "each", "every", "these", "those", "there", "then",
         "ask", "show", "tell", "thank", "send", "share", "offer", "propose", "invite", "bring", "start", "book",
         "which", "where", "whose", "who", "does", "do", "did", "are", "was", "were", "has", "have"}
# Retail-calendar names a pitch may use without a signal naming them.
RETAIL_CALENDAR = ["Black Friday", "Cyber Monday", "Prime Day", "Memorial Day", "Labor Day", "Father's Day",
                   "Mother's Day", "Spring Sale", "Holiday Season"]
_ALLOWED_WORDS = {"flowid", "flowids", "flowcode", "qr", "crm", "gs1", "dtc", "north", "america", "europe", "uk",
                  "us", "eu", "january", "february", "march", "april", "may", "june", "july", "august",
                  "september", "october", "november", "december", "monday", "tuesday", "wednesday", "thursday",
                  "friday", "saturday", "sunday"}


def _numbers(text: str) -> set[str]:
    return {m.replace(",", "") for m in _ANY_NUMBER.findall(text)}


def _in(phrase: str, allowed: str) -> bool:
    p = _norm(phrase)
    return bool(p) and f" {p} " in allowed


def _known(words: list[str], allowed: str) -> bool:
    rest = [w for w in words if _norm(w) not in _ALLOWED_WORDS]
    return not rest or _in(" ".join(rest), allowed) or _in(" ".join(words), allowed)


def _segmented(words: list[str], allowed: str, entities: set[str]) -> bool:
    """True when the words split into consecutive known pieces: "Navimow Black Friday" = "Navimow" + "Black
    Friday". A single-word piece must be a known entity (or an allowed word); longer pieces may also match the
    run's verified text, so an unknown person ("Mark Lee") never passes."""
    n = len(words)
    ok = [True] + [False] * n
    for i in range(n):
        if not ok[i]:
            continue
        for j in range(i + 1, n + 1):
            seg = " ".join(words[i:j])
            if _norm(seg) in entities or (j - i == 1 and _norm(seg) in _ALLOWED_WORDS) or \
                    (j - i >= 2 and _in(seg, allowed)):
                ok[j] = True
    return ok[n]


def _prose_miss(texts: list[str], contact: str | None, allowed: str, stale: set[str],
                nums: set[str], entities: set[str] | frozenset = frozenset()) -> str | None:
    """The first ungrounded name, greeting or number in the kit's prose, as "kind:value", else None."""
    greet_ok = {_norm(contact), _norm(contact.split()[0])} if contact else set()
    for text in texts:
        for m in _GREETING.finditer(text):
            if _norm(m.group(1)) not in greet_ok:
                return f"greeting:{m.group(1)}"
        text = _GREETING.sub(" ", text)
        for m in _NUMBER.finditer(text):
            core = m.group(1).replace(",", "")
            if core not in nums:
                return f"number:{core}"
        for m in _CAPSEQ.finditer(text):
            # an acronym (IFA, QR) ends a name: "H5 Pro IFA" is "H5 Pro" and "IFA"
            pieces: list[list[str]] = [[]]
            for w in m.group(0).split():
                w = re.sub(r"['’]s$", "", w)  # "Navimow's Sea Island" names Navimow and Sea Island
                if _ACRONYM.fullmatch(w):
                    pieces.append([])
                else:
                    pieces[-1].append(w)
            for n, words in enumerate(pieces):
                popped = False
                while words and words[0].lower() in _STOP:
                    words.pop(0)
                    popped = True
                if len(words) < 2:
                    continue
                phrase = " ".join(words)
                nrm = f" {_norm(phrase)} "
                if any(f" {s} " in nrm for s in stale):
                    return f"name:{phrase}"
                if _known(words, allowed) or _segmented(words, allowed, entities):
                    continue
                starts = n == 0 and (m.start() == 0 or bool(re.search(r"[.!?:\n\u2022-]\s*$", text[:m.start()])))
                # a sentence-initial word may precede the name ("Turning Terranox", "Explore Mark Lee"): judge
                # the rest
                if starts and not popped:  # at most one sentence-initial word is set aside
                    rest = words[1:]
                    if len(rest) == 1 and _norm(rest[0]) in entities:
                        continue
                    if len(rest) > 1 and (_known(rest, allowed) or _segmented(rest, allowed, entities)):
                        continue
                    if len(rest) > 1:
                        return f"name:{' '.join(rest)}"
                return f"name:{phrase}"
    return None


def _opp_text(o: Opportunity) -> str:
    return " ".join([o.title, o.touchpoint, o.whats_happening, o.flowcode_play, o.why_flowcode, o.next_step,
                     o.buyer_role, *[c.sentence for c in o.whats_happening_cited]])


def _opp_numbers(o: Opportunity) -> set[str]:
    e = o.est_monthly_flowids
    nums = _numbers(_opp_text(o)) | {str(e.low), str(e.mid), str(e.high)}
    for a in e.assumptions:
        nums |= {f"{a.value:g}", f"{a.value * 100:g}"} | _numbers(a.name)
    if o.precedent:
        nums |= _numbers(o.precedent.result)
    for s in o.sources:  # the date of the idea's own sources ("Oct 28, 2026", "Sep 08") is not invented
        if s.date:
            nums |= {str(s.date.day), f"{s.date.day:02d}", str(s.date.month), f"{s.date.month:02d}", str(s.date.year)}
    return nums


def _opp_line(o: Opportunity, contact: Contact | None) -> str:
    who = f"{contact.name} ({contact.title})" if contact else "none"
    return (f"{o.id} | {o.title} | {o.whats_happening} | {o.flowcode_play} | {', '.join(o.flowcode_products)} | "
            f"{o.buyer_role} | {o.next_step} | {who}")


# ---- emails (C) and the grounded template fallback (A3)

TEMPLATE_OBJECTIONS = [
    Objection(objection="We already use QR codes.",
              answer="A Flowcode adds a FlowID per scan, so you see who engaged and can follow up; one placement "
                     "shows the difference."),
    Objection(objection="We have no time for a big rollout.",
              answer="Start with one placement and one landing page, then decide on the results."),
]


def _recipient(o: Opportunity, role: str, linked: Contact | None) -> tuple[str | None, str | None, str]:
    """(name, title, confidence) for one role: the committee person, else (buyer only) the linked contact, else the
    role title only."""
    r = next((x for x in o.buying_committee if x.role == role), None)
    if r is not None and r.person:
        return r.person, r.person_title, r.confidence
    if role == "economic_buyer" and linked is not None:
        return linked.name, linked.title, "likely"
    return None, (r.title if r is not None else (o.buyer_role if role == "economic_buyer" else None)), "role_only"


def _owner_rec(o: Opportunity, linked: Contact | None) -> tuple[str | None, str | None, str]:
    """(name, title, confidence) of the idea's owner (Stage A); runs saved before owners use the economic buyer."""
    w = o.owner
    if w is None:
        return _recipient(o, "economic_buyer", linked)
    if w.person is not None:
        return w.person.name, w.person.title, w.person.confidence
    return None, w.role, "role_only"


def _who(rec) -> str:
    name, title, conf = rec
    return f"{name} ({title}, {conf})" if name else f"{title or 'not named'} (role only)"


def _type(o: Opportunity) -> str:
    from flowscout.owners import idea_type
    return o.owner.idea_type if o.owner is not None else idea_type(o)


# the gap as a question, and one small pilot with one metric, per idea type (Stage B)
GAP_QUESTIONS = {
    "dealer_retail": "Can you see today which dealers hear the most interest, and from whom?",
    "events": "Can you see today who asked for a demo or a follow-up at the event?",
    "online_promo": "Can you see today who came from this content and what they did next, beyond clicks?",
    "packaging": "Can you reach the owners of these units today, once the box is open?",
    "crm": "Do these leads reach your CRM today with their source attached?",
    "company_wide": "Can you see today which touchpoints bring you identified buyers?",
}
PILOT_ASKS = {
    "dealer_retail": "Would you and one or two dealers try it?",
    "events": "Would you try it on one placement at your next event?",
    "online_promo": "Would you test it on one link?",
    "packaging": "Would you test it on one product's label?",
    "crm": "Would you test it on one form?",
    "company_wide": "Would you try it on one placement?",
}
# the pilot's one metric, for the pilot field and the talk track (owner, Dec 1: not in the email itself)
PILOT_METRICS = {"dealer_retail": "opt-ins per store", "events": "demo requests", "online_promo": "sign-ups per visit",
                 "packaging": "registrations per unit", "crm": "leads synced with their source",
                 "company_wide": "identified visitors"}
_GENERIC_ASK = re.compile(r"\b\d+[- ]?min(?:ute)?s?\b|\b(?:quick|short|brief|intro|discovery)\s+(?:call|chat|meeting|"
                          r"sync)\b|\b(?:hop|jump)\s+on\s+a\s+call\b|\bbook\s+(?:a|some)\s+(?:call|meeting|time)\b|"
                          r"\b(?:schedule|set up|arrange)\s+(?:a\s+)?(?:call|meeting)\b|\bgrab\s+(?:some\s+)?time\b",
                          re.I)
_UNDATED = re.compile(r"\bno (?:publication )?date\b|\bundated\b|\bdate (?:is )?(?:not|un)(?:known|confirmed)\b", re.I)
_A_DATE = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}\b|"
                     r"\b\d{4}-\d{2}-\d{2}\b", re.I)


_LOCATION = re.compile(r"\b(?:hall|booth|stand)\s*#?\s*[A-Z]?\d[\w-]*|\b(?:north|south|east|west|central)\s+hall\b",
                       re.I)


_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]
_MONTH = re.compile(rf"\b(?:{'|'.join(_MONTHS)})\b")


def start_month(today: date | None = None) -> str:
    """The month after today: the pilot's proposed start ("start by the end of January")."""
    today = today or date.today()
    return _MONTHS[today.month % 12]


def pilot_ask(kind: str, today: date | None = None) -> str:
    """The type's pilot ask with one start date: one pilot, one metric, one date."""
    ask = PILOT_ASKS.get(kind, PILOT_ASKS["company_wide"]).rstrip("?")
    return f"{ask}, starting in {start_month(today)}?"


# the ask's natural time: a month, a season, or the next match, event or update (owner, Dec 1)
_WHEN = re.compile(rf"\b(?:{'|'.join(_MONTHS)}|spring|summer|fall|autumn|winter|season|holidays?|this (?:month|quarter)|"
                   r"next)\b", re.I)
_TRY = re.compile(r"\b(?:pilot|try|test)\b", re.I)
_SYMBOLS = re.compile(r"\s*[®™]")


def plain_symbols(text: str) -> str:
    """® and ™ out of an email: a person doesn't type them."""
    return _SYMBOLS.sub("", text or "")


_GAP_WORD = re.compile(r"[A-Za-z0-9][\w'’-]*")


def _stem(w: str) -> str:
    w = re.sub(r"['’]s$", "", w.lower())
    return w[:-1] if len(w) > 3 and w.endswith("s") else w


def gap_miss(o: Opportunity, body: str) -> bool:
    """True when the gap question (the email's question before the ask) names nothing from this idea: no word of its
    title, headline or touchpoint that the generic gap questions or the company's own name don't already use."""
    questions = [s for s in re.split(r"(?<=[.!?])\s+|\n", body.split("Case study:")[0]) if s.strip().endswith("?")]
    if len(questions) < 2:
        return False  # no separate gap question: the no_question / extra_questions rules judge it
    generic = {_stem(w) for q in GAP_QUESTIONS.values() for w in _GAP_WORD.findall(q)} | \
        {"navimow", "segway", "flowcode", "code", "today", "your", "you", "this", "that", "with", "from"}
    idea = {_stem(w) for w in _GAP_WORD.findall(f"{o.title} {o.headline} {o.touchpoint}")
            if len(w) >= 4 or any(ch.isdigit() or ch.isupper() for ch in w)} - generic
    return not idea & {_stem(w) for w in _GAP_WORD.findall(questions[0])}


def _flat(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _location_miss(o: Opportunity, body: str) -> bool:
    """A hall, booth or stand detail must appear on one of the idea's verified pages (quote or excerpt)."""
    pages = _flat(" ".join(f"{s.quote} {s.excerpt}" for s in o.sources if s.verified_via in ("fetched", "archive")))
    return any(_flat(m.group(0)) not in pages for m in _LOCATION.finditer(body or ""))


def _rule_misses(subject: str, body: str) -> list[str]:
    """Every Stage B rule a draft breaks, in check order."""
    from flowscout.evals.leaks import PATTERNS
    text = f"{subject}\n{body}"
    out = []
    if _GENERIC_ASK.search(text):
        out.append("generic_ask")
    if any(_UNDATED.search(s) and _A_DATE.search(s) for s in re.split(r"(?<=[.!?])\s+|\n", text)):
        out.append("contradictory_date")
    if PATTERNS["pricing"].search(text):
        out.append("pricing")
    if "?" not in body:
        out.append("no_question")
    if not _TRY.search(body):
        out.append("no_pilot")
    questions = [s for s in re.split(r"(?<=[.!?])\s+|\n", body.split("Case study:")[0]) if s.strip().endswith("?")]
    if len(questions) > 2:  # line 2 is one question; the ask is the other
        out.append("extra_questions")
    asks = [s for s in re.split(r"(?<=[.!?])\s+|\n", body.split("Case study:")[0]) if s.strip().endswith("?")]
    if not asks or not _WHEN.search(asks[-1]):  # the ask: a small trial at a natural time
        out.append("no_date")
    return out


def _rule_miss(subject: str, body: str) -> str | None:
    """The first Stage B rule a draft breaks, else None."""
    misses = _rule_misses(subject, body)
    return misses[0] if misses else None


def _precedent(o: Opportunity) -> tuple[str, str, str] | None:
    p = o.precedent
    return (p.brand, p.result, p.source_url) if p and p.result and re.search(r"\d", p.result) else None


# touchpoint words per idea type, matched against a case study's own touchpoints and industry
CASE_WORDS = {
    "events": ["event", "arena", "fan", "live", "sponsor", "concert", "tradeshow", "sports", "tour"],
    "dealer_retail": ["in-store", "retail", "display", "pos", "store", "showroom"],
    "online_promo": ["short link", "short url", "digital", "email", "social", "broadcast", "tv"],
    "packaging": ["packaging", "hang tag", "label", "pack", "on-pack"],
    "crm": ["crm", "form", "lead"],
    "company_wide": ["in-store", "packaging", "event", "digital"],
}


def pick_case(o: Opportunity, cases: list) -> tuple[str, str, str] | None:
    """(brand, result, url): the catalog case study (from flowcode.com) whose touchpoints best fit the idea type, with
    a numeric result and a link; None when no case has both (the email then says there is no direct precedent)."""
    words = CASE_WORDS.get(_type(o), CASE_WORDS["company_wide"])
    best, best_score = None, 0
    for c in cases:
        result = next((r for r in c.results if re.search(r"\d", r)), None)
        if not result or not c.source_url or c.brand.lower() == "unknown":
            continue
        text = " ".join(c.touchpoints + [c.industry]).lower()
        s = sum(1 for w in words if w in text)
        if s > best_score:
            best, best_score = (c.brand, result.split(":")[0].strip(), c.source_url), s
    return best


def _activity(o: Opportunity, by_sig: dict, domain: str | None = None) -> list[tuple[str, object]]:
    out = []
    # a live page's date is its fetch date, not when anything happened: it never dates the activity line
    dated = lambda s: s.date is not None and s.date_basis != "live_page"  # noqa: E731
    fallback = max((s.date for s in o.sources if dated(s)), default=None)  # the idea's own dated sources
    from flowscout.committee import official_source
    for c in o.whats_happening_cited:
        srcs = [by_sig[i].source for i in c.signal_ids if i in by_sig and dated(by_sig[i].source)]
        # the company's own announcement dates the activity (a later write-up is not when it happened); without one,
        # the newest cited date (an older cited article can predate the event it is cited for)
        official = [s.date for s in srcs if official_source(s.url, s.date, domain)]
        cited_live = any(i in by_sig for i in c.signal_ids)  # cited, but only live pages: undated, no borrowed date
        out.append((c.sentence, min(official) if official else (max(s.date for s in srcs) if srcs else
                                                                None if cited_live else fallback)))
    if not out and o.whats_happening:
        ds = [s.date for s in o.sources if dated(s)]
        out.append((o.whats_happening, max(ds) if ds else None))
    return sorted(out, key=lambda a: a[1] is None)  # a dated activity leads (line 1 is dated); stable otherwise


def _first(text: str) -> str:
    return (re.split(r"(?<=[.!?])\s+", (text or "").strip()) or [""])[0]


def _subject(o: Opportunity, campaign) -> str:
    """Tied to the dated activity: the linked campaign's name, then the idea's own short title."""
    head = re.split(r"\s+\(|:\s|,\s|\s+following\s|\s+ahead of\s|\s+to an?\s", o.title)[0].strip()
    words = lambda s: {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 2}  # noqa: E731
    if campaign is None or campaign.name.lower() in head.lower():
        subject = head
    else:
        subject = f"{campaign.name}: {head}"
        if len(subject) > SUBJECT_MAX or len(words(campaign.name) & words(head)) >= 2:  # no repeated words
            subject = f"{campaign.name}: a pilot idea"
    if len(subject) > SUBJECT_MAX:
        subject = subject[:SUBJECT_MAX].rsplit(" ", 1)[0].rstrip(",;:-")
    return clean(subject)


def _result_phrase(result: str) -> str:
    """"Over 3,200 scans" reads "over 3,200 scans" after "saw"; names and numbers keep their case."""
    w = result.split(" ", 1)[0]
    return result[0].lower() + result[1:] if w[:1].isupper() and w[1:].islower() and w.lower() in _STOP | {
        "over", "more", "nearly", "almost", "about", "up", "close"} else result


def _template(o: Opportunity, rec, activity, prec, campaign=None) -> EmailVariant:
    """The grounded fallback, built only from the idea's own text and the type tables; same rules as a model draft."""
    name, title, conf = rec
    kind = _type(o)
    lines = [f"Hi {name.split()[0]}," if name else "Hello,"]
    # the first activity sentence with no hall/booth/stand detail missing from the idea's verified pages
    activity = [a for a in activity if not _location_miss(o, a[0])] or \
        [(_LOCATION.sub("", s).replace(" from  in the", " at").replace("  ", " "), d) for s, d in activity[:1]]
    if activity:
        s, d = activity[0]
        s = s.rstrip(". ")
        dated = _UNDATED.search(s) or _A_DATE.search(s)  # never contradict the sentence, never date it twice
        lines.append(f"{s} ({d.strftime('%b')} {d.day}, {d.year})." if d and not dated else f"{s}.")
    lines.append(GAP_QUESTIONS.get(kind, GAP_QUESTIONS["company_wide"]))
    play = _first(o.flowcode_play)
    if prec:
        play = f"{play} {prec[0]} saw {_result_phrase(prec[1])} with Flowcode.".strip()
    else:
        play = f"{play} There is no direct Flowcode precedent for this yet, so the pilot would measure it.".strip()
    lines.append(play)
    lines.append(pilot_ask(kind))
    lines = [clean(x) for x in lines if x]
    body = "\n\n".join(lines)
    if len(body.split()) > MAX_BODY_WORDS:  # keep the greeting, the question and the ask: trim activity and play
        fixed = len(lines[0].split()) + len(lines[2].split()) + len(lines[-1].split())
        room = max(10, (MAX_BODY_WORDS - fixed) // 2)
        lines[1] = " ".join(lines[1].split()[:room]).rstrip(",;") + ("" if len(lines[1].split()) <= room else "…")
        lines[3] = " ".join(lines[3].split()[:room]).rstrip(",;") + ("" if len(lines[3].split()) <= room else "…")
        body = "\n\n".join(lines)
    return EmailVariant(audience="owner", to_name=name, to_title=title, confidence=conf, subject=_subject(o, campaign),
                        body=body)


def _with_link(e: EmailVariant, prec) -> EmailVariant:
    """The final email: no ® or ™, plus the case-study link."""
    e = e.model_copy(update={"subject": plain_symbols(e.subject), "body": plain_symbols(e.body)})
    if not prec or not prec[2] or prec[2] in e.body:
        return e
    return e.model_copy(update={"body": f"{e.body}\n\nCase study: {prec[2]}"})


def _template_kit(o: Opportunity, rec, activity, prec, campaign=None) -> RepKit:
    emails = [_with_link(_template(o, rec, activity, prec, campaign), prec)]
    talk = [clean(x) for x in (activity[0][0] if activity else o.whats_happening, _first(o.flowcode_play),
                               o.next_step) if x]
    while len(talk) < 3:
        talk.append(clean(o.title))
    return RepKit(opportunity_id=o.id, contact_name=rec[0], email_subject=emails[0].subject,
                  email_body=emails[0].body, talk_track=talk[:3], objections=list(TEMPLATE_OBJECTIONS),
                  pilot=clean(o.next_step), emails=emails, source="template")


def rep_kit(state: RunState, deps: Deps) -> dict:
    all_opps = sorted(state.get("opportunities") or [], key=lambda o: o.rank)
    contacts = link_contacts(state.get("contacts") or [], all_opps)
    errors = list(state.get("errors") or [])
    top = all_opps[:TOP_N]
    if not top:
        return {"rep_kits": [], "contacts": contacts}
    visible = visible_contacts(contacts)
    stale = {_norm(c.name) for c in contacts if c.stale}
    by_opp = {oid: c for c in visible for oid in c.opportunity_ids}
    campaigns = state.get("campaigns") or []
    partners = state.get("partners") or []
    company = state.get("company")
    aliases = _product_aliases(_products(deps))
    variants = allowed_variants(deps.catalog)
    cases = deps.catalog.cases if deps.catalog is not None else []
    precedent_lines = [f"{c.brand} | {'; '.join(c.results) or '-'}" for c in cases] or _docs_proof()
    precedent_text = _norm(" ".join(precedent_lines)) + " " + " ".join(
        _norm(o.precedent.brand) for o in all_opps if o.precedent)
    by_sig = {s.id: s for s in state.get("signals") or []}
    recs = {o.id: _owner_rec(o, by_opp.get(o.id)) for o in top}
    acts = {o.id: _activity(o, by_sig, company.domain if company else None) for o in top}
    precs = {o.id: _precedent(o) or pick_case(o, cases) for o in top}
    camps = {o.id: next((c for c in campaigns if set(c.signal_ids) & set(o.signal_ids)), None) for o in top}

    def _details(o):
        act = "; ".join(f"{s} ({d.isoformat() if d else 'undated'})" for s, d in acts[o.id]) or "-"
        p = precs[o.id]
        return (f"{o.id}: owner: {_who(recs[o.id])}; dated activity: {act}; precedent: "
                + (f"{p[0]} | {p[1]} | {p[2]}" if p else "none (say there is no direct precedent)")
                + f"; pilot ask: {pilot_ask(_type(o))}")

    def _finish(kits_: list[RepKit]) -> list[RepKit]:  # A3: every top-3 idea gets a draft, in rank order
        have = {k.opportunity_id: k for k in kits_}
        return [have.get(o.id) or _template_kit(o, recs[o.id], acts[o.id], precs[o.id], camps[o.id]) for o in top]

    def _ask(target, failed=None):
        redo = "".join(f"\n{oid}: your previous draft failed these checks: {why}. Rewrite it so it passes."
                       for oid, why in (failed or {}).items())
        return deps.llm.parse(
            model=STRONG_MODEL, system=SYSTEM,
            user=USER.format(
                name=company.name if company else "the company",
                contacts="\n".join(f"{c.name} | {c.title} | {c.buying_role}" for c in visible) or "(none)",
                campaigns="\n".join(f"{c.name} | {c.status} | {c.pitch_window or '-'}" for c in campaigns) or "(none)",
                products=", ".join(dict.fromkeys(aliases.values())),
                precedents="\n".join(precedent_lines) or "(none)",
                opps="\n".join(_opp_line(o, by_opp.get(o.id)) for o in target),
                details="\n".join(_details(o) for o in target) + redo),
            schema=RepKitSet, effort="medium")

    try:
        result = _ask(top)
    except Exception as e:  # noqa: BLE001 - includes LLMRefused: never fail the run
        return {"rep_kits": _finish([]), "contacts": contacts, "errors": errors + [f"rep_kit: {e}"]}

    top_by_id = {o.id: o for o in top}
    names = {_norm(c.name): c.name for c in visible}
    owners = {r[0] for r in recs.values() if r[0]}
    for n in owners:
        names[_norm(n)] = n
        names.setdefault(_norm(n.split()[0]), n)
    campaign_names = [_norm(c.name) for c in campaigns]
    variant_keys = {_pkey(v) for v in variants}
    # named things a phrase may be built from ("Navimow" + "Black Friday"); verified signal text is not included,
    # so a single word is only accepted when it names a known entity
    entities = {_norm(x) for x in [c.name for c in visible] + [p.name for p in partners] + [c.name for c in campaigns]
                + [x for x in (company.name if company else None, company.parent if company else None) if x]
                + list(aliases.values()) + list(aliases) + variants + [c.brand for c in cases] + RETAIL_CALENDAR
                if x}
    for c in campaigns:  # "Navimow US Black Friday 2026" also names "Black Friday"
        entities |= {_norm(x) for x in RETAIL_CALENDAR if _norm(x) in _norm(c.name)}
    # names the prose may use anywhere (phrases, normalized, space-padded for token matching)
    known = [c.name for c in visible] + [p.name for p in partners] + [c.name for c in campaigns] + \
            [x for x in (company.name if company else None, company.parent if company else None) if x] + \
            list(aliases.values()) + list(aliases) + variants + [c.brand for c in cases] + \
            [o.precedent.brand for o in all_opps if o.precedent] + RETAIL_CALENDAR + \
            [r for c in cases for r in c.results] + [p[1] for p in precs.values() if p] + \
            [part for c in visible for part in (c.name.split()[0], c.name.split()[-1])] + \
            [part for n in owners for part in (n, n.split()[0])] + \
            [t for s in state.get("signals") or [] if s.source.verified_via
             for t in (s.claim, s.source.quote, s.source.title)]
    kits: list[RepKit] = []
    notes: list[str] = []
    for attempt in range(2):
        for d in result.kits:
            o = top_by_id.get(d.opportunity_id)
            if o is None or any(k.opportunity_id == d.opportunity_id for k in kits):
                continue
            oid = d.opportunity_id
            if any(not _norm(n) or not any(_norm(n) == c or _norm(n) in c for c in campaign_names)
                   for n in d.campaigns_named):
                notes.append(f"repkit:ungrounded:{oid}:campaign")
                continue
            if any(not (resolve_product(n, aliases) or _pkey(n) in variant_keys) for n in d.products_named):
                notes.append(f"repkit:ungrounded:{oid}:product")
                continue
            if any(not _norm(n) or _norm(n) not in precedent_text for n in d.precedents_named):
                notes.append(f"repkit:ungrounded:{oid}:precedent")
                continue
            objections = [Objection(objection=clean(x.objection), answer=clean(x.answer)) for x in d.objections][:3]
            talk = [clean(t) for t in d.talk_track if clean(t)][:3]
            if len(talk) < 3 or len(objections) < 2:
                notes.append(f"repkit:malformed:{oid}")
                continue
            rec = recs[oid]
            who = names.get(_norm(d.contact_name or ""))
            if d.contact_name and who is None:  # a name that is not a visible contact is dropped, not replaced
                notes.append(f"repkit:ungrounded:{oid}:contact")
            elif not d.contact_name and o.owner is not None:
                who = rec[0]
            elif not d.contact_name and oid in by_opp:
                who = by_opp[oid].name
            if o.owner is not None and who != rec[0]:  # Stage B: the email goes to the idea's owner (or the role)
                notes.append(f"repkit:rule:{oid}:not_owner")
                continue
            if len(clean(d.email_body).split()) > MAX_BODY_WORDS:  # never cut a draft mid-ask: use the template
                notes.append(f"repkit:rule:{oid}:too_long")
                continue
            if _location_miss(o, f"{d.email_subject}\n{d.email_body}"):  # "Hall 7, stand 7-312" only if on the page
                notes.append(f"repkit:rule:{oid}:location_not_on_page")
                continue
            kit = RepKit(opportunity_id=oid, contact_name=who, email_subject=clean(d.email_subject),
                         email_body=_body(d.email_body), talk_track=talk, objections=objections, pilot=clean(d.pilot))
            named = [c for c in campaigns if any(_norm(n) == _norm(c.name) or _norm(n) in _norm(c.name)
                                                 for n in d.campaigns_named)]
            nums = _opp_numbers(o) | {"1", "2"}  # "1-2 dealers" in the pilot ask
            for c in named:
                nums |= _numbers(c.name) | {str(x.year) for x in (c.start, c.end) if x} | \
                        {str(x.day) for x in (c.start, c.end) if x}
            for brand in d.precedents_named:
                nums |= {n for case in cases if _norm(case.brand) == _norm(brand) for r in case.results
                         for n in _numbers(r)}
            allowed = " " + " ".join(f"{_norm(k)} |" for k in known + [_opp_text(o)]) + " "
            allowed = re.sub(r"\s+", " ", allowed)
            texts = [kit.email_subject, kit.email_body, *kit.talk_track,
                     *[t for x in kit.objections for t in (x.objection, x.answer)], kit.pilot]
            miss = _prose_miss(texts, who, allowed, stale, nums, entities)
            if miss:
                notes.append(f"repkit:ungrounded:{oid}:{miss}")
                continue
            rule = _rule_miss(kit.email_subject, kit.email_body) or \
                ("gap_not_specific" if gap_miss(o, kit.email_body) else None)
            if rule:
                notes.append(f"repkit:rule:{oid}:{rule}")
                continue
            prec = precs[oid]
            conf = rec[2] if who and rec[0] == who else ("likely" if who else "role_only")
            title = rec[1] if not who or rec[0] == who else next((c.title for c in visible if c.name == who), None)
            email = _with_link(EmailVariant(audience="owner", to_name=who, to_title=title, confidence=conf,
                                            subject=kit.email_subject, body=kit.email_body), prec)
            kits.append(kit.model_copy(update={"emails": [email], "email_body": email.body,
                                               "email_subject": email.subject, "contact_name": who}))
        # self-check: a draft that failed a rule is rewritten once by the model, with the reasons, before the template
        done = {k.opportunity_id for k in kits}
        failed = {o.id: "; ".join((n.split(":", 3) + [n.split(":")[1]])[3] for n in notes
                            if n.split(":")[2:3] == [o.id]) or "no draft"
                  for o in top if o.id not in done}
        if attempt or not failed:
            break
        try:
            result = _ask([o for o in top if o.id in failed], failed)
        except Exception as e:  # noqa: BLE001 - the template covers it
            notes.append(f"rep_kit retry: {e}")
            break
    kits = _finish(kits)
    out: dict = {"rep_kits": kits, "contacts": contacts}
    if notes:
        out["errors"] = errors + list(dict.fromkeys(notes))
    return out
