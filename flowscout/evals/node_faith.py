"""Per-node faithfulness (item 5).

Hirsch, Wan, Wang, Stengel-Eskin, Bansal, Dagan, "Who is the Agent to Blame? Localizing Faithfulness and Citation
Mistakes in Agentic Deep Research" (arXiv 2608.24306, EMNLP 2026): checking each agent's output against its own
inputs pinpoints which agent introduced an error; in one system they studied (AI-Q), 84.7% of final-report errors
originated at the orchestrator.

We check what each LLM node wrote, as saved in the run, against what that node was given, with code (no model, $0):
- hallucination: a number (count, price, percent, year) in the output that appears in none of the node's inputs;
- uncited input reliance: a number that appears in the inputs, but only in sources the item doesn't cite;
- uncited output: an item that cites nothing;
- insufficient citations: an item that cites ids that aren't in the node's inputs.
Note: the skeptic (item 4) edits journeys_and_match's sentences, so in runs with it, errors on those sentences belong to
"journeys_and_match (+ skeptic)".
"""
import json
import re

from flowscout.config import DATA_DIR
from flowscout.models import CompanyRun

_NUM = re.compile(r"[$€£]?\d[\d,.]*\d%?|[$€£]?\d%?")
TYPES = ("hallucination", "uncited_input_reliance", "uncited_output", "insufficient_citations")
EXAMPLES = 3


def numbers(text: str) -> set[str]:
    """Numbers worth checking (2+ digits, or with a currency or percent sign), as bare digit strings."""
    out = set()
    for m in _NUM.findall(text or ""):
        digits = re.sub(r"[^\d]", "", m.split(".")[0] if m.count(".") == 1 and m.endswith(".") else m)
        if len(digits) >= 2 or m[0] in "$€£" or m.endswith("%"):
            out.add(digits.lstrip("0") or "0")
    return out


def _catalog_text() -> str:
    """Only Flowcode's customer-story results and quotes (the benchmarks writers may cite), not the whole 1.3 MB
    catalog: almost any number appears somewhere in it, which would hide hallucinated numbers."""
    try:
        cat = json.loads((DATA_DIR / "flowcode_catalog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return " ".join(f"{c.get('brand', '')} {' '.join(map(str, c.get('results') or []))} "
                    f"{' '.join(map(str, c.get('quotes') or []))}" for c in cat.get("cases", []))


def _signal_text(s) -> str:
    return " ".join([s.claim, s.source.quote, s.source.excerpt, s.source.title])


def _check(items, by_id, extra_inputs: str, needs_citation: bool) -> dict:
    """items: (label, text, cited ids or None when the node does not cite)."""
    all_nums = numbers(" ".join(_signal_text(s) for s in by_id.values()) + " " + extra_inputs)
    by_type = dict.fromkeys(TYPES, 0)
    errors, examples = 0, []
    for label, text, ids in items:
        found: list[tuple[str, str]] = []
        if ids is not None:
            if needs_citation and not ids:
                found.append(("uncited_output", "cites nothing"))
            missing = [i for i in ids if i not in by_id]
            if missing:
                found.append(("insufficient_citations", f"cites unknown ids {missing}"))
        cited_nums = numbers(" ".join(_signal_text(by_id[i]) for i in (ids or []) if i in by_id)) if ids else set()
        for n in sorted(numbers(text)):
            if n not in all_nums:
                found.append(("hallucination", f"{n} is in none of the node's inputs"))
            elif ids is not None and ids and n not in cited_nums and n not in numbers(extra_inputs):
                found.append(("uncited_input_reliance", f"{n} comes from a source it does not cite"))
        for t in {k for k, _ in found}:
            by_type[t] += 1
        if found:
            errors += 1
            if len(examples) < EXAMPLES:
                examples.append({"item": label, "text": text[:200], "type": found[0][0],
                                 "detail": f"{found[0][1]}: \"{text[:120]}\""})
    n = len(items)
    return {"items": n, "errors": errors, "by_type": by_type, "rate": errors / n if n else None,
            "examples": examples}


def node_faithfulness(run: CompanyRun, catalog_text: str | None = None) -> list[dict]:
    catalog_text = _catalog_text() if catalog_text is None else catalog_text
    by_id = {s.id: s for s in run.signals}
    opp_text = " ".join(f"{o.title} {o.whats_happening} {o.why_flowcode} {o.flowcode_play} {o.next_step} "
                        f"{o.est_monthly_flowids.low:,} {o.est_monthly_flowids.mid:,} {o.est_monthly_flowids.high:,} "
                        + " ".join(f"{a.value:g}" for a in o.est_monthly_flowids.assumptions)
                        for o in run.opportunities)
    journeys = []
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        if o.whats_happening_cited:
            journeys += [(f"idea #{o.rank}", c.sentence, list(c.signal_ids)) for c in o.whats_happening_cited]
        else:
            journeys.append((f"idea #{o.rank}", o.whats_happening, list(o.signal_ids)))
    tps = [t for t in run.touchpoints if t.status == "existing"]
    ideas = [t for t in run.touchpoints if t.status == "new"]
    intel = ([(f"campaign {c.name}", c.name, list(c.signal_ids)) for c in run.campaigns]
             + [(f"contact {c.name}", f"{c.name}, {c.title}", list(c.signal_ids)) for c in run.contacts])
    contacts_text = " ".join(f"{c.name} {c.title} {c.org}" for c in run.contacts)
    kits = [(f"email for {k.opportunity_id}",
             " ".join([k.email_subject, k.email_body, *k.talk_track, k.pilot]), None) for k in run.rep_kits]
    rows = [
        ("touchpoints", [(f"touchpoint {t.name}", f"{t.name}. {t.rationale}", list(t.signal_ids)) for t in tps],
         "", True),
        ("ideate_touchpoints", [(f"idea {t.name}", f"{t.name}. {t.rationale}", list(t.signal_ids)) for t in ideas],
         "", False),
        ("account_intel", intel, "", True),
        ("journeys_and_match", journeys, catalog_text, True),
        ("rep_kit", kits, f"{opp_text} {contacts_text} {catalog_text}", False),
    ]
    return [{"node": name, **_check(items, by_id, extra, needs)} for name, items, extra, needs in rows]
