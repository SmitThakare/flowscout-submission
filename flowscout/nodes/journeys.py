"""journeys_and_match: turn touchpoints (existing + invented) into concrete Flowcode opportunities.

One strong-model call drafts opportunities, including multi-step journeys linked by one FlowID. Code
then owns everything that must be true: ids, sources (from verified signals only), play type and
precedent (from the catalog), canonical product names, and the FlowID estimate's grounding.
"""
import re
from collections import Counter

from pydantic import BaseModel, Field, ValidationError

from flowscout.catalog.build import _docs_proof, _docs_terms, _pkey, _product_aliases
from flowscout.committee import assign_committee
from flowscout.catalog.context import allowed_variants, entry_products, flowcode_context
from flowscout.catalog.knowledge import resolve_product
from flowscout.config import STRONG_MODEL
from flowscout.deps import Deps
from flowscout.estimate import estimate_flowids
from flowscout.graph.state import RunState
from flowscout.models import (Assumption, ChannelKind, CitedSentence, Confidence, ControlledBy, JourneyStep,
                              Opportunity, Signal, Stage, Touchpoint)
from flowscout.nodes.ideate import _products
from flowscout.nodes.touchpoints import _line
from flowscout.scoring import is_weak_source

SYSTEM = """You are Flowcode's best solutions strategist. You turn one company's touchpoints into \
concrete, sellable Flowcode opportunities that a sales rep can take into a first meeting tomorrow.

What Flowcode does: touchpoint -> connection (scan or click) -> identify (FlowID) -> personalize \
(Smart Rules) -> capture first-party data -> 2-way CRM sync -> measure (offline-to-online attribution). \
A FlowID is one identified person, persistent across every connection; it is also how Flowcode bills \
(monthly FlowIDs), so opportunities that identify many people, repeatedly, are bigger deals.

Flowcode products, use these exact names and no others: {products}.
Flowcode's words, use them (say "connections", never "scans"): {terms}

Your job:
1. Read the touchpoints. "existing" ones are shown by the verified signals; "new" ones are ideas the \
model proposed in an earlier step, anchored to signals. Build opportunities on both. When an opportunity rests on a "new" \
touchpoint, say in why_flowcode that it is a proposed touchpoint, not something the company does today.
Cross-check every proposed placement against all verified signals, including existing codes, app onboarding and brand or retailer tools. If a placement already exists, pitch a measurable improvement to it and ask who controls it. When the target SKU, channel or market is unclear, make it a discovery question.
Treat ended campaigns as precedent. Use their dates and any confirmed future edition to propose a follow-up, and ask about the next activation if timing is missing. A date on a source is not the campaign end date. Never assume a renewal or use an estimated edition as proof the brand is participating.
2. Return up to 8 substantiated opportunities, strongest first. Return fewer when evidence is thin. \
Lead with the smallest pilot that can prove value: one controllable placement, one customer action, \
and one outcome the owner can measure. For example, a dealer display code to a demo-request form can \
measure qualified requests by store without needing dealer checkout data.
3. Use multiple journey steps only when they solve a real customer problem. Treat additional placements, \
CRM integration, identity matching and revenue attribution as later phases unless the evidence establishes \
the required access. Do not promise recognition across devices, access to retailer checkout data, or \
sales lift. Name the prerequisite and the simpler pilot measurement where relevant.

Each opportunity:
- title: specific (name the product, retailer, campaign or event), not a category.
- touchpoint: the primary touchpoint's name exactly as listed (the entry step for a journey); \
controlled_by and lifecycle_stage of that touchpoint.
- whats_happening_sentences: 1-3 short factual sentences (never more than 4) of what the company is doing now, each \
{{sentence, signal_ids}} with the ids of the signals that state that sentence's facts. Take facts only \
from those signals; no facts from memory; no invented numbers, dates, partners or launches. A sentence \
no listed signal supports is deleted.
- flowcode_play: one line (at most 25 words) a rep can say: the touchpoint(s), the Flowcode products \
and what the FlowID unlocks.
- why_flowcode: explain who connects, why they would, what the pilot measures, and which verified or \
unconfirmed dependency can stop it. Describe identity capture, personalization or CRM sync only when \
they are needed for this pilot. At most 90 words.
- flowcode_products: every product the opportunity needs, including the entry product that fits each \
touchpoint's channel_kind: a physical touchpoint needs Flowcodes® (or GS1 Code Templates on \
retail-scanned packaging); a digital touchpoint (email, SMS, social, creator posts, listings, web, \
streaming descriptions) needs FlowURLs™ (a FlowHubs™ page reached by that link is the destination); a \
"both" touchpoint needs a code and a link. Do not default every opportunity to FlowHubs™: use FlowURLs™ \
wherever the company reaches people by link. For a journey, list only products that a journey step \
uses or that why_flowcode names (FlowID when a step captures data); a product in neither is removed.
- flowhub_variant: the FlowHub variant this opportunity's hub is (e.g. ShopperHub), only a name from the \
allowed list in the Flowcode knowledge, when the product profiles or industry fit it; otherwise "".
- journey_steps: order (1, 2, 3...), touchpoint_id (an exact id from the touchpoint list, nothing else), \
action (what the person does and sees), flowcode_products for that step: every Flowcode product the step \
uses, i.e. the entry product fitting that touchpoint's channel_kind (as above) plus each other product at \
work in that step (FlowHubs™, FlowID, Smart Rules, 2-way CRM sync, Audience Builder...), data_captured (what the FlowID \
learns at that step). A single-touchpoint opportunity may have one step or none.
- signal_ids: the ids of every signal the facts rest on, including those behind the touchpoints you \
use. At least one must be a dated, current signal; never rest an opportunity only on undated, \
(background) or (conflict with X) signals.
- play_id: the id of the Flowcode play below that this opportunity applies, or null if none truly fits \
(do not stretch a play to fit; a new play is a valid answer).
- feasibility 1 to 5: can this company and Flowcode ship it within a quarter with products and touchpoints that \
exist today (5) or does it need new partners, builds or approvals (1)? Prefer realistic ideas over novel ones.
- actionability 1 to 5: is the next step concrete enough for a rep to act on this week: who, what, when (5)?
- buying_committee: job titles (never names) of the economic_buyer (owns the budget), technical_evaluator (checks it \
works with their systems), champion (wants it and will push it inside) and blocker (most likely to say no) for THIS \
idea. Titles must fit the idea: packaging or inserts → packaging or product lead; CRM sync → CRM or marketing ops; \
retail displays → channel or retail marketing; events → events or field marketing; e-commerce → e-commerce lead.
- fit_score 0 to 30 with fit_rationale (one or two sentences on why that score):
  25-30: a Flowcode product directly serves a current, sourced initiative at a touchpoint the brand \
can place a code on;
  15-24: strong fit but it needs a retailer or partner to agree, or rests on one assumption;
  5-14: plausible but indirect, or the evidence is thin;
  0-4: weak. Thin evidence means a low fit score, never invented support.
- confidence: high, medium or low, from the strength and recency of the evidence.
- buyer_role: the role that owns the business outcome and can approve the pilot (a title, never a person's name). \
next_step: a concrete ask to that owner. Name the placement or data access to confirm and the baseline \
or success metric to agree on. Treat retailer or agency approval as a dependency where they control the placement.
- The FlowID estimate inputs, each an assumption {{name, value, source_url, is_estimate}}. Code computes \
monthly FlowIDs = units_per_year x reach x identify_rate / 12, so get the inputs right and state your \
method in each name:
  units_per_year: units sold or people reached per year at this touchpoint. source_url is the URL of \
one of this opportunity's signals ONLY if that signal states the number; otherwise source_url null, \
is_estimate true, and say how you estimated it in the name, labeled "model estimate".
  reach: 0 to 1, the share of those units or people who actually meet the touchpoint. Same sourcing \
rule as units_per_year.
  identify_rate: 0 to 1, the share of people reached who connect and become an identified FlowID. \
Use Flowcode's published results (e.g. Waterpik 76%, Love Corn 62%) as context only when the conversion \
action and denominator are comparable. Otherwise use a conservative model estimate and say what pilot \
data would replace it. When comparable, state the benchmark and the discount in the \
name (e.g. "identify rate: Waterpik 76% registration benchmark, discounted to 30% for a shelf quiz"). \
It is an estimate: is_estimate true. source_url only if it is the exact URL of a Flowcode customer \
case listed below, otherwise null.

Never invent facts about the company. Only the touchpoint ideas and the estimates may be yours, and \
they must be labeled as such."""

USER = """Company: {name}

Segment definition:
{segment}

Touchpoints (id | status | name | stage | controlled_by | channel_kind | can_place_code | signal ids | rationale):
{touchpoints}

Verified signals (id | date | claim | quote | url):
{signals}

Campaigns (name | status | start | end | timing guidance | supporting signal ids):
{campaigns}

Flowcode plays (id | name | touchpoints | stages | products | proven in | precedent):
{plays}

Flowcode published results (benchmarks for identify_rate):
{proof}
"""


class DraftCommittee(BaseModel):
    """Job titles (never names) of the buying committee this idea needs. Practitioner practice, not research."""
    economic_buyer: str = ""
    technical_evaluator: str = ""
    champion: str = ""
    blocker: str = ""


class DraftOpp(BaseModel):
    title: str
    touchpoint: str
    controlled_by: ControlledBy
    lifecycle_stage: Stage
    whats_happening_sentences: list[CitedSentence] = Field(default_factory=list)
    flowcode_play: str
    why_flowcode: str
    flowcode_products: list[str] = Field(default_factory=list)
    flowhub_variant: str = ""
    journey_steps: list[JourneyStep] = Field(default_factory=list)
    signal_ids: list[str] = Field(default_factory=list)
    fit_rationale: str
    fit_score: int
    feasibility: int | None = None  # 1-5 (item 7)
    actionability: int | None = None  # 1-5 (item 7)
    buying_committee: DraftCommittee | None = None  # role titles, never names (item 9)
    buyer_role: str
    next_step: str
    confidence: Confidence
    play_id: str | None = None
    units_per_year: Assumption
    reach: Assumption
    identify_rate: Assumption


class Draft(BaseModel):
    opportunities: list[DraftOpp]


DraftOpp.model_rebuild()


def _tp_line(t: Touchpoint) -> str:
    return (f"{t.id} | {t.status} | {t.name} | {t.lifecycle_stage} | {t.controlled_by} | "
            f"{t.channel_kind} | {t.can_place_code} | {', '.join(t.signal_ids)} | {t.rationale}")


def _plays_text(deps: Deps) -> str:
    catalog = deps.catalog
    if catalog is None or not catalog.plays:
        return "(no Flowcode plays available: set play_id null)"
    lines = []
    for p in catalog.plays:
        prec = (f"{p.precedent.brand} ({p.precedent.industry}): {p.precedent.result}"
                if p.precedent else "-")
        lines.append(f"{p.id} | {p.name} | {', '.join(p.touchpoints) or '-'} | "
                     f"{', '.join(p.lifecycle_stages) or '-'} | {', '.join(p.flowcode_products) or '-'} | "
                     f"{', '.join(p.industries_proven) or '-'} | {prec}")
    return "\n".join(lines)


def _proof_text(deps: Deps) -> str:
    catalog = deps.catalog
    if catalog is not None and catalog.cases:
        return "\n".join(f"- {c.brand} ({c.industry}): {'; '.join(c.results) or '-'} | {c.source_url or '-'}"
                         for c in catalog.cases)
    return "\n".join(f"- {p}" for p in _docs_proof()) + "\n(no case URLs available: identify_rate source_url null)"


_TEAM_ESTIMATE = re.compile(r"\bteam estimate\b", re.I)
HUB = "FlowHubs™"
FLOWID = "FlowID"
# How a pitch names each product in prose. A bare "Flowcode" is the company, not Flowcodes®, and a bare
# "codes" is too generic, so the entry code product is recognised only by its own name.
_CRM = r"(?:the |their |its |[\w.]+'s )?crm"
_MENTIONS = {
    "Flowcodes®": r"flowcodes|flowcode®|flowtags?",
    "FlowURLs™": r"flowurls?",
    "FlowHubs™": r"flowhubs?|flowpages?",
    "FlowID": r"flowids?|data propert(?:y|ies)",
    "Smart Rules": r"smart ?rules?",
    "SmartFlow": r"smartflow",
    "Audience Builder": r"audience builder",
    "2-way CRM sync": (rf"(?:2|two)[- ]way (?:crm )?sync\w*|crm sync\w*|sync\w* (?:2|two)[- ]ways? (?:to|with) {_CRM}"
                       rf"|sync\w* (?:\w+ ){{0,3}}(?:to|with) {_CRM}"),
    "Conversion Pixel / Shopify Revenue Pixel": r"conversion pixel|(?:shopify )?revenue pixel",
    "GS1 Code Templates": r"gs1",
    "Workspaces + Enterprise Governance": r"workspaces?|enterprise governance",
    "API / Dev Portal": r"api|dev portal",
}


def named_products(text: str, aliases: dict[str, str]) -> list[str]:
    """Canonical products (known to aliases) that the text names, in order of first mention."""
    known = set(aliases.values())
    hits = []
    for name, pat in _MENTIONS.items():
        m = re.search(rf"(?<![\w-])(?:{pat})(?![\w])", text, re.I) if name in known else None
        if m:
            hits.append((m.start(), name))
    return [n for _, n in sorted(hits)]


class ChannelFit:
    """Entry-product rule per touchpoint channel_kind (from the channel matrix, docs defaults otherwise).

    physical: a code (Flowcodes® / GS1 Code Templates); digital: a link (FlowURLs™) or a FlowHubs™
    destination reached by link; both: a code and a link. The missing primary product is added only
    when unambiguous: a physical step that names only a link product (or a digital step naming only a
    code) may sit on a mis-labelled touchpoint, so it is reported, not changed."""

    def __init__(self, catalog) -> None:
        self.codes = entry_products(catalog, "physical") or ["Flowcodes®"]
        self.links = entry_products(catalog, "digital") or ["FlowURLs™"]

    def apply(self, products: list[str], kind: ChannelKind) -> tuple[list[str], str]:
        """-> (products, "ok" | "fixed" | "violation")."""
        has_code = any(p in self.codes for p in products)
        has_link = any(p in self.links or p == HUB for p in products)
        has_url = any(p in self.links for p in products)
        add: list[str] = []
        if kind in ("physical", "both") and not has_code:
            if kind == "physical" and has_url:
                return products, "violation"
            add.append(self.codes[0])
        if kind in ("digital", "both") and not has_link:
            if kind == "digital" and has_code:
                return products, "violation"
            add.append(self.links[0])
        return (products + add, "fixed") if add else (products, "ok")


_REASON = re.compile(r"\b(because|since|due to|given that|as the code|reason)\b", re.I)


def ground_benchmark(a: Assumption, cases: list[tuple[str, str]]) -> Assumption:
    """A rate that names a Flowcode customer story gets that story's URL, set in code (the model left them empty).
    A rate above the benchmark it names is held at the benchmark unless the name states why it should be higher."""
    url = a.source_url or next((u for brand, u in cases if re.search(rf"\b{re.escape(brand)}", a.name, re.I)), None)
    value, name = a.value, a.name
    m = re.search(r"(\d+(?:\.\d+)?)\s*%[^.;]*benchmark|benchmark[^.;]*?(\d+(?:\.\d+)?)\s*%", a.name, re.I)
    if m:
        bench = float(m.group(1) or m.group(2)) / 100
        if value > bench + 1e-9 and not _REASON.search(a.name):
            value, name = bench, f"{a.name} (held at the benchmark: no reason given for raising it)"
    if url == a.source_url and value == a.value:
        return a
    return a.model_copy(update={"source_url": url, "value": value, "name": name})


def sentence_problem(cids: list[str], by_signal: dict) -> str | None:
    """Why a cited sentence can't stand in the main text: all its sources are weak (profiles, reposts, aggregators),
    or all are unverified (the page loaded but the quote isn't on it). None when it can stand."""
    srcs = [by_signal[i].source for i in cids if i in by_signal]
    if srcs and all(is_weak_source(s.url) for s in srcs):
        return "weak_only"
    if srcs and all(s.unverified for s in srcs):
        return "unverified_only"
    return None


def _ground(a: Assumption, key: str, allowed: set[str], hi: float | None,
            always_estimate: bool = False) -> Assumption:
    """Keep a source_url only when it is one we can verify; clamp the value to its range."""
    value = max(0.0, a.value)
    if hi is not None:
        value = min(hi, value)
    url = a.source_url if a.source_url and a.source_url in allowed else None
    name = _TEAM_ESTIMATE.sub("model estimate", a.name.strip()) or key
    return Assumption(name=name, value=value, source_url=url,
                      is_estimate=always_estimate or a.is_estimate or url is None)


def journeys_and_match(state: RunState, deps: Deps) -> dict:
    tps: list[Touchpoint] = state.get("touchpoints") or []
    signals: list[Signal] = state.get("signals") or []
    if not tps or not signals:
        return {"opportunities": []}
    prior = list(state.get("errors") or [])
    aliases = _product_aliases(_products(deps))
    catalog = deps.catalog
    terms = catalog.terms if catalog is not None and catalog.terms else _docs_terms()
    try:
        draft = deps.llm.parse(
            model=STRONG_MODEL,
            system=SYSTEM.format(products=", ".join(dict.fromkeys(aliases.values())),
                                 terms=", ".join(f'"{t}"' for t in terms))
            + "\n\nFlowcode knowledge:\n" + flowcode_context(catalog, deps.segment),
            user=USER.format(name=state["company"].name, segment=deps.segment.raw_markdown,
                             touchpoints="\n".join(_tp_line(t) for t in tps),
                             signals="\n".join(_line(s, for_claims=True) for s in signals),
                             campaigns="\n".join(
                                 f"{c.name} | {c.status} | {c.start or 'unknown'} | {c.end or 'unknown'} | "
                                 f"{c.pitch_window or 'none'} | {', '.join(c.signal_ids)}"
                                 for c in state.get("campaigns") or []
                             ) or "(none)",
                             plays=_plays_text(deps), proof=_proof_text(deps)),
            schema=Draft,
            effort="high",
        )
    except Exception as e:  # includes LLMRefused: never crash the run
        return {"opportunities": [], "errors": prior + [f"journeys: {e}"]}

    by_signal = {s.id: s for s in signals}
    by_tp = {t.id: t for t in tps}
    plays = {p.id: p for p in catalog.plays} if catalog is not None else {}
    case_urls = ({c.source_url for c in catalog.cases if c.source_url} if catalog is not None else set())
    case_brands = ([(c.brand, c.source_url) for c in catalog.cases if c.source_url and c.brand]
                   if catalog is not None else [])

    variants = {_pkey(v): v for v in allowed_variants(catalog)}
    fit = ChannelFit(catalog)
    by_name = {_pkey(t.name): t for t in tps}
    channel: Counter[str] = Counter()

    def canon(names: list[str]) -> list[str]:
        # a FlowHub variant name (ShopperHub, ...) in a product list means FlowHubs™
        return list(dict.fromkeys(c for c in (resolve_product(n, aliases) or (HUB if _pkey(n) in variants else None)
                                              for n in names) if c))

    def fitted(products: list[str], tp: Touchpoint | None) -> list[str]:
        if tp is None:
            return products
        products, status = fit.apply(products, tp.channel_kind)
        channel[status] += 1
        return products

    dropped: Counter[str] = Counter()
    uncited = unknown_variant = weak_only = unused = unverified_only = 0
    opps: list[Opportunity] = []
    for d in draft.opportunities:
        cited: list[CitedSentence] = []
        for c in d.whats_happening_sentences:
            cids = list(dict.fromkeys(i for i in c.signal_ids if i in by_signal))
            if not (c.sentence.strip() and cids):
                uncited += 1
            elif (problem := sentence_problem(cids, by_signal)) == "weak_only":
                weak_only += 1  # a personal profile or deal site may back a sentence, never alone
            elif problem == "unverified_only":
                unverified_only += 1  # its quote is not on its page or archive: out of the main text
            else:
                cited.append(CitedSentence(sentence=c.sentence.strip(), signal_ids=cids))
        ids = list(dict.fromkeys([i for i in d.signal_ids if i in by_signal]
                                 + [i for c in cited for i in c.signal_ids]))
        products = canon(d.flowcode_products)
        if not ids:
            dropped["no_valid_signal"] += 1
            continue
        if any(s.touchpoint_id not in by_tp for s in d.journey_steps):
            dropped["unknown_touchpoint"] += 1
            continue
        if not cited:
            dropped["no_cited_sentence"] += 1
            continue
        sources = [by_signal[i].source for i in ids]
        if not any(by_signal[i].source.date is not None and not by_signal[i].background
                   and not by_signal[i].conflict for i in ids):
            dropped["no_current_source"] += 1
            continue
        signal_urls = {s.url for s in sources}
        steps = [s.model_copy(update={"order": n, "flowcode_products": fitted(canon(s.flowcode_products),
                                                                               by_tp[s.touchpoint_id])})
                 for n, s in enumerate(sorted(d.journey_steps, key=lambda s: s.order), 1)]
        if not steps:  # a single-touchpoint opportunity is checked against its own touchpoint
            products = fitted(products, by_tp.get(d.touchpoint) or by_name.get(_pkey(d.touchpoint)))
        variant = d.flowhub_variant.strip()
        hub_variants = list(dict.fromkeys(
            variants[k] for k in [_pkey(variant)] + [_pkey(n) for n in d.flowcode_products] if k in variants))
        if variant and _pkey(variant) not in variants:
            unknown_variant += 1
        if steps:
            # A journey's products are what its steps use and what its pitch (why_flowcode) names, plus
            # FlowID when a step captures data: the model's own order first, then step order, then pitch
            # order. A listed product named in neither is padding.
            used = [p for s in steps for p in s.flowcode_products]
            if any(s.data_captured for s in steps):
                used.append(FLOWID)
            used += named_products(d.why_flowcode, aliases)
            kept = [p for p in products if p in used]
            unused += len(products) - len(kept)
            products = list(dict.fromkeys(kept + used))
            if HUB not in products:
                hub_variants = []  # a hub variant no step uses is padding too
        elif hub_variants and HUB not in products:
            products.append(HUB)
        if not products:
            dropped["no_valid_product"] += 1
            continue
        play = plays.get(d.play_id) if d.play_id else None
        play_type = catalog.play_type(play, deps.segment) if play is not None else "new"
        estimate = estimate_flowids(_ground(d.units_per_year, "units_per_year", signal_urls, None),
                                    _ground(d.reach, "reach", signal_urls, 1.0),
                                    ground_benchmark(_ground(d.identify_rate, "identify_rate", case_urls, 1.0,
                                                             always_estimate=True), case_brands))  # fix 1e
        touchpoint = by_tp[d.touchpoint].name if d.touchpoint in by_tp else d.touchpoint
        try:
            opps.append(Opportunity(
                id=f"opp-{len(opps) + 1}", title=d.title, touchpoint=touchpoint,
                controlled_by=d.controlled_by, lifecycle_stage=d.lifecycle_stage,
                whats_happening=" ".join(c.sentence for c in cited), whats_happening_cited=cited,
                flowcode_play=d.flowcode_play.strip(), why_flowcode=d.why_flowcode,
                flowcode_products=products, flowhub_variants=hub_variants, play_type=play_type,
                precedent=play.precedent if play is not None and play_type != "new" else None,
                journey_steps=steps, signal_ids=ids, sources=sources, fit_rationale=d.fit_rationale,
                fit_score=min(30, max(0, d.fit_score)), est_monthly_flowids=estimate,
                feasibility=max(1, min(5, d.feasibility)) if d.feasibility is not None else None,
                actionability=max(1, min(5, d.actionability)) if d.actionability is not None else None,
                buying_committee=assign_committee(
                    d.buying_committee.model_dump() if d.buying_committee else {}, state.get("contacts") or [],
                    by_signal, state["company"].domain,
                    idea_text=" ".join([d.title, *(c.sentence for c in cited)])),
                buyer_role=d.buyer_role, next_step=d.next_step, confidence=d.confidence))
        except ValidationError:  # defensive: an invalid opportunity is dropped, never fatal
            dropped["invalid"] += 1

    out: dict = {"opportunities": opps}
    notes = [f"journeys:dropped:{n}:{reason}" for reason, n in dropped.items()]
    for key, n in (("channel_fix", channel["fixed"]), ("channel_violation", channel["violation"]),
                   ("uncited_sentence", uncited), ("unknown_variant", unknown_variant),
                   ("weak_only_sentence", weak_only), ("unverified_only_sentence", unverified_only),
                   ("unused_product", unused)):
        if n:
            notes.append(f"journeys:{key}:{n}")
    if not any(len(o.journey_steps) >= 3 for o in opps):
        notes.append("journeys:no_multistep")  # the prompt asks for at least one 3+ step FlowID journey
    if notes:
        out["errors"] = prior + notes
    return out
