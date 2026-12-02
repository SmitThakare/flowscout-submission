"""research: per-channel web search, then citation-anchored signal extraction."""
import datetime as dt
import re
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel

from flowscout.config import CHEAP_MODEL
from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.models import Company, Confidence, ControlledBy, Signal, Source
from flowscout.nodes.plan_queries import CHANNELS, CHANNELS_PATH, cap_plan

PARTIAL_REASON = "search budget exhausted"

SEARCH_SYSTEM = (
    "You research one company for a sales team. Run the given searches and report concrete, "
    "current marketing, product, retail and event facts about the company, with dates when the "
    "sources state them. Report only what the sources say."
)
SEARCH_USER = "Company: {name} (site: {domain})\nChannel: {channel}\nSearch for:\n{queries}{avoid}"
RETRY_NOTE = (
    "\n\nEarlier searches on this channel found too little. Find sources different from these "
    "already-cited URLs:\n{urls}"
)

EXTRACT_SYSTEM = (
    "Extract company signals from the search evidence. Rules: each signal is one concrete claim "
    "about the company that a numbered citation supports; set `citation_index` to that citation's "
    "number. Never write URLs or quotes; they are taken from the citation. Set `date` only when a "
    "date is stated in the evidence (search text or citation); otherwise leave it null. Never "
    "guess dates, facts or numbers. `touchpoint` names the customer-facing surface involved "
    "(e.g. product packaging, retail shelf, event booth). Skip claims no citation supports."
)
PEOPLE_EXTRACT_SYSTEM = (
    "Extract the named people from the search evidence: one signal per named person, never a company-level "
    "claim. Each signal's claim is \"<Name> is <Title> at <Org>\" plus, in a few words, what they said or "
    "own (e.g. \"George Ren is CEO at Segway Navimow and said the X3 will sell at Home Depot\"). Use the "
    "person's full name and title exactly as the citation writes them; the citation you pick must be the one "
    "whose text contains that name. Skip anyone not named, and never infer a title. Never write URLs or "
    "quotes; they are taken from the citation. Set `citation_index` to that citation's number. Set `date` "
    "only when a date is stated in the evidence; otherwise leave it null. `touchpoint` names the area the "
    "person owns or spoke about (e.g. retail partnerships, product launch). Never guess."
)
EXTRACT_USER = (
    "Company: {name}\nChannel: {channel}\n\nSearch text:\n{text}\n\nCitations (numbered):\n{citations}"
)


class ExtractedSignal(BaseModel):
    claim: str
    touchpoint: str
    controlled_by: ControlledBy
    citation_index: int
    date: dt.date | None = None
    confidence: Confidence


class ExtractedSignals(BaseModel):
    signals: list[ExtractedSignal]


def research_channel(channel: str, queries: list[str], company: Company, deps: Deps,
                     id_prefix: str | None = None) -> list[Signal]:
    return _research_channel(channel, queries, company, deps, id_prefix)[0]


def _research_channel(channel: str, queries: list[str], company: Company, deps: Deps,
                      id_prefix: str | None = None,
                      avoid_urls: list[str] | None = None) -> tuple[list[Signal], int]:
    """Returns (signals, granted): granted is how many searches the budget allowed for this call."""
    avoid = ("" if avoid_urls is None else
             RETRY_NOTE.format(urls="\n".join(f"- {u}" for u in avoid_urls) or "- (none)"))
    result = deps.llm.search(
        model=CHEAP_MODEL,
        system=SEARCH_SYSTEM,
        user=SEARCH_USER.format(name=company.name, domain=company.domain or "unknown", channel=channel,
                                queries="\n".join(f"- {q}" for q in queries), avoid=avoid),
        max_searches=len(queries),
    )
    if not result.citations:
        return [], result.granted
    cites = "\n".join(f"[{i}] {c.url} | {c.title} | {c.cited_text}" for i, c in enumerate(result.citations))
    extracted = deps.llm.parse(
        model=CHEAP_MODEL,
        system=PEOPLE_EXTRACT_SYSTEM if channel == "people" else EXTRACT_SYSTEM,
        user=EXTRACT_USER.format(name=company.name, channel=channel, text=result.text, citations=cites),
        schema=ExtractedSignals,
    )
    prefix = id_prefix or channel
    signals: list[Signal] = []
    for e in extracted.signals:
        if not 0 <= e.citation_index < len(result.citations):
            continue
        c = result.citations[e.citation_index]
        signals.append(Signal(
            id=f"{prefix}-{len(signals)}", claim=e.claim, channel=channel, touchpoint=e.touchpoint,
            controlled_by=e.controlled_by, confidence=e.confidence,
            source=Source(url=c.url, date=e.date, quote=c.cited_text, verified_via=None, title=c.title),
        ))
    return signals, result.granted


def _channel_rows() -> list[tuple[list[str], list[str]]]:
    """channels.md table rows in CHANNELS order: (example queries, typical-touchpoint angles)."""
    rows = []
    for line in CHANNELS_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith("|") and "`" in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            angles = [a.strip() for a in cells[2].split(",") if a.strip()] if len(cells) > 2 else []
            rows.append((re.findall(r"`([^`]+)`", line), angles))
    return rows


def _fallback_plan(company: Company) -> dict[str, list[str]]:
    """Example queries from channels.md (one per channel), placeholders filled in."""
    items = []
    for channel, (found, _angles) in zip(CHANNELS, _channel_rows()):
        if "{domain}" in "".join(found) and not company.domain:
            continue
        items.append((channel, [
            q.replace("{company}", company.name).replace("{domain}", company.domain or "")
             .replace("{year}", str(dt.date.today().year))
            for q in found
        ]))
    return cap_plan(items)


def _rephrase(channel: str, queries: list[str], retries: int) -> list[str]:
    """A retry searches a different angle: append one of the channel's typical touchpoints from channels.md."""
    angles = dict(zip(CHANNELS, (a for _q, a in _channel_rows()))).get(channel) or []
    if not angles:
        return queries
    angle = angles[(max(retries, 1) - 1) % len(angles)]
    return [f"{q} {angle}" for q in queries]


def research(state: RunState, deps: Deps) -> dict:
    company = state["company"]
    plan = state.get("query_plan") or _fallback_plan(company)
    retry = state.get("retry_channels") or []
    retries = state.get("retries", 0)
    used_plan = plan
    if retry:
        plan = {ch: _rephrase(ch, qs, retries) for ch, qs in plan.items() if ch in retry}
    work = [(ch, qs) for ch, qs in plan.items() if qs]
    seen = list(state.get("signals") or []) + list(state.get("raw_signals") or [])

    def run(item):
        ch, qs = item
        if deps.llm.budget.searches_left() == 0:
            return ch, None, None, 0, len(qs)
        prefix = f"{ch}-r{retries}" if retry else ch
        avoid = list(dict.fromkeys(s.source.url for s in seen if s.channel == ch)) if retry else None
        try:
            sigs, granted = _research_channel(ch, qs, company, deps, id_prefix=prefix, avoid_urls=avoid)
            return ch, sigs, None, granted, len(qs)
        except Exception as exc:  # noqa: BLE001 - one channel failing must not fail the node
            print(traceback.format_exc(), file=sys.stderr)
            return ch, None, f"research:{ch}: {exc}", len(qs), len(qs)

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(run, work))

    raw: list[Signal] = []
    errors: list[str] = []
    skipped = False
    for ch, sigs, err, granted, asked in outcomes:
        if granted == 0 and not retry:
            skipped = True  # a planned channel got no search at all
        elif granted < asked:
            errors.append(f"research:{ch}:budget_short")
        if err:
            errors.append(err)
        elif sigs:
            raw.extend(sigs)
    out: dict = {"raw_signals": raw}
    if not retry:
        out["query_plan"] = used_plan
    if errors:
        out["errors"] = list(state.get("errors") or []) + errors
    if skipped:
        out["partial"] = True
        out["partial_reason"] = PARTIAL_REASON
    return out
