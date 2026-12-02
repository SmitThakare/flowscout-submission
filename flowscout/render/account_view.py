"""Presentation data for the account plan: next moves, campaign timeline, key numbers. Pure functions of a
CompanyRun and a date, shared by the web page and the Markdown brief. Campaign status and pitch window are
recomputed as of `today`; stored values are only a cache from the run date."""
import re
from dataclasses import dataclass
from datetime import date

from flowscout.account import refresh_campaigns, role_for_opportunity, visible_contacts
from flowscout.models import Campaign, CompanyRun, Contact, Opportunity, Owner, Partner, RepKit

WINDOW_BEFORE = 6
WINDOW_MONTHS = 12
_STATUS_ORDER = {"live": 0, "upcoming": 1, "recent": 2, "past": 3, "unknown": 4}
_ROLE_LABEL = {
    "marketing": "marketing lead", "channel_retail": "channel/retail lead", "partnerships": "partnerships lead",
    "ecommerce_crm": "e-commerce/CRM lead", "regional_gm": "regional GM", "product": "product lead",
    "executive": "executive sponsor", "agency": "agency contact", "other": "relevant owner"}


@dataclass
class Move:
    rank: int
    opportunity_id: str
    title: str
    contact: Contact | None
    role_hint: str
    campaign: Campaign | None
    pitch: str
    next_step: str
    owner: Owner | None = None  # the idea's owner from the roster (Stage A); shown instead of a linked contact


@dataclass
class Bar:
    campaign: Campaign
    start_col: int
    span: int


@dataclass
class Timeline:
    months: list[str]
    bars: list[Bar]
    undated: list[Campaign]


_WORD = re.compile(r"[\w-]+")
_COMMON = {"navimow", "segway", "europe", "european", "share", "your", "story", "win", "big", "online", "user", "the",
           "and", "for", "with"}


def _name_words(name: str) -> set[str]:
    """A campaign name's distinctive words: proper nouns and numbers ("TOP", "14", "CES", "GaLaBau"), never a year or
    the company's own name."""
    return {w for w in _WORD.findall(name) if (w[0].isupper() or w.isdigit()) and w.lower() not in _COMMON
            and not re.fullmatch(r"(?:19|20)\d\d", w)}


def _best_campaign(campaigns: list[Campaign], opp: Opportunity) -> Campaign | None:
    """`campaigns` must already carry status as of today."""
    ids = set(opp.signal_ids)
    scored = [(len(ids & set(c.signal_ids)), c) for c in campaigns]
    scored = [(n, c) for n, c in scored if n]
    if not scored:  # no shared source: the campaign whose distinctive name words the idea's title uses ("TOP 14")
        scored = [(n, c) for n, c in ((len(_name_words(c.name) & set(_WORD.findall(opp.title))), c)
                                      for c in campaigns) if n]
    if not scored:
        return None
    # a live or upcoming campaign the rep can act on now beats a past one, even if the past one shares more
    # sources; within the same group, more shared sources wins, then live > upcoming > recent > past > unknown
    actionable = lambda c: c.status in ("live", "upcoming")  # noqa: E731
    return max(scored, key=lambda t: (actionable(t[1]), t[0], -_STATUS_ORDER[t[1].status]))[1]


def plan_view(run: CompanyRun) -> CompanyRun:
    """The plan a rep sees: ideas with no claim left after the shipping gate are dropped (they stay in the saved run),
    the rest are renumbered 1..N in rank order, and their emails go with them; "discovery question" is reworded."""
    kept = sorted((o for o in run.opportunities if not o.no_support), key=lambda o: o.rank)
    ids = {o.id for o in kept}
    return run.model_copy(update={
        "opportunities": [o.model_copy(update={"rank": n, "why_flowcode": _no_discovery(o.why_flowcode),
                                               "flowcode_play": _no_discovery(o.flowcode_play)})
                          for n, o in enumerate(kept, 1)],
        "rep_kits": [k for k in run.rep_kits if k.opportunity_id in ids]})


def _no_discovery(text: str) -> str:
    """The plan never says "discovery" (owner spec): the model's sales-call phrase becomes plain words."""
    text = re.sub(r"\bare discovery questions\b", "are questions to confirm with the owner", text or "")
    return re.sub(r"\bis a discovery question\b", "is a question to confirm with the owner", text)


def opportunity_campaign(run: CompanyRun, opp: Opportunity, today: date) -> Campaign | None:
    """The campaign linked to the opportunity by shared signal ids: a live or upcoming one first, then the one
    sharing the most; ties go to live > upcoming > recent > past > unknown, status as of `today`."""
    return _best_campaign(refresh_campaigns(run.campaigns, today), opp)


def next_moves(run: CompanyRun, today: date, n: int = 3) -> list[Move]:
    campaigns = refresh_campaigns(run.campaigns, today)
    contacts = visible_contacts(run.contacts, today)
    moves = []
    for opp in run.opportunities:
        contact = next((c for c in contacts if opp.id in c.opportunity_ids), None)
        campaign = _best_campaign(campaigns, opp)
        next_step = opp.next_step if campaign is None or campaign.status in ("live", "upcoming") else ""
        moves.append(Move(rank=opp.rank, opportunity_id=opp.id, title=opp.headline or opp.title, contact=contact,
                          role_hint=_ROLE_LABEL[role_for_opportunity(opp)], campaign=campaign,
                          pitch=campaign.pitch_window if campaign else "", next_step=next_step,
                          owner=opp.owner))
    from flowscout.nodes.rank import order_key
    keys = {o.id: order_key(o) for o in run.opportunities}
    # the lead move is the best confirmed, owned, current idea (Stage C): a discovery idea leads only when no current
    # idea is confirmed; a live campaign breaks ties within a tier
    return sorted(moves, key=lambda m: (*keys[m.opportunity_id],
                                        not bool(m.campaign and m.campaign.status in ("live", "upcoming")),
                                        m.rank))[:n]


def pitch_guidance(move: Move) -> str:
    if move.pitch:
        return move.pitch
    if move.campaign is None:
        return "Confirm outreach timing with the account."
    if move.campaign.status == "live":
        return "Pitch while the program is active."
    if move.campaign.status in ("recent", "past"):
        return "Ask about results and plans for the next activation."
    return "Confirm campaign dates before pitching."


def partner_contact_names(partner: Partner, contacts: list[Contact]) -> list[str]:
    """Show only saved partner contacts who are still visible and linked to this partner."""
    current = {c.name for c in contacts if c.buying_role == "agency" and c.partner == partner.name}
    return [name for name in partner.contact_names if name in current]


def kit_is_current(kit: RepKit, run: CompanyRun, today: date) -> bool:
    """Hide drafts addressed to or explicitly naming a contact who is no longer visible."""
    # roster people (Stage A owners) are shown too: a draft to an Apollo-only owner is current
    shown = {c.name for c in visible_contacts(run.contacts, today)} | {p.name for p in run.roster}
    if kit.contact_name and kit.contact_name not in shown:
        return False
    named = {c.name for c in run.contacts} | {n for p in run.partners for n in p.contact_names}
    hidden = [n for n in named - shown if n.strip()]
    if not hidden:
        return True
    if not kit.contact_name:
        greeting = re.match(r"\s*(?:hi|hello|hey|dear)[ \t]+([^,!:?\r\n]+?)[ \t]*(?:[,!:?]|\r?\n|$)",
                            kit.email_body, re.IGNORECASE)
        hidden_first_names = {name.split()[0].casefold() for name in hidden}
        if greeting and greeting[1].strip().casefold() in hidden_first_names:
            return False
    text = "\n".join([kit.email_subject, kit.email_body, *kit.talk_track, kit.pilot,
                      *(f"{o.objection}\n{o.answer}" for o in kit.objections)])
    return not any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text) for n in hidden)


def _day(d: date, iso: bool) -> str:
    return d.isoformat() if iso else f"{d:%b} {d.day}, {d.year}"


def campaign_dates(c: Campaign, today: date, iso: bool = False) -> str:
    """Date wording shared by the web page ("Nov 4, 2026 to Dec 2, 2026") and the Markdown brief
    (`iso`: "2026-11-04 → 2026-12-02")."""
    if c.start and c.end:
        return f"{_day(c.start, iso)} {'→' if iso else 'to'} {_day(c.end, iso)}"
    if c.start:
        return (f"started {_day(c.start, iso)}, end not stated" if c.start <= today
                else f"starts {_day(c.start, iso)}")
    return f"ends {_day(c.end, iso)}" if c.end else "dates not stated"


def _month_index(d: date, today: date) -> int:
    """Column of `d`'s month in the window (negative before it, >= 12 after it)."""
    return (d.year - today.year) * 12 + d.month - today.month + WINDOW_BEFORE


def timeline(run: CompanyRun, today: date) -> Timeline:
    first = today.year * 12 + today.month - 1 - WINDOW_BEFORE
    months = [date((first + i) // 12, (first + i) % 12 + 1, 1).strftime("%b %y") for i in range(WINDOW_MONTHS)]
    bars: list[Bar] = []
    undated: list[Campaign] = []
    for c in refresh_campaigns(run.campaigns, today):
        if c.start is None and c.end is None:
            undated.append(c)
            continue
        s = _month_index(c.start or c.end, today)
        e = _month_index(c.end or c.start, today)
        if e < 0 or s >= WINDOW_MONTHS:
            continue
        s, e = max(s, 0), min(e, WINDOW_MONTHS - 1)
        bars.append(Bar(campaign=c, start_col=s, span=e - s + 1))
    return Timeline(months=months, bars=bars, undated=undated)


def home_stats(run: CompanyRun, today: date) -> list[str]:
    """The home page's three facts for the latest plan, the same figures its own page shows: ideas, people,
    est. FlowIDs/mo for the top 3."""
    n = len(run.opportunities)
    people = run.roster or visible_contacts(run.contacts, today)
    return [f"{n} idea{'s' if n != 1 else ''}",
            f"{len(people)} people" if run.roster else f"{len(people)} contacts",
            f"{key_numbers(run, today)['Est. FlowIDs/mo (top 3)']} est. FlowIDs/mo"]


def key_numbers(run: CompanyRun, today: date) -> dict[str, str]:
    top = sorted(run.opportunities, key=lambda o: o.rank)[:3]
    low = sum(o.est_monthly_flowids.low for o in top)
    high = sum(o.est_monthly_flowids.high for o in top)
    active = [c for c in refresh_campaigns(run.campaigns, today) if c.status in ("live", "upcoming")]
    return {
        "Opportunities": str(len(run.opportunities)),
        "Live or upcoming campaigns": str(len(active)),
        **({"People": str(len(run.roster))} if run.roster else
           {"Current contacts": str(len(visible_contacts(run.contacts, today)))}),
        "Est. FlowIDs/mo (top 3)": f"{low:,}–{high:,}",
    }
