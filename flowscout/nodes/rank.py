"""rank: deterministic scores, ordering and package suggestion. No LLM call."""
import math
import re
from datetime import date

from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.owners import owner_next_step, pick_owner
from flowscout.scoring import evidence_confidence, score

UNIT = 20000
RECENT_DAYS = 120  # a current source this recent counts as a live reason to call


def live_or_upcoming(o, campaigns: list, triggers: list[dict], today: date) -> bool:
    """A live or upcoming campaign shares evidence with the idea, or the idea links to a dated future trigger."""
    from flowscout.account import refresh_campaigns

    ids = set(o.signal_ids)
    if any(c.status in ("live", "upcoming") and ids & set(c.signal_ids) for c in refresh_campaigns(campaigns, today)):
        return True
    text = f"{o.title} {o.whats_happening} {o.why_flowcode} {o.flowcode_play}"
    return any(t["date"] >= today and re.search(t["pattern"], text, re.I) for t in triggers)


def timely(o, by_id: dict, campaigns: list, triggers: list[dict], today: date) -> bool:
    """An idea has a current 'why now': a live or upcoming campaign it shares evidence with, a current source from the
    last 120 days, or a link to a dated future trigger (CES 2027, EU battery QR label, GS1 Sunrise 2027)."""
    from flowscout.account import refresh_campaigns

    ids = set(o.signal_ids)
    if any(c.status in ("live", "upcoming") and ids & set(c.signal_ids) for c in refresh_campaigns(campaigns, today)):
        return True
    dates = [by_id[i].source.date for i in ids if i in by_id and by_id[i].source.date and not by_id[i].background]
    if dates and (today - max(dates)).days <= RECENT_DAYS:
        return True
    text = f"{o.title} {o.whats_happening} {o.why_flowcode} {o.flowcode_play}"
    return any(t["date"] >= today and re.search(t["pattern"], text, re.I) for t in triggers)


# Stage C: an idea resting on a future event no source confirms is "discovery" (Prime Day 2027, CES 2027, an
# unconfirmed launch, a regulatory date) and ranks below current, owned, confirmed activity.
_UNCONFIRMED = re.compile(
    r"\b(?:expects? to|expected to|is expected|are expected|not (?:yet )?confirmed|no confirmed|unconfirmed|"
    r"ha(?:s|ve) not (?:been )?confirmed|upcoming|"
    r"next\s+(?:\w+\s+){0,2}?(?:trade show|show|event|edition|season|expo|exposition|fair|ces|ifa|galabau))\b|"
    r"\(discovery\)", re.I)
_YEAR = re.compile(r"(?<!through )(?<!until )(?<!to )(?<!-)(?<!–)\b(20\d\d)\b")


def depends_on_unconfirmed(o, today: date) -> bool:
    if any(int(y) > today.year for y in _YEAR.findall(o.title)):
        return True
    return bool(_UNCONFIRMED.search(o.title) or _UNCONFIRMED.search(o.whats_happening))


TIERS = ["Act now", "Plan next", "Needs confirmation"]
TIER_REASONS = {"Act now": "Live or dated trigger. Pitch this month.",
                "Plan next": "Confirmed, no trigger yet. Plan the pitch.",
                "Needs confirmation": "Unconfirmed event. Confirm before pitching."}


def tier(o) -> str:
    """Final owner spec: an unconfirmed future event needs confirmation; else live or timely acts now; else plan next."""
    if o.discovery:
        return "Needs confirmation"
    return "Act now" if o.timely else "Plan next"


def order_key(o) -> tuple:
    """Shared by rank and the next moves: ideas with no claim left after the shipping gate go last (they are dropped
    from the plan); then Act now, Plan next, Needs confirmation."""
    return (bool(o.no_support), TIERS.index(tier(o)))


_WHETHER = re.compile(r"\b(whether|which) ([^,;.]+?)(?=,|;|\.| then\b|$)", re.I)
_IF = re.compile(r"\(if ([^)]+)\)", re.I)


def needs_line(o) -> str:
    """"Needs: <what to confirm>", from the next step's "whether/which ..." question, the title's "(if ...)", or the
    title."""
    m = _WHETHER.search(o.next_step or "")
    if m:
        what = m.group(2).strip()
        if what.count("(") > what.count(")"):  # cut at "," inside a parenthesis: drop the open aside
            what = what[:what.rfind("(")].rstrip()
        return f"Needs: confirm {m.group(1).lower()} {what}"
    m = _IF.search(o.title)
    if m:
        return f"Needs: confirm {m.group(1).strip()}"
    head = o.title.split(":")[0].strip()
    return f"Needs: confirm {head} is going ahead"


def _package(mid: int) -> str:
    if mid <= UNIT:
        return "1 Enterprise unit (20 workspaces + 20K FlowIDs/mo)"
    return f"{math.ceil(mid / UNIT)} Enterprise units"


def rank(state: RunState, deps: Deps, today: date | None = None) -> dict:
    today = today or date.today()
    by_id = {s.id: s for s in state.get("signals") or []}
    scored = []
    for o in state.get("opportunities") or []:
        # recency is driven only by current signals: dated, not background, not conflict (as in journeys)
        current = [by_id[i].source for i in o.signal_ids
                   if i in by_id and by_id[i].source.date is not None
                   and not by_id[i].background and not by_id[i].conflict]
        triggers = getattr(getattr(deps, "segment", None), "triggers", [])
        company = state.get("company")
        bd = score(o, today, current, live=live_or_upcoming(o, state.get("campaigns") or [], triggers, today),
                   domain=getattr(company, "domain", None))
        on_time = timely(o, by_id, state.get("campaigns") or [], triggers, today)
        scored.append(o.model_copy(update={"score_breakdown": bd, "score": bd.total, "timely": on_time,
                                           # a segment-trigger idea: no source yet dates the rule for this company
                                           "discovery": depends_on_unconfirmed(o, today) or bool(o.trigger_id),
                                           "confidence": evidence_confidence(o, getattr(company, "domain", None)),
                                           "suggested_package": _package(o.est_monthly_flowids.mid)}))
    # tiers (Act now, Plan next, Needs confirmation), by score within each; no-support ideas last (dropped from the plan)
    scored.sort(key=lambda o: (*order_key(o), -o.score, -o.est_monthly_flowids.mid))
    roster = state.get("roster") or []
    out = []
    for n, o in enumerate(scored, 1):
        owner = pick_owner(o, roster)
        step = owner_next_step(o.next_step, owner)
        t_ = tier(o)
        out.append(o.model_copy(update={"rank": n, "owner": owner, "next_step": step, "tier": t_,
                                        "needs": needs_line(o.model_copy(update={"next_step": step}))
                                        if t_ == "Needs confirmation" else ""}))
    return {"opportunities": out}
