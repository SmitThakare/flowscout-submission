"""glance: the "At a glance" card for sales reps. Four short lines about the company, each backed by the run's
own verified signals. One cheap-model call (about a cent); lines without a known source are dropped."""
import re

from pydantic import BaseModel, Field

from flowscout.config import CHEAP_MODEL
from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.models import GlanceLine

LABELS = ["What they sell", "How they sell", "Size", "Why Flowcode"]
MAX_SIGNALS = 80

SYSTEM = """You write a four-line company brief for a Flowcode sales rep who has 20 seconds before a call.
Flowcode turns physical and digital touchpoints (packaging, displays, events, ads, links) into identified,
measurable connections (FlowIDs).

Return exactly these labels, each one plain sentence of at most 25 words:
- What they sell: product lines and price points.
- How they sell: the channels (own site, retailers by name, dealers, distributors, markets).
- Size: the company's OWN footprint and scale facts (countries, its own stores, units, customers, ranking claims; \
say "company claim" for self-reported). Never a partner's, retailer's or distributor's numbers (a distributor's store \
count is not the company's size).
- Why Flowcode: the one gap Flowcode closes for this company, from the facts above.
Use only facts stated in the signals below. Give the ids of the signals behind each line in signal_ids.
If no signal supports a line, leave it out. No hype, no numbers that are not in a signal."""


def own_size(text: str, partners) -> str:
    """The Size line with every sentence that names a partner (retailer, distributor, sponsor...) removed: only the
    company's own numbers stay. Used when the card is written and when a saved card is shown."""
    names = [p.name for p in partners or [] if p.name and len(p.name) > 2]
    keep = [s for s in re.split(r"(?<=[.!?])\s+", (text or "").strip())
            if s and not any(re.search(rf"\b{re.escape(n)}\b", s, re.I) for n in names)]
    return " ".join(keep).strip()


_NON_USD = {"€": "EU", "EUR": "EU", "£": "UK", "GBP": "UK", "SEK": "Sweden", "CHF": "Switzerland"}
_NON_USD_RX = re.compile(r"€|£|\b(?:EUR|GBP|SEK|CHF)\b")


def us_prices(text: str) -> str:
    """US market by default (Flowcode is US): never € and $ in one range. A line mixing them loses its price clause;
    a line priced only in another currency is labelled with its region ("EU: ..."); a USD-only line is unchanged."""
    text = (text or "").strip()
    m = _NON_USD_RX.search(text)
    if not m:
        return text
    if "$" in text:  # mixed: cut at the clause that starts the price range
        cut = re.search(r",?\s*(?:from|e\.g\.|priced at|starting at|at|for)?\s*(?:€|£|\b(?:EUR|GBP|SEK|CHF)\b)", text)
        head = text[:cut.start()].rstrip(" ,;:") if cut else text
        return head + ("." if head and not head.endswith(".") else "")
    region = _NON_USD.get(m.group(0), "Non-US")
    return f"{region}: {text}"


def own_glance(lines: list[GlanceLine], partners) -> list[GlanceLine]:
    out = []
    for g in lines:
        if g.label == "Size":
            text = own_size(g.text, partners)
            if not text:
                continue
            g = g.model_copy(update={"text": text})
        if g.label == "What they sell":
            g = g.model_copy(update={"text": us_prices(g.text)})
        out.append(g)
    return out


class GlanceDraft(BaseModel):
    label: str
    text: str
    signal_ids: list[str] = Field(default_factory=list)


class Glance(BaseModel):
    lines: list[GlanceDraft]


def glance(state: RunState, deps: Deps) -> dict:
    company = state.get("company")
    signals = list(state.get("signals") or [])[:MAX_SIGNALS]
    if company is None or not signals:
        return {}
    known = {s.id for s in signals}
    partners = "; ".join(f"{p.name} ({p.role})" for p in state.get("partners") or [])
    campaigns = "; ".join(c.name for c in state.get("campaigns") or [])
    user = (f"Company: {company.name}" + (f", part of {company.parent}" if company.parent else "") +
            f" ({company.domain or 'no domain'})\nPartners: {partners or 'none'}\nCampaigns: {campaigns or 'none'}\n"
            "Signals (id | date | claim | quote):\n" +
            "\n".join(f"{s.id} | {s.source.date or 'undated'} | {s.claim}{' (disputed)' if s.conflict else ''} | "
                      f"{s.source.quote[:240]}" for s in signals))
    draft = deps.llm.parse(model=CHEAP_MODEL, system=SYSTEM, user=user, schema=Glance)
    lines: list[GlanceLine] = []
    for d in draft.lines:
        ids = [i for i in d.signal_ids if i in known]
        if d.label in LABELS and ids and d.text.strip() and d.label not in {g.label for g in lines}:
            lines.append(GlanceLine(label=d.label, text=d.text.strip(), signal_ids=ids))
    lines = own_glance(lines, state.get("partners") or [])
    lines.sort(key=lambda g: LABELS.index(g.label))
    return {"glance": lines} if lines else {}
