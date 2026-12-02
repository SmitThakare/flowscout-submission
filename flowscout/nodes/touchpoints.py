"""touchpoints: map where the company meets people, written from verified signals only."""
from pydantic import BaseModel

from flowscout.catalog.context import flowcode_context
from flowscout.config import STRONG_MODEL
from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.models import Signal, Touchpoint

SYSTEM = (
    "You map a company's touchpoints: every place it meets people (retail shelf or display, online "
    "listing, box, device, manual or insert, warranty card, app, trade-show booth, dealer showroom, "
    "TV/CTV, social, email, service reminders, pro/fleet channels). Use ONLY the verified signals "
    "provided; never add facts from memory. Each touchpoint needs a name, a lifecycle stage "
    "(discover, consider, buy, set_up, own, repurchase_refer), who controls it (brand, retailer, "
    "media, partner), its channel_kind (physical, digital or both, by the rule below), whether the "
    "brand can place a code or link there, the ids of the signals that show it exists, and a short "
    "rationale. Only list touchpoints that at least one signal supports. Signals marked (background)"
    " are older context and (conflict with X) disagree with another signal: treat "
    "them as weak evidence and do not rely on them alone. Map digital touchpoints (email, SMS, social, "
    "creator posts, listings, web, app, streaming descriptions) as carefully as physical ones: Flowcode "
    "reaches them with FlowURLs™."
)
USER = (
    "Company: {name}\n\nSegment definition (including touchpoints that matter here):\n{segment}\n\n"
    "Verified signals (id | date | claim | quote | url):\n{signals}\n"
)


class TouchpointMap(BaseModel):
    touchpoints: list[Touchpoint]


def _excerpt(s: Signal, for_claims: bool) -> str:
    """The excerpt this writer sees: full profile, every writer, ~1,500 chars; cheap profile, only the step that writes
    the claims (journeys_and_match), cut to ~1,000 chars around the middle, where the quote is."""
    from flowscout.config import CHEAP_EXCERPT_CHARS, profile

    ex = s.source.excerpt
    if not ex or profile() == "full":
        return ex
    if not for_claims:
        return ""
    if len(ex) <= CHEAP_EXCERPT_CHARS:
        return ex
    start = (len(ex) - CHEAP_EXCERPT_CHARS) // 2
    return "…" + ex[start:start + CHEAP_EXCERPT_CHARS].strip() + "…"


def _line(s: Signal, for_claims: bool = False) -> str:
    when = s.source.date.isoformat() if s.source.date else "undated"
    excerpt = _excerpt(s, for_claims)
    if excerpt:  # the page around the verified quote (arXiv 2607.12257)
        evidence = f"[page excerpt] {excerpt}"
    elif s.source.verified_via == "search_citation":
        evidence = f"[search snippet only, weaker] {s.source.quote}"
    else:
        evidence = s.source.quote
    line = f"{s.id} | {when} | {s.claim} | {evidence} | {s.source.url}"
    if s.background:
        line += " (background)"
    if s.conflict:
        line += f" (conflict with {', '.join(s.conflict_with) or 'another signal'})"
    return line


def touchpoints(state: RunState, deps: Deps) -> dict:
    signals = state.get("signals") or []
    if not signals:
        return {"touchpoints": []}
    known = {s.id for s in signals}
    try:
        result = deps.llm.parse(
            model=STRONG_MODEL,
            system=SYSTEM + "\n\n" + flowcode_context(deps.catalog, deps.segment),
            user=USER.format(name=state["company"].name, segment=deps.segment.raw_markdown,
                             signals="\n".join(_line(s) for s in signals)),
            schema=TouchpointMap,
            effort="medium",
        )
    except Exception as e:  # includes LLMRefused: never crash the run
        return {"touchpoints": [], "errors": list(state.get("errors") or []) + [f"touchpoints: {e}"]}
    # Recall rule: filter unknown signal ids out; drop a touchpoint only when none remain.
    kept = []
    for t in result.touchpoints:
        ids = [i for i in t.signal_ids if i in known]
        if ids:
            kept.append(t.model_copy(update={"signal_ids": ids}))
    out: dict = {"touchpoints": [t.model_copy(update={"id": f"tp-{n}", "status": "existing"})
                                 for n, t in enumerate(kept, 1)]}
    dropped = len(result.touchpoints) - len(kept)
    if dropped:
        out["errors"] = list(state.get("errors") or []) + [f"touchpoints:dropped:{dropped}"]
    return out
