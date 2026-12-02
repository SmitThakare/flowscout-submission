"""Compact Flowcode knowledge for company-pipeline prompts (touchpoints, ideate, journeys).

Built from the catalog's product profiles, channel matrix and customer-story usage chains, with the
docs/flowcode.md defaults when the catalog lacks them. Bounded to MAX_CONTEXT_CHARS so it can sit in
each node's cached system prefix.
"""
import re
from typing import TYPE_CHECKING

from flowscout.catalog import knowledge as kb
from flowscout.catalog.knowledge import (ChannelMatrix, ProductProfile, build_channel_matrix, is_hub_variant,
                                         profile_features)
from flowscout.text import normalize

if TYPE_CHECKING:
    from flowscout.catalog.build import Case, FlowcodeCatalog
    from flowscout.segments import SegmentConfig

MAX_CONTEXT_CHARS = 12000
HUB = "FlowHubs™"
# Per-section budgets (chars); together they stay under MAX_CONTEXT_CHARS with headers.
PROFILES_CHARS = 6200
MATRIX_CHARS = 2000
CHAINS_CHARS = 2600
MAX_CHAINS = 14
CHAINS_PER_BRAND = 2
MAX_CHECKLIST = 80
FIELD_CHARS = 260  # one profile field (what it is, capabilities, ...)
# Entry and destination products get a full profile line; the identity/platform layer a compact one,
# so every canonical product fits in PROFILES_CHARS.
FULL_LAYERS = {"physical", "digital", "destination"}
FULL = {"what": 180, "does": 200, "channels": 140, "proof": 140}
COMPACT = {"what": 150, "does": 0, "channels": 90, "proof": 0}

CHANNEL_KIND_RULE = (
    "channel_kind of a touchpoint: \"physical\" when a person meets it as a printed, shipped, worn, "
    "displayed or on-screen surface they can point a phone at (packaging, box, device, manual, shelf, "
    "display, booth, OOH, TV/CTV on-screen, direct mail, hang tag); \"digital\" when they meet it as a "
    "link or screen they click or tap (email, SMS, social, creator posts, online listing, web or app "
    "page, podcast or streaming description); \"both\" when the touchpoint has a physical and a digital "
    "surface. Entry products follow it: physical -> Flowcodes® (GS1 Code Templates for retail-scanned "
    "packaging); digital -> FlowURLs™; the destination is a FlowHubs™ page (named variant when one fits).")


def _clip(text: str, n: int = FIELD_CHARS) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _matrix(catalog: "FlowcodeCatalog | None") -> ChannelMatrix:
    if catalog is not None and catalog.channel_matrix is not None:
        return catalog.channel_matrix
    return build_channel_matrix([], [])


def entry_products(catalog: "FlowcodeCatalog | None", kind: str) -> list[str]:
    """Entry products for a physical or digital touchpoint (channel matrix, docs defaults otherwise)."""
    return _matrix(catalog).products_for(kind)


def _profiles(catalog: "FlowcodeCatalog | None") -> list[ProductProfile]:
    built = {p.name: p for p in (catalog.product_profiles if catalog is not None else [])}
    docs = [built.get(p["name"]) or kb._docs_profile(p) for p in kb.docs_products()]
    return docs + [p for name, p in built.items() if name not in {d.name for d in docs}]


def _docs_variants() -> list[str]:
    out: list[str] = []
    for p in kb.docs_products():
        m = re.search(r"variants?:\s*(.+)$", p["what_it_does"], re.I)
        if m:
            out += [v.strip().rstrip(".") for v in m.group(1).split(",") if v.strip()]
    return out + list(kb._docs_hub_variants().values())


def _split(p: ProductProfile) -> tuple[list[str], list[str]]:
    """(industry hub variants, other names) of a profile; catalogs built before the split kept
    features such as Hub Builder or Flowtag in `variants`."""
    variants = [v for v in p.variants if is_hub_variant(v)]
    features = profile_features(p.name, p.features + p.variants)
    return variants, features


def allowed_variants(catalog: "FlowcodeCatalog | None") -> list[str]:
    """FlowHub variants: the docs/flowcode.md industry variants plus any "<X>Hub" variant on the
    FlowHubs™ profile. Never FlowHub features (Hub Builder, Internal/External FlowHub) or Flowtag."""
    names = _docs_variants()
    names += [v for p in _profiles(catalog) if p.name == HUB for v in _split(p)[0]]
    seen: dict[str, str] = {}
    for n in names:
        n = n.strip()
        if is_hub_variant(n) and normalize(n) not in seen:
            seen[normalize(n)] = n
    return list(seen.values())


def _profile_line(p: ProductProfile, layers: dict[str, str]) -> str:
    layer = layers.get(p.name)
    kind = layer if p.from_docs or layer is None else f"{layer}, {p.channel_kind}"
    size = FULL if layer in FULL_LAYERS else COMPACT
    parts = [f"- {p.name} [{kind or p.channel_kind}]: {_clip(p.what_it_is, size['what'])}"]
    if p.capabilities and size["does"]:
        parts.append("does: " + _clip("; ".join(c.capability for c in p.capabilities[:3]), size["does"]))
    if p.best_channels:
        parts.append("best channels: " + _clip(", ".join(p.best_channels[:8]), size["channels"]))
    variants, features = _split(p)
    if variants:
        parts.append("variants: " + _clip(", ".join(variants), 120))
    if features:
        parts.append("features: " + _clip(", ".join(features), 120))
    if p.proof and size["proof"]:
        parts.append("proof: " + _clip(f"{p.proof[0].brand}: {p.proof[0].result}", size["proof"]))
    return " | ".join(parts)


def _matrix_lines(m: ChannelMatrix, variants: list[str]) -> list[str]:
    lines = [f"- {r.layer}: {', '.join(r.products) or '-'} -> {_clip(', '.join(r.channels[:14]) or '-')}"
             for r in m.rows]
    docs = kb._docs_hub_variants()
    hubs = {h.industry: [v for v in h.variants if is_hub_variant(v)] for h in m.hub_variants}
    hubs.update({ind: [v] for ind, v in docs.items()})  # the docs industry -> variant mapping wins
    if any(hubs.values()):
        lines.append("- FlowHub variant by industry: " + "; ".join(
            f"{ind} -> {', '.join(vs)}" for ind, vs in hubs.items() if vs))
    lines.append("- FlowHub variant names you may use (no others): " + ", ".join(variants))
    return lines


def _ikey(name: str) -> str:
    return re.sub(r"\s+", " ", name.lower().replace(" and ", " & ")).strip()


def _near(industry: str, nearest: list[str]) -> bool:
    k = _ikey(industry)
    return bool(k) and any(k == _ikey(n) or k.startswith(_ikey(n)) or _ikey(n).startswith(k) for n in nearest)


def _chain_lines(cases: list["Case"]) -> list[str]:
    """One line per usage chain (at most CHAINS_PER_BRAND per brand; chains naming no product skipped)."""
    lines = []
    for c in cases:
        head = f"- {c.brand} ({c.industry or 'industry n/a'})"
        if c.usage:
            for u in [u for u in c.usage if u.flowcode_products][:CHAINS_PER_BRAND]:
                products = ", ".join(u.flowcode_products) or "-"
                if u.flowhub_variant:
                    products += f" ({u.flowhub_variant})"
                bits = [f"{head}: {u.touchpoint} [{u.channel_kind}] -> {products}"]
                if u.journey_steps:
                    bits.append(_clip(" > ".join(u.journey_steps), 160))
                if u.data_captured:
                    bits.append("captures " + _clip(", ".join(u.data_captured), 100))
                results = u.results or c.results
                if results:
                    bits.append("result " + _clip("; ".join(results[:2]), 120))
                lines.append(" -> ".join(bits))
        elif c.flowcode_products:
            bits = [f"{head}: {_clip(', '.join(c.touchpoints) or 'touchpoints n/a', 120)} -> "
                    f"{', '.join(c.flowcode_products) or 'products n/a'}"]
            if c.results:
                bits.append("result " + _clip("; ".join(c.results[:2]), 120))
            lines.append(" -> ".join(bits))
    return lines


def _fit(lines: list[str], budget: int, limit: int | None = None) -> list[str]:
    out, used = [], 0
    for line in lines:
        if limit is not None and len(out) >= limit:
            break
        if used + len(line) + 1 > budget:
            continue
        out.append(line)
        used += len(line) + 1
    return out


def flowcode_context(catalog: "FlowcodeCatalog | None", segment: "SegmentConfig",
                     max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """Product profiles, channel matrix and the usage chains nearest this segment, as prompt text."""
    m = _matrix(catalog)
    cases = list(catalog.cases) if catalog is not None else []
    nearest = segment.nearest_flowcode_industries
    cases.sort(key=lambda c: (not _near(c.industry, nearest), not c.usage, not c.flowcode_products))  # stable
    layers = {p: r.layer for r in m.rows for p in r.products}
    sections = [
        "Flowcode product profiles (name [layer, channel kind]: what it is | does | best channels | variants "
        "| proof):\n"
        + "\n".join(_fit([_profile_line(p, layers) for p in _profiles(catalog)], PROFILES_CHARS)),
        "Channel -> product matrix (layer: products -> channels):\n"
        + "\n".join(_fit(_matrix_lines(m, allowed_variants(catalog)), MATRIX_CHARS)),
        CHANNEL_KIND_RULE,
    ]
    chains = _fit(_chain_lines(cases), CHAINS_CHARS, MAX_CHAINS)
    nearest_txt = ", ".join(nearest) or "none listed"
    sections.append(f"Real Flowcode client usage chains (nearest industries first: {nearest_txt}; "
                    "touchpoint [channel kind] -> products -> steps -> captures -> result):\n"
                    + ("\n".join(chains) if chains else "- (none in the catalog yet)"))
    text = "\n\n".join(sections)
    return text if len(text) <= max_chars else text[:max_chars - 1].rstrip() + "…"


def touchpoint_checklist(catalog: "FlowcodeCatalog | None") -> list[str]:
    """Distinct touchpoint types from Flowcode customer usage chains: "type (kind; brands)".

    Falls back to case touchpoint labels, then to the docs channel matrix channels."""
    items: dict[str, str] = {}

    def add(name: str, detail: str) -> None:
        key = normalize(name)
        if name.strip() and key not in items and len(items) < MAX_CHECKLIST:
            items[key] = f"{name.strip()} ({detail})"

    m = catalog.channel_matrix if catalog is not None else None
    cases = catalog.cases if catalog is not None else []
    if m is not None and m.touchpoints:
        for t in m.touchpoints:
            add(t.touchpoint, f"{t.channel_kind}; {', '.join(t.brands[:3]) or 'Flowcode clients'}")
    for c in cases:
        for u in c.usage:
            add(u.touchpoint, f"{u.channel_kind}; {c.brand}")
    if not items:
        for c in cases:
            for t in c.touchpoints:
                add(t, c.brand)
    if not items:
        for r in build_channel_matrix([], []).rows:
            if r.layer in ("physical", "digital"):
                for ch in r.channels:
                    add(ch, r.layer)
    return list(items.values())
