"""Segment triggers: curated official rules and events that apply to many companies in a segment (docs/industries.md,
"Segment triggers"). Each has an official source URL, its date ("none" when the page states none) and the exact quote
the idea rests on; the quote must be on the cached page or the trigger's source is marked unverified (and the shipping
gate drops it).

A trigger applies to a company only when ONE of its shipped claims (the gated "What's happening" sentences, never the
unverified ones) shows the link: every "applies if" pattern matches that claim's sentence or its signals' claims and
quotes. A trigger idea then cites two sources: the rule (sentence 1, the official page) and the company fact (sentence
2, the shipped claim's own sentence and signals). The model writes only the play; both cited sentences' facts come from
those two sources."""
import re
from datetime import date

from pydantic import BaseModel

from flowscout.catalog.knowledge import resolve_product
from flowscout.estimate import estimate_flowids
from flowscout.models import (Assumption, CitedSentence, ControlledBy, Opportunity, PlayType, Signal, Source, Stage)
from flowscout.text import quote_in_text

_GROUP_SEP = " & "


class SegmentTrigger(BaseModel):
    id: str
    name: str
    url: str
    source_date: date | None
    quote: str
    applies_if: list[str]  # regexes; all must match one shipped claim


def parse_segment_triggers(value: str) -> list[SegmentTrigger]:
    """'id | name | url | YYYY-MM-DD or none | quote | pattern & pattern; ...' -> triggers; malformed entries skipped."""
    out = []
    for entry in value.split("; "):
        parts = [p.strip() for p in entry.split(" | ")]
        if len(parts) != 6 or not all(parts):
            continue
        tid, name, url, when, quote, applies = parts
        try:
            d = None if when.lower() == "none" else date.fromisoformat(when)
        except ValueError:
            continue
        out.append(SegmentTrigger(id=tid, name=name, url=url, source_date=d, quote=quote,
                                  applies_if=[g.strip() for g in applies.split(_GROUP_SEP) if g.strip()]))
    return out


def _claim_text(c: CitedSentence, by_id: dict[str, Signal]) -> str:
    return " ".join([c.sentence] + [f"{by_id[i].claim} {by_id[i].source.quote}" for i in c.signal_ids if i in by_id])


def match_trigger(t: SegmentTrigger, opportunities: list[Opportunity], by_id: dict[str, Signal]) -> CitedSentence | None:
    """A shipped claim whose text (its sentence plus its signals' claims and quotes) matches every pattern of the
    trigger, or None. Among those, the claim whose own sentence matches the most patterns wins (it states the link
    itself), then idea rank."""
    best, best_n = None, -1
    for o in sorted(opportunities, key=lambda o: o.rank):
        if o.no_support:
            continue
        for c in o.whats_happening_cited:
            if c.signal_ids and all(re.search(p, _claim_text(c, by_id), re.I) for p in t.applies_if):
                n = sum(1 for p in t.applies_if if re.search(p, c.sentence, re.I))
                if n > best_n:
                    best, best_n = c, n
    return best


def trigger_signal(t: SegmentTrigger, cache) -> Signal:
    """The trigger's official source as a signal: verified when its quote is on the cached page, else unverified."""
    page = cache.get(t.url)
    on_page = page is not None and page.status == 200 and (
        quote_in_text(t.quote, page.text) or quote_in_text(t.quote, page.full_text))
    return Signal(id=f"trigger-{t.id}", claim=t.name, channel="regulation", touchpoint=t.name,
                  controlled_by="brand", confidence="high" if on_page else "low",
                  source=Source(url=t.url, date=t.source_date, quote=t.quote, title=t.name,
                                verified_via="fetched" if on_page else None, unverified=not on_page,
                                date_basis="official"))


class TriggerDraft(BaseModel):
    """The model's part of a trigger idea: the play. The two cited sentences' facts come from the sources."""
    title: str
    rule_sentence: str  # one sentence restating only what the trigger's quote says
    touchpoint: str
    controlled_by: ControlledBy
    lifecycle_stage: Stage
    why_flowcode: str
    flowcode_play: str
    flowcode_products: list[str]
    play_type: PlayType
    fit_rationale: str
    fit_score: int
    feasibility: int
    actionability: int
    buyer_role: str
    next_step: str
    units_per_year: float
    reach: float
    identify_rate: float


def build_trigger_idea(oid: str, t: SegmentTrigger, d: TriggerDraft, rule: Signal, fact: CitedSentence,
                       by_id: dict[str, Signal], aliases: dict[str, str]) -> Opportunity | None:
    """An Opportunity citing the rule (sentence 1) and the company fact (sentence 2); None when the draft names no
    catalog product."""
    products = list(dict.fromkeys(p for p in (resolve_product(n, aliases) for n in d.flowcode_products) if p))
    if not products:
        return None
    ids = [rule.id] + [i for i in fact.signal_ids if i in by_id and i != rule.id]
    cited = [CitedSentence(sentence=d.rule_sentence.strip(), signal_ids=[rule.id]),
             CitedSentence(sentence=fact.sentence, signal_ids=[i for i in fact.signal_ids if i in by_id])]
    est = estimate_flowids(Assumption(name="units_per_year", value=d.units_per_year, source_url=None, is_estimate=True),
                           Assumption(name="reach", value=d.reach, source_url=None, is_estimate=True),
                           Assumption(name="identify_rate", value=d.identify_rate, source_url=None, is_estimate=True))
    sources = [rule.source] + [by_id[i].source for i in ids[1:]]
    return Opportunity(
        id=oid, title=d.title, touchpoint=d.touchpoint, controlled_by=d.controlled_by,
        lifecycle_stage=d.lifecycle_stage, whats_happening=" ".join(c.sentence for c in cited),
        whats_happening_cited=cited, why_flowcode=d.why_flowcode, flowcode_play=d.flowcode_play.strip(),
        flowcode_products=products, play_type=d.play_type, precedent=None, signal_ids=ids, sources=sources,
        fit_rationale=d.fit_rationale, fit_score=min(30, max(0, d.fit_score)), est_monthly_flowids=est,
        feasibility=max(1, min(5, d.feasibility)), actionability=max(1, min(5, d.actionability)),
        buyer_role=d.buyer_role, next_step=d.next_step, confidence="medium", trigger_id=t.id)
