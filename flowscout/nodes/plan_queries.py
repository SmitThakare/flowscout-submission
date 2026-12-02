"""plan_queries: write the per-channel search plan before any research search."""
from datetime import date
from typing import Literal

from pydantic import BaseModel

from flowscout.config import MAX_SEARCHES, ROOT_DIR, STRONG_MODEL
from flowscout.deps import Deps
from flowscout.graph.state import RunState

CHANNELS = ["newsroom", "press", "launches", "events", "retail", "ads_social", "partnerships", "hiring",
            "case_studies", "people"]
MAX_QUERIES_PER_CHANNEL = 2
# The people channel plans one query per buying role (marketing, channel/retail, partnerships, e-commerce/CRM,
# regional GMs and product marketing).
MAX_QUERIES_BY_CHANNEL = {"people": 5}
RESOLVE_SEARCHES = 2
RETRY_RESERVE = 3
# The whole plan fits the per-company budget with room left for resolve and source_check retries.
MAX_PLAN_QUERIES = MAX_SEARCHES - RESOLVE_SEARCHES - RETRY_RESERVE
CHANNELS_PATH = ROOT_DIR / "docs" / "channels.md"

PLAN_SYSTEM = (
    "You plan web research on one company for a sales team. Write search queries per channel so "
    "that later searches find current, dated, citable marketing and retail signals. Use only these "
    "channel keys: {channels}. At most {cap} queries per channel and {total} queries in total, so "
    "you cannot cover every channel fully: list channels in priority order, first the channels most "
    "likely to surface Flowcode touchpoints for this segment (places a code could go: packaging, "
    "retail, events, campaigns, and the company's own customer, retailer, dealer or installer case studies), and skip low-value ones. Fill in the company name, domain "
    "and year in the example query patterns; do not use unfilled placeholders. Favor the signals the "
    "segment cares about. The `people` channel finds public, work-related sources naming the leaders "
    "who own marketing, retail/channel, partnerships, e-commerce/CRM and regional or product marketing; give it up to "
    "{people_cap} queries, one per buying role, each naming the role (not generic). Aim people queries at, in "
    "order: the company's press releases and newsroom (quotes like \"said <name>, <title>\"), leadership or about "
    "pages, conference speaker pages (CES, IFA, Equip Exposition, GaLaBau), trade-press interviews and partner "
    "announcements. Never target LinkedIn or people-search sites, and never guess emails or phone numbers."
)
PLAN_USER = (
    "Company: {name}\nDomain: {domain}\nParent: {parent}\nCurrent year: {year}\n\n"
    "Segment definition:\n{segment}\n\n"
    "Channel reference (channel names and example queries):\n{channels_md}\n"
)


class ChannelQueries(BaseModel):
    channel: Literal[tuple(CHANNELS)]  # type: ignore[valid-type]
    queries: list[str]


class QueryPlan(BaseModel):
    # A list, not dict[str, list[str]]: strict structured outputs turn a free-form map into an
    # object with no properties, which only admits {}.
    channels: list[ChannelQueries]


def cap_plan(items) -> dict[str, list[str]]:
    """(channel, queries) pairs in priority order -> deduped plan, <=2 per channel, <=MAX_PLAN_QUERIES total."""
    plan: dict[str, list[str]] = {}
    total = 0
    for ch, qs in items:
        for q in qs:
            q = q.strip()
            bucket = plan.setdefault(ch, [])
            if not q or q in bucket or len(bucket) >= MAX_QUERIES_BY_CHANNEL.get(ch, MAX_QUERIES_PER_CHANNEL) or total >= MAX_PLAN_QUERIES:
                continue
            bucket.append(q)
            total += 1
    return {ch: qs for ch, qs in plan.items() if qs}


def ensure_coverage(plan: dict[str, list[str]], must_cover: list[dict], name: str, year: int) -> dict[str, list[str]]:
    """Add the segment's must-cover queries (filled with company name and year) within the caps: a full channel
    gives up its last query; a full plan gives up the last query of its lowest-priority channel (dict order)."""
    plan = {ch: list(qs) for ch, qs in plan.items()}
    required = set()
    for m in must_cover:
        if m["channel"] not in CHANNELS:
            continue
        q = m["query"].replace("{name}", name).replace("{year}", str(year))
        required.add(q)
        bucket = plan.setdefault(m["channel"], [])
        if q in bucket:
            continue
        if len(bucket) >= MAX_QUERIES_BY_CHANNEL.get(m["channel"], MAX_QUERIES_PER_CHANNEL):
            bucket.pop()
        elif sum(len(v) for v in plan.values()) >= MAX_PLAN_QUERIES:
            for ch in reversed(list(plan)):
                drop = [x for x in plan[ch] if x not in required]
                if drop:
                    plan[ch].remove(drop[-1])
                    break
        bucket.append(q)
    return {ch: qs for ch, qs in plan.items() if qs}


def plan_queries(state: RunState, deps: Deps) -> dict:
    company = state["company"]
    plan = deps.llm.parse(
        model=STRONG_MODEL,
        system=PLAN_SYSTEM.format(channels=", ".join(CHANNELS), cap=MAX_QUERIES_PER_CHANNEL,
                                  total=MAX_PLAN_QUERIES, people_cap=MAX_QUERIES_BY_CHANNEL["people"]),
        user=PLAN_USER.format(
            name=company.name,
            domain=company.domain or "unknown",
            parent=company.parent or "none",
            year=date.today().year,
            segment=deps.segment.raw_markdown,
            channels_md=CHANNELS_PATH.read_text(encoding="utf-8"),
        ),
        schema=QueryPlan,
    )
    capped = cap_plan((c.channel, c.queries) for c in plan.channels)
    must = getattr(deps.segment, "must_cover", None) or []
    return {"query_plan": ensure_coverage(capped, must, company.name, date.today().year) if must else capped}
