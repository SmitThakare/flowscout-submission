"""ideate_touchpoints: invent new, specific touchpoints (diverge by lens -> critic -> novelty).

Every surviving idea is anchored to at least one dated, verified signal about what the company is
doing now. The idea itself is labeled "new"; only the signals it rests on are facts.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel, Field

from flowscout.catalog.build import _docs_products, _docs_proof, _docs_terms, _product_aliases
from flowscout.catalog.context import flowcode_context, touchpoint_checklist
from flowscout.catalog.knowledge import resolve_product
from flowscout.config import STRONG_MODEL
from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.models import ChannelKind, ControlledBy, Signal, Stage, Touchpoint
from flowscout.nodes.touchpoints import _line
from flowscout.text import normalize

LENSES = ["product_itself", "moments", "other_peoples_touchpoints", "flowcode_channels", "analogy",
          "flowcode_touchpoint_checklist"]

# One paragraph per lens, from the design spec section 4. Navimow examples illustrate the kind of
# thinking wanted; they are not facts about the company being researched.
LENS_PROMPTS = {
    "product_itself": (
        "The product itself: the device, dock/charging station, the robot's body, its screen/app error "
        "codes, replacement parts. Look at the physical object and everything that ships with it as "
        "surfaces that travel into homes and yards and stay there for years. (Illustration only, "
        "Navimow: a QR on the mower body so a neighbor who sees it can ask \"what's that robot?\")"
    ),
    "moments": (
        "Moments: unboxing, first run, first error, blade change, winterization, upgrade/trade-in of an "
        "old gas mower, end of life/recycling (EU battery rule). Find the moments in the owner's life "
        "with this product when they are motivated, confused or deciding, and put a code exactly where "
        "they are at that moment. (The lawn-care moments are illustrations; use this company's own.)"
    ),
    "other_peoples_touchpoints": (
        "Other people's touchpoints: retailers, installers, dealers, landscapers/fleets, HOAs, neighbors, "
        "reviewers, the brand's sponsorships. Look at the people and partners around the product who "
        "meet buyers the brand never sees, and where the brand could still place or co-place a code."
    ),
    "flowcode_channels": (
        "Every Flowcode channel: TV/broadcast, social, email, SMS, creator/influencer posts, online "
        "listings, streaming descriptions, events, packaging, retail (from the channel matrix). Walk "
        "each channel Flowcode connects and ask where this company is already active there and what a "
        "scannable (Flowcodes®) or clickable (FlowURLs™) connection would add."
    ),
    "analogy": (
        "Analogy: take each Flowcode customer case and ask \"what is this brand's version of it?\" "
        "(Illustration only: Lunchables pack -> Navimow box; NFL Seat Tags -> CES booth seats.) Use the "
        "Flowcode proof listed below; say which case you are adapting in the rationale."
    ),
    "flowcode_touchpoint_checklist": (
        "Flowcode touchpoint checklist: below is every touchpoint type Flowcode's customers use in their "
        "published usage chains (type, channel kind, brands). Go down the list and, for each type, ask "
        "whether this company has the equivalent (its own packaging, hang tag, TV spot, seat tag, "
        "in-venue signage, kiosk, short URL in social, ...). Propose an idea only where a verified signal "
        "shows the company has that equivalent surface or the activity it would sit on; name the "
        "Flowcode type and brand you are mirroring in the rationale. Skip types with no anchor."
    ),
}

SYSTEM = """You are a senior Flowcode solutions strategist. Your job is to invent NEW touchpoints for one \
company: specific places where a Flowcode connection would turn a physical or digital moment into an \
identified person (a FlowID), a personalized experience and first-party data synced to the brand's CRM. \
The user message gives you one lens (a way of looking for touchpoints); work through that lens only.

How a good idea looks:
- Specific to THIS company and what it is doing now. Anchor every idea to the ids of the verified signals \
it builds on (a launch, a retailer, a campaign, an event, a product line). Ideas that would fit any \
company in the category are worthless; name the actual product, retailer, event or campaign.
- New: not one of the existing touchpoints listed below, and not a vaguer restatement of one.
- Placeable: say who controls the touchpoint (brand, retailer, media, partner) and set can_place_code \
true only if the brand could realistically print, ship, show or attach a code or link there.
- channel_kind: physical, digital or both (rule in the Flowcode knowledge below). The entry product \
must fit it: Flowcodes® (or GS1 Code Templates) on physical surfaces, FlowURLs™ on digital ones, a \
FlowHubs™ destination behind either; name a FlowHub variant (e.g. ShopperHub) in the rationale only \
when it is in the allowed list.
- Built with Flowcode's real products, using these exact names: {products}. Name every product the idea \
needs in flowcode_products.
- In the rationale (2-3 sentences): who connects, at what moment and why they would; what the FlowID \
captures (e.g. model owned, store bought, quiz answer, region, season, consent); and what that data \
unlocks for the brand (attribution, registration, cross-sell, service reach). Use Flowcode's words: \
"connections" not scans, "touchpoints", "first-party identity", "offline-to-online attribution". \
Flowcode's terms: {terms}
- Pick the lifecycle_stage: discover, consider, buy, set_up, own or repurchase_refer.

Rules: use only the verified signals given as facts about the company; never invent facts, dates, \
numbers or partnerships. Signals marked (background) are older context and (conflict with X) are \
disputed: never rest an idea only on them, and never only on undated signals. Return 3 to 6 ideas \
for this lens; fewer strong ideas beat many weak ones."""

# Shared by all five lens calls: appended to SYSTEM so they share one prompt-cache prefix.
CONTEXT = """

Company: {name}

Segment definition:
{segment}

Existing touchpoints (do not repeat these):
{existing}

Verified signals (id | date | claim | quote | url):
{signals}"""

USER = """Lens: {lens}
{lens_prompt}
{extra}"""

CRITIC_SYSTEM = """You are the toughest reviewer on Flowcode's solutions team. You get brainstormed touchpoint \
ideas for one company plus the verified signals they must rest on. Keep an idea only if ALL hold:
(a) it is anchored to at least one listed signal that really shows what the company is doing now, and \
the idea follows from that signal (not just cites it);
(b) it names Flowcode products that would actually make it work;
(c) the controller is right and the brand can actually place a code there (a neighbor's lawn, a \
competitor's shelf or a retailer's checkout screen without a deal are not placeable);
(d) it is specific to this company, not generic category advice, and not a duplicate of an existing \
touchpoint or another idea.
Drop failing ideas; do not soften or rewrite them. Return one verdict per idea, using the idea's exact \
name, with a one-line reason."""

CRITIC_USER = """Company: {name}

Existing touchpoints:
{existing}

Verified signals (id | date | claim | quote | url):
{signals}

Ideas (name | lens | stage | controlled_by | channel_kind | can_place_code | anchors | products | rationale):
{ideas}
"""


class Idea(BaseModel):
    name: str
    lens: str
    lifecycle_stage: Stage
    controlled_by: ControlledBy
    channel_kind: ChannelKind
    anchor_signal_ids: list[str] = Field(default_factory=list)
    flowcode_products: list[str] = Field(default_factory=list)
    can_place_code: bool
    rationale: str


class Ideas(BaseModel):
    ideas: list[Idea]


class Verdict(BaseModel):
    idea_name: str
    keep: bool
    reason: str


class Verdicts(BaseModel):
    items: list[Verdict]


def _products(deps: Deps) -> list[dict]:
    catalog = deps.catalog
    return list(catalog.products) if catalog is not None and catalog.products else _docs_products()


def _analogy_context(deps: Deps) -> str:
    catalog = deps.catalog
    if catalog is not None and catalog.cases:
        lines = [f"- {c.brand} ({c.industry}): touchpoints {', '.join(c.touchpoints) or '-'}; journey "
                 f"{' -> '.join(c.journey_steps) or '-'}; products {', '.join(c.flowcode_products) or '-'}; "
                 f"results {'; '.join(c.results) or '-'}" for c in catalog.cases]
        return "\nFlowcode customer cases to adapt:\n" + "\n".join(lines) + "\n"
    return "\nFlowcode proof (published results) to adapt:\n" + "\n".join(f"- {p}" for p in _docs_proof()) + "\n"


def _checklist_context(deps: Deps) -> str:
    items = touchpoint_checklist(deps.catalog)
    return "\nFlowcode customer touchpoint types (type (channel kind; brands)):\n" + "\n".join(
        f"- {i}" for i in items) + "\n"


def _tp_line(t: Touchpoint) -> str:
    return f"- {t.name} ({t.lifecycle_stage}, {t.controlled_by}, {t.channel_kind})"


def _idea_line(i: Idea) -> str:
    return (f"{i.name} | {i.lens} | {i.lifecycle_stage} | {i.controlled_by} | {i.channel_kind} | "
            f"{i.can_place_code} | "
            f"{', '.join(i.anchor_signal_ids)} | {', '.join(i.flowcode_products)} | {i.rationale}")


EXTRA = {"analogy": _analogy_context, "flowcode_touchpoint_checklist": _checklist_context}


def ideate_touchpoints(state: RunState, deps: Deps) -> dict:
    signals: list[Signal] = state.get("signals") or []
    existing: list[Touchpoint] = state.get("touchpoints") or []
    if not signals or not existing:
        return {"touchpoints": existing}
    errors: list[str] = []
    by_id = {s.id: s for s in signals}
    aliases = _product_aliases(_products(deps))
    signal_text = "\n".join(_line(s) for s in signals)
    existing_text = "\n".join(_tp_line(t) for t in existing)
    catalog = deps.catalog
    terms = catalog.terms if catalog is not None and catalog.terms else _docs_terms()
    system = SYSTEM.format(products=", ".join(dict.fromkeys(aliases.values())),
                           terms=", ".join(f'"{t}"' for t in terms)) + "\n\nFlowcode knowledge:\n" + \
        flowcode_context(catalog, deps.segment) + CONTEXT.format(
        name=state["company"].name, segment=deps.segment.raw_markdown, existing=existing_text,
        signals=signal_text)

    def diverge(lens: str) -> list[Idea]:
        result = deps.llm.parse(
            model=STRONG_MODEL,
            system=system,
            user=USER.format(lens=lens, lens_prompt=LENS_PROMPTS[lens],
                             extra=EXTRA.get(lens, lambda _d: "")(deps)),
            schema=Ideas,
            effort="high",
        )
        return [i.model_copy(update={"lens": lens}) for i in result.ideas]  # trust code, not the model

    ideas: list[Idea] = []
    with ThreadPoolExecutor(max_workers=len(LENSES)) as pool:
        futures = [(lens, pool.submit(diverge, lens)) for lens in LENSES]
        for lens, fut in futures:
            try:
                ideas += fut.result()
            except Exception as e:  # includes LLMRefused: one lens failing never stops the others
                errors.append(f"ideate:{lens}: {e}")

    dropped: Counter[str] = Counter()
    existing_names = {normalize(t.name) for t in existing}
    seen = set(existing_names)
    unique: list[Idea] = []
    for i in ideas:
        key = normalize(i.name)
        if key in seen:
            dropped["existing" if key in existing_names else "duplicate"] += 1
            continue
        seen.add(key)
        unique.append(i)

    verdicts: dict[str, bool] = {}
    critic_ok = False
    if unique:
        try:
            result = deps.llm.parse(
                model=STRONG_MODEL,
                system=CRITIC_SYSTEM,
                user=CRITIC_USER.format(name=state["company"].name, existing=existing_text,
                                        signals=signal_text, ideas="\n".join(_idea_line(i) for i in unique)),
                schema=Verdicts,
                effort="high",
            )
            verdicts = {normalize(v.idea_name): v.keep for v in result.items}
            critic_ok = True
        except Exception as e:  # keep the code-filtered ideas only
            errors.append(f"ideate:critic: {e}")

    new: list[Touchpoint] = []
    missing = 0
    for i in unique:
        anchors = [a for a in i.anchor_signal_ids if a in by_id]
        current = [a for a in anchors
                   if by_id[a].source.date and not by_id[a].background and not by_id[a].conflict]
        products = list(dict.fromkeys(c for c in (resolve_product(p, aliases) for p in i.flowcode_products) if c))
        verdict = verdicts.get(normalize(i.name))
        if critic_ok and verdict is None:
            missing += 1  # critic silent on this idea: keep it, the code filters decide
        if verdict is False:
            dropped["critic"] += 1
        elif not anchors:
            dropped["no_valid_anchor"] += 1
        elif not current:  # only undated, background or conflicting evidence
            dropped["no_current_anchor"] += 1
        elif not products:
            dropped["no_valid_product"] += 1
        elif not i.can_place_code:
            dropped["cannot_place_code"] += 1
        else:
            new.append(Touchpoint(id=f"new-{len(new) + 1}", name=i.name.strip(),
                                  lifecycle_stage=i.lifecycle_stage, controlled_by=i.controlled_by,
                                  channel_kind=i.channel_kind, status="new", can_place_code=True,
                                  signal_ids=anchors, rationale=f"{i.rationale} (lens: {i.lens})"))
    if missing:
        errors.append(f"ideate:critic:missing:{missing}")
    errors += [f"ideate:dropped:{n}:{reason}" for reason, n in dropped.items()]
    from flowscout.nodes.ground import ground_new_touchpoints

    new, gstats = ground_new_touchpoints(new, signals)  # A5: numbers only from the idea's own cited sources
    if gstats["ideas_dropped"] or gstats["rationale_sentences_removed"]:
        errors.append(f"ideate:unsourced_number:{gstats['ideas_dropped']}:{gstats['rationale_sentences_removed']}")
    out: dict = {"touchpoints": existing + new}
    if errors:
        out["errors"] = list(state.get("errors") or []) + errors
    return out
