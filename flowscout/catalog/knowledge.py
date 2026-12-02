"""Flowcode knowledge base: per-page knowledge, case usage chains, product profiles, channel matrix.

Everything the model returns is checked against the page it read: quotes must appear on the page
(`quote_in_text`), product names must be canonical (docs/flowcode.md), URLs are set by code.
"""
import hashlib
import json
import os
import re
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Literal, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from flowscout.cache import CachedPage
from flowscout.config import CHEAP_MODEL, ROOT_DIR, STRONG_MODEL
from flowscout.llm import LLM
from flowscout.models import ChannelKind
from flowscout.text import normalize, quote_in_text

if TYPE_CHECKING:
    from flowscout.catalog.build import Case

DOCS_PATH = ROOT_DIR / "docs" / "flowcode.md"
DOCS_URL = "docs/flowcode.md"
PAGE_CHARS = 30000
MAX_WORKERS = 6
PROFILE_INPUT_CHARS = 40000  # per product profile input (JSON chars)
EXTRACT_VERSION = 1  # bump when extraction prompts/schemas change, to invalidate cached extractions

T = TypeVar("T", bound=BaseModel)


# ------------------------------------------------------------------ cost controls

class SkippedForCost(Exception):
    """The cost cap was reached before this model call; it was not made."""


class CostCap:
    """Stops new model calls once the run's spend reaches `max_cost` (None: no cap).

    Checked before each call; calls already in flight on other workers may finish past the cap."""

    def __init__(self, budget, max_cost: float | None) -> None:
        self.budget = budget
        self.max_cost = max_cost
        self.skipped = 0
        self._lock = threading.Lock()

    def check(self) -> None:
        if self.max_cost is not None and self.budget.cost_usd >= self.max_cost:
            with self._lock:
                self.skipped += 1
            raise SkippedForCost()

    @property
    def tripped(self) -> bool:
        return self.skipped > 0


class ExtractionCache:
    """Model extractions on disk keyed by (kind, url, sha256 of the page text sent to the model),
    so a re-run makes no model call for an unchanged page."""

    def __init__(self, cache_dir: Path) -> None:
        self.dir = Path(cache_dir) / "extractions"

    def _path(self, kind: str, url: str, text: str, system: str = "") -> Path:
        digest = hashlib.sha256(text.encode()).hexdigest()
        prompt = hashlib.sha256(system.encode()).hexdigest()  # prompt edits invalidate the cache
        key = hashlib.sha256(
            f"v{EXTRACT_VERSION}|{kind}|{url}|{digest}|{prompt}".encode()).hexdigest()
        return self.dir / f"{key}.json"

    def get(self, kind: str, url: str, text: str, schema: type[T], system: str = "") -> T | None:
        try:
            return schema.model_validate_json(
                self._path(kind, url, text, system).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def put(self, kind: str, url: str, text: str, value: BaseModel, system: str = "") -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(value.model_dump_json())
            os.replace(tmp, self._path(kind, url, text, system))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def cached_parse(cap: CostCap | None, ecache: ExtractionCache | None, url: str, text: str,
                 schema: type[T], call: Callable[[], T], system: str = "") -> T:
    """Run `call` (an llm.parse returning `schema`) behind the extraction cache and the cost cap.

    Raises SkippedForCost when the cap is reached and nothing is cached."""
    kind = schema.__name__
    hit = ecache.get(kind, url, text, schema, system) if ecache else None
    if hit is not None:
        return hit
    if cap is not None:
        cap.check()
    out = call()
    if ecache:
        ecache.put(kind, url, text, out, system)
    return out

PageType = Literal["product", "platform", "industry", "case_study", "feature_release", "pricing",
                   "partner", "blog", "company", "help", "other"]
Layer = Literal["physical", "digital", "destination", "identity", "platform"]

# Product pages that cover several canonical products (slug -> products), per the design addendum.
MULTI_PRODUCT_PAGES: dict[str, list[str]] = {
    "ids-personalization": ["FlowID", "Smart Rules", "SmartFlow", "Audience Builder"],
    "analytics-integrations": ["2-way CRM sync", "Conversion Pixel / Shopify Revenue Pixel"],
    "workspaces-api": ["Workspaces + Enterprise Governance", "API / Dev Portal"],
}

HELP_HOST = "help.flowcode.com"

_PAGE_TYPE_PREFIXES: list[tuple[str, PageType]] = [
    ("/product/", "product"), ("/platform", "platform"), ("/industry/", "industry"),
    ("/case-study/", "case_study"), ("/feature-release", "feature_release"),
    ("/pricing", "pricing"), ("/partner/", "partner"), ("/blog/", "blog"), ("/content/", "blog"),
    ("/company/blog", "blog"), ("/company/", "company"),
]


def page_type(url: str) -> PageType:
    parts = urlsplit(url)
    if (parts.hostname or "").lower() == HELP_HOST:
        return "help"
    path = parts.path
    for prefix, kind in _PAGE_TYPE_PREFIXES:
        if path.startswith(prefix):
            return kind
    return "other"


# ----------------------------------------------------------------- product names

def pkey(name: str) -> str:
    """Product match key: no trademark signs, case or spaces."""
    return re.sub(r"[\s™®]+", "", name).lower()


# Other names flowcode.com uses for a canonical product (documented in docs/flowcode.md, "Also called").
# Applied after extraction, never in a prompt, so cached page/case extractions stay valid.
PRODUCT_SYNONYMS: dict[str, str] = {
    "Flowpage": "FlowHubs™", "Flowpages": "FlowHubs™",
    "Flowtag": "Flowcodes®", "Flowtags": "Flowcodes®",
    "Data Properties": "FlowID", "Data Property": "FlowID",
    "Seat Tags": "Industry extras", "Seat Tag": "Industry extras",
}
# Platform analytics, not a sellable product line: dropped without an "unknown product" note.
NOT_PRODUCTS = ("Flowlytics", "Analytics", "Custom Dashboards", "Custom Dashboard")
_SYNONYMS = {pkey(k): v for k, v in PRODUCT_SYNONYMS.items()}
_NOT_PRODUCTS = {pkey(n) for n in NOT_PRODUCTS}


def resolve_product(name: str, aliases: dict[str, str]) -> str | None:
    """Canonical product for a name: an alias, else a documented synonym whose product is known."""
    key = pkey(name)
    if key in aliases:
        return aliases[key]
    target = _SYNONYMS.get(key)
    return target if target in aliases.values() else None


def is_not_product(name: str) -> bool:
    return pkey(name) in _NOT_PRODUCTS


def canonical_products(names: list[str], aliases: dict[str, str], where: str,
                       errors: list[str]) -> list[str]:
    out: list[str] = []
    for n in names:
        canon = resolve_product(n, aliases)
        if canon is None:
            if not is_not_product(n):
                errors.append(f"{where}: dropped unknown Flowcode product {n!r}")
        elif canon not in out:
            out.append(canon)
    return out


_HUB_VARIANT = re.compile(r"^[A-Z][A-Za-z]*Hub$")


def profile_features(product: str, names: list[str]) -> list[str]:
    """Non-variant names that belong to this product. A name owned by another product is left out:
    a synonym (Flowtag is a Flowcodes® form, not a FlowHubs™ feature) or a hub feature (Hub Builder,
    Internal/External FlowHub belong to FlowHubs™ only)."""
    def owner(n: str) -> str:
        key = pkey(n)
        return _SYNONYMS.get(key) or ("FlowHubs™" if "hub" in key else product)
    return list(dict.fromkeys(n.strip() for n in names if n.strip() and not is_hub_variant(n)
                              and owner(n) == product))


def is_hub_variant(name: str) -> bool:
    """An industry FlowHub variant name ("<X>Hub": ShopperHub, FanHub, ...). Not FlowHub itself, and not
    FlowHub features (Hub Builder, Internal/External FlowHub) or Flowcodes® forms (Flowtag)."""
    name = name.strip()
    return bool(_HUB_VARIANT.match(name)) and pkey(name) not in {"flowhub", "flowhubs"}


def _docs_text() -> str:
    try:
        return DOCS_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


def _docs_section(heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", _docs_text(), re.M | re.S)
    return m.group(1) if m else ""


def docs_products() -> list[dict]:
    rows = re.findall(r"^\| (.+?) \| (.+?) \|$", _docs_section("Products"), re.M)
    return [{"name": n, "what_it_does": w, "source_url": DOCS_URL}
            for n, w in rows if n != "Product" and not set(n) <= {"-"}]


def product_count() -> int:
    return len(docs_products())


def page_products(url: str) -> list[str]:
    """Products a product page covers by its URL: the multi-product map, else the slug's product."""
    path = urlsplit(url).path.rstrip("/")
    if not path.startswith("/product/"):
        return []
    slug = path.rsplit("/", 1)[-1]
    if slug in MULTI_PRODUCT_PAGES:
        return list(MULTI_PRODUCT_PAGES[slug])
    key = pkey(slug.replace("-", " "))
    return [p["name"] for p in docs_products() if pkey(p["name"]) == key]


# ------------------------------------------------------------------ page knowledge

class PageCapability(BaseModel):
    product: str
    capability: str
    quote: str


class PageUseCase(BaseModel):
    touchpoint: str
    channel_kind: ChannelKind
    industry: str = ""
    products: list[str] = Field(default_factory=list)
    quote: str


class PageResult(BaseModel):
    metric: str
    quote: str


class PageDraft(BaseModel):
    """What the model extracts from one flowcode.com page."""
    summary: str
    products: list[str] = Field(default_factory=list)
    capabilities: list[PageCapability] = Field(default_factory=list)
    use_cases: list[PageUseCase] = Field(default_factory=list)
    results: list[PageResult] = Field(default_factory=list)
    flowhub_variants: list[str] = Field(default_factory=list)


class PageKnowledge(PageDraft):
    url: str  # set by code
    page_type: PageType = "other"  # set by code from the URL
    truncated: bool = False


PAGE_SYSTEM = (
    "You extract what one flowcode.com page says about Flowcode. Use only facts stated on the page. "
    "`summary`: two sentences. `products`: Flowcode products the page covers, using only these "
    "canonical names: {products}. `capabilities`: what a product does, each with a `quote` copied "
    "verbatim from the page. `use_cases`: a touchpoint where Flowcode is used (packaging, TV, "
    "email, event, ...), `channel_kind` physical, digital or both, the industry if stated, the "
    "products used, and a verbatim `quote`. `results`: metrics the page reports, each with a "
    "verbatim `quote`. `flowhub_variants`: FlowHub variant names the page mentions (e.g. FanHub). "
    "Leave a list empty when the page says nothing about it.")


def page_input(page: CachedPage) -> tuple[str, bool]:
    """Text sent to the model: the extracted text, else the full text; truncated to PAGE_CHARS."""
    text = page.text if page.text.strip() else page.full_text
    return text[:PAGE_CHARS], len(text) > PAGE_CHARS


def extract_page(llm: LLM, url: str, page: CachedPage, aliases: dict[str, str],
                 errors: list[str], cap: CostCap | None = None,
                 ecache: ExtractionCache | None = None) -> PageKnowledge | None:
    text, truncated = page_input(page)
    if not text.strip():
        errors.append(f"{url}: empty page")
        return None
    if truncated:
        errors.append(f"{url}: page text truncated to {PAGE_CHARS} chars")
    try:
        system = PAGE_SYSTEM.format(products=", ".join(aliases.values()))
        draft = cached_parse(cap, ecache, url, text, PageDraft, lambda: llm.parse(
            model=CHEAP_MODEL, system=system, user=f"URL: {url}\n\n{text}", schema=PageDraft),
                            system)
    except SkippedForCost:
        return None
    except Exception as e:  # noqa: BLE001 - one page must never abort the crawl
        errors.append(f"{url}: page extraction failed ({type(e).__name__})")
        return None

    def canon(names: list[str]) -> list[str]:
        return canonical_products(names, aliases, url, errors)

    capabilities = []
    for c in draft.capabilities:
        product = canon([c.product])
        if product and quote_in_text(c.quote, text):
            capabilities.append(c.model_copy(update={"product": product[0]}))
    use_cases = [u.model_copy(update={"products": canon(u.products)})
                 for u in draft.use_cases if quote_in_text(u.quote, text)]
    products = canon(draft.products)
    for p in page_products(url) + [c.product for c in capabilities]:
        if p not in products:
            products.append(p)
    return PageKnowledge(
        url=url, page_type=page_type(url), truncated=truncated, summary=draft.summary,
        products=products, capabilities=capabilities, use_cases=use_cases,
        results=[r for r in draft.results if quote_in_text(r.quote, text)],
        flowhub_variants=list(dict.fromkeys(
            v.strip() for v in draft.flowhub_variants if v.strip() and quote_in_text(v, text))))


# ------------------------------------------------------------- case usage chains

class CaseUsage(BaseModel):
    """How one customer used Flowcode at one touchpoint: touchpoint -> products -> steps -> data -> results.

    The chain is kept only if `quote` is on the page. `touchpoint`, `journey_steps` and
    `data_captured` are the model's labels; `labels_verified` (set by code) is True only when every
    label also appears on the page."""
    touchpoint: str
    channel_kind: ChannelKind
    flowcode_products: list[str] = Field(default_factory=list)
    flowhub_variant: str = ""
    journey_steps: list[str] = Field(default_factory=list)
    data_captured: list[str] = Field(default_factory=list)
    results: list[str] = Field(default_factory=list)
    quote: str = ""
    labels_verified: bool = False


USAGE_STATS = ("chains_kept", "chains_dropped", "labels_verified", "labels_unverified")


def verify_usages(usages: list[CaseUsage], text: str, aliases: dict[str, str], where: str,
                  errors: list[str], stats: dict[str, int] | None = None) -> list[CaseUsage]:
    """Keep a usage chain iff its quote is on the page; flag whether its labels are on the page too.

    Logs one per-case count line and adds the counts to `stats`."""
    out: list[CaseUsage] = []
    dropped = 0
    for u in usages:
        if not (u.quote.strip() and quote_in_text(u.quote, text)):
            errors.append(f"{where}: usage dropped, quote not on page ({u.touchpoint!r})")
            dropped += 1
            continue
        labels = [u.touchpoint] + u.journey_steps + u.data_captured
        variant = u.flowhub_variant.strip()
        out.append(u.model_copy(update={
            "flowcode_products": canonical_products(u.flowcode_products, aliases, where, errors),
            "flowhub_variant": variant if variant and quote_in_text(variant, text) else "",
            "results": [r for r in u.results if quote_in_text(r, text)],
            "labels_verified": all(quote_in_text(x, text) for x in labels if x.strip()),
        }))
    verified = sum(u.labels_verified for u in out)
    counts = {"chains_kept": len(out), "chains_dropped": dropped, "labels_verified": verified,
              "labels_unverified": len(out) - verified}
    if usages:
        errors.append(f"{where}: usage chains kept {len(out)}, dropped {dropped}; "
                      f"labels verified {verified}, unverified {len(out) - verified}")
    if stats is not None:
        for k, v in counts.items():
            stats[k] = stats.get(k, 0) + v
    return out


# ---------------------------------------------------------------- product profiles

class ProfileCapability(BaseModel):
    capability: str
    quote: str


class ProfileProof(BaseModel):
    brand: str
    result: str


class ProfileDraft(BaseModel):
    what_it_is: str
    capabilities: list[ProfileCapability] = Field(default_factory=list)
    best_channels: list[str] = Field(default_factory=list)
    channel_kind: ChannelKind
    variants: list[str] = Field(default_factory=list)
    proof: list[ProfileProof] = Field(default_factory=list)


class ProductCapability(BaseModel):
    capability: str
    quote: str
    source_url: str


class Proof(BaseModel):
    brand: str
    result: str
    source_url: str


class ProductProfile(BaseModel):
    name: str
    what_it_is: str
    capabilities: list[ProductCapability] = Field(default_factory=list)
    best_channels: list[str] = Field(default_factory=list)
    channel_kind: ChannelKind = "both"
    variants: list[str] = Field(default_factory=list)  # industry FlowHub variants ("<X>Hub") only
    features: list[str] = Field(default_factory=list)  # other verified names: Hub Builder, Flowtag, ...
    proof: list[Proof] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    from_docs: bool = False  # True: no verified site knowledge, docs/flowcode.md one-liner only


PROFILE_SYSTEM = (
    "You write a profile of one Flowcode product from verified facts extracted from flowcode.com "
    "pages and customer stories. Use only the provided items; never add a capability, channel, "
    "brand or number they do not state. `capabilities`: each with a `quote` copied exactly from "
    "one of the provided quotes. `best_channels`: touchpoints/channels where the items show the "
    "product used. `channel_kind`: physical, digital or both. `variants`: only names from the "
    "provided `flowhub_variants`. `proof`: only brands from the provided `cases`, with a result "
    "copied from that case's results.")


_PAGE_RANK = {"product": 1, "platform": 1, "help": 2, "industry": 3, "blog": 5}  # everything else: 4


def _product_inputs(name: str, pages: list[PageKnowledge], cases: list["Case"],
                    errors: list[str] | None = None) -> dict:
    """Verified items about one product only, capped at PROFILE_INPUT_CHARS of JSON.

    Ranked: case usage chains, then product/platform pages, help pages, industry pages, other pages, blog."""
    ranked: list[tuple[int, str, dict]] = []
    variants: list[str] = []
    for c in cases:
        chains = [u for u in c.usage if name in u.flowcode_products]
        if chains:
            ranked.append((0, "cases", {
                "brand": c.brand, "industry": c.industry, "url": c.source_url,
                "results": list(dict.fromkeys(c.results + [r for u in chains for r in u.results])),
                "usage": [u.model_dump() for u in chains]}))
            variants += [u.flowhub_variant for u in chains if u.flowhub_variant]
    for p in pages:
        rank = _PAGE_RANK.get(p.page_type, 4)
        ranked += [(rank, "capabilities", {"capability": c.capability, "quote": c.quote, "url": p.url})
                   for c in p.capabilities if c.product == name]
        ranked += [(rank, "use_cases", {"touchpoint": u.touchpoint, "channel_kind": u.channel_kind,
                                        "industry": u.industry, "quote": u.quote, "url": p.url})
                   for u in p.use_cases if name in u.products]
        if name in p.products:
            ranked.append((rank, "page_summaries", {"summary": p.summary, "url": p.url}))
            ranked += [(rank, "results", {"metric": r.metric, "quote": r.quote, "url": p.url})
                       for r in p.results]
            variants += p.flowhub_variants
    ranked.sort(key=lambda t: t[0])  # stable: keeps page order within a rank
    inputs: dict = {"capabilities": [], "use_cases": [], "results": [], "page_summaries": [],
                    "cases": [], "flowhub_variants": list(dict.fromkeys(v for v in variants if v))}
    used = len(json.dumps(inputs, ensure_ascii=False))
    left = 0
    for _rank, key, item in ranked:
        size = len(json.dumps(item, ensure_ascii=False)) + 2  # item plus ", " separator
        if used + size > PROFILE_INPUT_CHARS:
            left += 1
            continue
        inputs[key].append(item)
        used += size
    if left and errors is not None:
        errors.append(f"profile {name}: input capped at {PROFILE_INPUT_CHARS} chars "
                      f"({left} of {len(ranked)} items left out, lowest-ranked first)")
    return inputs


def _has_items(inputs: dict) -> bool:
    return any(inputs[k] for k in ("capabilities", "use_cases", "results", "cases"))


def _source_urls(inputs: dict) -> list[str]:
    urls = [i["url"] for k in ("capabilities", "use_cases", "results", "page_summaries", "cases")
            for i in inputs[k]]
    return list(dict.fromkeys(u for u in urls if u))


def _quotes(inputs: dict) -> list[tuple[str, str]]:
    out = [(i["quote"], i["url"]) for k in ("capabilities", "use_cases", "results") for i in inputs[k]]
    for c in inputs["cases"]:
        out += [(u["quote"], c["url"]) for u in c["usage"] if u["quote"]]
    return out


def _docs_profile(product: dict) -> ProductProfile:
    return ProductProfile(name=product["name"], what_it_is=product["what_it_does"],
                          source_urls=[DOCS_URL], from_docs=True)


def validate_profile(name: str, draft: ProfileDraft, inputs: dict, errors: list[str]) -> ProductProfile:
    quotes = _quotes(inputs)
    capabilities = []
    for c in draft.capabilities:
        url = next((u for q, u in quotes if quote_in_text(c.quote, q)), None)
        if url is None:
            errors.append(f"profile {name}: dropped capability {c.capability!r} (quote not in verified items)")
            continue
        capabilities.append(ProductCapability(capability=c.capability, quote=c.quote, source_url=url))
    cases = {normalize(c["brand"]): c for c in inputs["cases"]}
    proof = []
    for p in draft.proof:
        case = cases.get(normalize(p.brand))
        result = next((r for r in (case["results"] if case else [])
                       if normalize(r) == normalize(p.result) or quote_in_text(p.result, r)), None)
        if case is None or result is None:
            errors.append(f"profile {name}: dropped proof {p.brand!r} / {p.result!r} (no verified case result)")
            continue
        if all(x.brand != case["brand"] or x.result != result for x in proof):
            proof.append(Proof(brand=case["brand"], result=result, source_url=case["url"]))
    allowed = {normalize(v): v for v in inputs["flowhub_variants"]}
    named = list(dict.fromkeys(allowed[normalize(v)] for v in draft.variants if normalize(v) in allowed))
    return ProductProfile(
        name=name, what_it_is=draft.what_it_is.strip(), capabilities=capabilities,
        best_channels=list(dict.fromkeys(c.strip() for c in draft.best_channels if c.strip())),
        channel_kind=draft.channel_kind, variants=[v for v in named if is_hub_variant(v)],
        features=profile_features(name, named), proof=proof,
        source_urls=_source_urls(inputs))


def _profile(llm: LLM, product: dict, pages: list[PageKnowledge], cases: list["Case"],
             errors: list[str], cap: CostCap | None = None) -> ProductProfile:
    name = product["name"]
    inputs = _product_inputs(name, pages, cases, errors)
    if not _has_items(inputs):
        errors.append(f"profile {name}: no verified site items; docs/flowcode.md one-liner used")
        return _docs_profile(product)
    user = f"PRODUCT: {name}\n\n" + json.dumps(inputs, ensure_ascii=False)
    try:
        if cap is not None:
            cap.check()
        draft = llm.parse(model=STRONG_MODEL, system=PROFILE_SYSTEM, user=user, schema=ProfileDraft)
    except SkippedForCost:
        errors.append(f"profile {name}: skipped, cost cap reached; docs one-liner used")
        return _docs_profile(product)
    except Exception as e:  # noqa: BLE001
        errors.append(f"profile {name}: synthesis failed ({type(e).__name__}); docs one-liner used")
        return _docs_profile(product)
    return validate_profile(name, draft, inputs, errors)


def build_profiles(llm: LLM, products: list[dict], pages: list[PageKnowledge], cases: list["Case"],
                   errors: list[str], cap: CostCap | None = None) -> list[ProductProfile]:
    """One STRONG_MODEL synthesis per canonical product, in docs order."""
    per = [[] for _ in products]
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        profiles = list(pool.map(lambda i: _profile(llm, products[i], pages, cases, per[i], cap),
                                 range(len(products))))
    for e in per:
        errors += e
    return profiles


def crawl_pages(llm: LLM, urls: list[str], fetch, aliases: dict[str, str],
                errors: list[str], cap: CostCap | None = None,
                ecache: ExtractionCache | None = None) -> list[PageKnowledge]:
    """Fetch + extract every URL concurrently; failures go to errors, results keep URL order.

    `fetch(url) -> CachedPage | None` is the cached page fetcher."""
    def one(url: str) -> tuple[PageKnowledge | None, list[str]]:
        errs: list[str] = []
        try:
            page = fetch(url)
        except Exception as e:  # noqa: BLE001
            return None, [f"{url}: fetch failed ({type(e).__name__})"]
        if page is None:
            return None, [f"{url}: fetch failed"]
        if page.status != 200:
            return None, [f"{url}: status {page.status}"]
        return extract_page(llm, url, page, aliases, errs, cap, ecache), errs

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = list(pool.map(one, urls))
    pages = []
    for page, errs in results:
        errors += errs
        if page is not None:
            pages.append(page)
    return pages


# ------------------------------------------------------------------ channel matrix

class ChannelRow(BaseModel):
    layer: Layer
    products: list[str] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)  # docs/flowcode.md, product names, case URLs


class TouchpointUse(BaseModel):
    """A touchpoint seen in customer-story usage chains, with the products and variants used there."""
    touchpoint: str
    channel_kind: ChannelKind
    products: list[str] = Field(default_factory=list)
    variants: list[str] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)


class HubVariantRow(BaseModel):
    industry: str
    variants: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)


class ChannelMatrix(BaseModel):
    rows: list[ChannelRow] = Field(default_factory=list)
    touchpoints: list[TouchpointUse] = Field(default_factory=list)
    hub_variants: list[HubVariantRow] = Field(default_factory=list)

    def products_for(self, channel_kind: str) -> list[str]:
        """Entry products for a touchpoint: physical, digital, or both (physical then digital)."""
        layers = {"physical": ["physical"], "digital": ["digital"], "both": ["physical", "digital"]}
        rows = {r.layer: r for r in self.rows}
        out: list[str] = []
        for layer in layers.get(channel_kind, [channel_kind]):
            out += [p for p in (rows[layer].products if layer in rows else []) if p not in out]
        return out


def _docs_layers() -> list[ChannelRow]:
    rows = re.findall(r"^\| (\w+) \| (.+?) \| (.+?) \|$", _docs_section("Channel → product defaults"), re.M)
    return [ChannelRow(layer=layer, products=[p.strip() for p in prods.split(",") if p.strip()],
                       channels=[c.strip() for c in chans.split(",") if c.strip()], sources=[DOCS_URL])
            for layer, prods, chans in rows if layer != "Layer"]


def _docs_hub_variants() -> dict[str, str]:
    m = re.search(r"FlowHub variants by industry[^:\n]*:(.+)", _docs_text())
    pairs = [part.split("→") for part in (m.group(1).split(";") if m else [])]
    return {a.strip(): b.strip() for a, b in (p for p in pairs if len(p) == 2)}


def _add(items: list[str], *new: str) -> None:
    for n in new:
        if n and n not in items:
            items.append(n)


def build_channel_matrix(profiles: list[ProductProfile], cases: list["Case"]) -> ChannelMatrix:
    """Deterministic: docs layers fix each known product's layer; site-grounded profiles add channels
    (and place products the docs leave unassigned); case usage chains add touchpoints and variants."""
    rows = {r.layer: r for r in _docs_layers()}
    for layer in ("physical", "digital", "destination", "identity", "platform"):
        rows.setdefault(layer, ChannelRow(layer=layer))
    assigned = {p: r.layer for r in rows.values() for p in r.products}

    def entry_layers(kind: str) -> list[str]:
        return ["physical", "digital"] if kind == "both" else [kind]

    for prof in profiles:
        if prof.from_docs:
            continue
        layers = [assigned[prof.name]] if prof.name in assigned else entry_layers(prof.channel_kind)
        for layer in layers:
            _add(rows[layer].products, prof.name)
            _add(rows[layer].channels, *prof.best_channels)
            _add(rows[layer].sources, prof.name)

    touch: dict[str, TouchpointUse] = {}
    docs_hubs = _docs_hub_variants()
    hubs: dict[str, HubVariantRow] = {
        ind: HubVariantRow(industry=ind, variants=[v], source_urls=[DOCS_URL]) for ind, v in docs_hubs.items()}
    for case in cases:
        for u in case.usage:
            key = normalize(u.touchpoint)
            t = touch.setdefault(key, TouchpointUse(touchpoint=u.touchpoint, channel_kind=u.channel_kind))
            if t.channel_kind != u.channel_kind:
                t.channel_kind = "both"
            _add(t.products, *u.flowcode_products)
            if is_hub_variant(u.flowhub_variant):
                _add(t.variants, u.flowhub_variant.strip())
            _add(t.brands, case.brand)
            _add(t.source_urls, case.source_url)
            for layer in entry_layers(u.channel_kind):
                _add(rows[layer].channels, u.touchpoint)
                _add(rows[layer].sources, case.source_url)
            variant = u.flowhub_variant.strip()
            if not is_hub_variant(variant):
                continue
            h = hubs.get(case.industry)
            if case.industry in docs_hubs:  # the docs industry -> variant mapping always wins
                if variant == docs_hubs[case.industry]:
                    _add(h.source_urls, case.source_url)
                continue
            if h is None:
                h = hubs[case.industry] = HubVariantRow(industry=case.industry)
            _add(h.variants, variant)
            _add(h.source_urls, case.source_url)
    order = ["physical", "digital", "destination", "identity", "platform"]
    return ChannelMatrix(rows=[rows[k] for k in order], touchpoints=list(touch.values()),
                         hub_variants=list(hubs.values()))
