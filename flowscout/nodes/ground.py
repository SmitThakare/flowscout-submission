"""ground (fix 1c): numbers no input states are removed before rank.

Item 5's per-node check (Hirsch et al., arXiv 2608.24306) as a hard filter, in code: a "What's happening" sentence
with a number (price, count, percent, year) that appears in no signal, no Flowcode customer-story result and not in
the idea's own labelled FlowID estimate is removed; an idea left with no sentence is dropped. Sentences of Why
Flowcode and of new touchpoint rationales with such numbers are removed too ("Lunchables 9%" when no source says 9%).
"""
import re

from flowscout.evals.node_faith import _catalog_text, numbers

_SENT = re.compile(r"(?<=[.!?])\s+")


def _estimate_numbers(o) -> set[str]:
    e = o.est_monthly_flowids
    parts = [f"{e.low:,}", f"{e.mid:,}", f"{e.high:,}", str(e.low), str(e.mid), str(e.high)]
    for a in e.assumptions:
        parts += [f"{a.value:g}", f"{a.value:,.0f}", f"{a.value * 100:g}%"]
    return numbers(" ".join(parts))


def _keep(text: str, allowed: set[str]) -> tuple[str, int]:
    sentences = [s for s in _SENT.split(text.strip()) if s]
    kept = [s for s in sentences if numbers(s) <= allowed]
    return " ".join(kept), len(sentences) - len(kept)


def _signal_numbers(signals) -> set[str]:
    return numbers(" ".join(f"{s.claim} {s.source.quote} {s.source.excerpt} {s.source.title}" for s in signals))


def ground_new_touchpoints(touchpoints, signals) -> tuple[list, dict]:
    """A5: a new touchpoint idea may use only numbers its OWN cited signals state (years, regulation IDs, prices,
    percents). Rationale sentences with other numbers are removed; an idea whose name has one is dropped.
    Existing touchpoints pass through (ground_numbers checks them later against all inputs)."""
    by_id = {s.id: s for s in signals}
    stats = {"rationale_sentences_removed": 0, "ideas_dropped": 0}
    out = []
    for t in touchpoints:
        if t.status != "new":
            out.append(t)
            continue
        allowed = _signal_numbers([by_id[i] for i in t.signal_ids if i in by_id])
        if not numbers(t.name) <= allowed:
            stats["ideas_dropped"] += 1
            continue
        rationale, n = _keep(t.rationale, allowed)
        stats["rationale_sentences_removed"] += n
        out.append(t.model_copy(update={"rationale": rationale}) if n else t)
    return out, stats


def ground_numbers(state, deps, catalog_text: str | None = None) -> dict:
    catalog_text = _catalog_text() if catalog_text is None else catalog_text
    inputs = numbers(" ".join(f"{s.claim} {s.source.quote} {s.source.excerpt} {s.source.title}"
                              for s in state.get("signals") or []) + " " + catalog_text)
    stats = {"sentences_removed": 0, "ideas_dropped": 0, "other_sentences_removed": 0}
    opps = []
    for o in state.get("opportunities") or []:
        allowed = inputs | _estimate_numbers(o)
        cited = [c for c in o.whats_happening_cited if numbers(c.sentence) <= allowed]
        stats["sentences_removed"] += len(o.whats_happening_cited) - len(cited)
        if o.whats_happening_cited and not cited:
            stats["ideas_dropped"] += 1
            continue
        why, n_why = _keep(o.why_flowcode, allowed)
        play, n_play = _keep(o.flowcode_play, allowed)
        stats["other_sentences_removed"] += n_why + n_play
        update = {"why_flowcode": why or o.why_flowcode, "flowcode_play": play}
        if o.whats_happening_cited:
            update |= {"whats_happening_cited": cited, "whats_happening": " ".join(c.sentence for c in cited)}
        opps.append(o.model_copy(update=update))
    tps = []
    for t in state.get("touchpoints") or []:
        rationale, n = _keep(t.rationale, inputs)
        stats["other_sentences_removed"] += n
        tps.append(t.model_copy(update={"rationale": rationale or t.rationale}) if n else t)
    return {"opportunities": opps, "touchpoints": tps, "ground_stats": stats}
