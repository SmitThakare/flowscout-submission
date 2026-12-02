"""Crawl flowcode.com into a FlowcodeCatalog: every page's knowledge, product profiles, channel matrix,
customer-story cases (with usage chains), plays, releases."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date as date_type
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import BaseModel, Field

from flowscout import storage
from flowscout.cache import PageCache
from flowscout.catalog import knowledge as kb
from flowscout.catalog.knowledge import (
    MAX_WORKERS, USAGE_STATS, CaseUsage, ChannelMatrix, CostCap, ExtractionCache, PageKnowledge,
    ProductProfile, SkippedForCost, build_channel_matrix, build_profiles, cached_parse, crawl_pages,
    page_products, verify_usages)
from flowscout.catalog.knowledge import canonical_products as _canonical_products
from flowscout.catalog.knowledge import pkey as _pkey
from flowscout.config import CATALOG_PATH, CHEAP_MODEL, ROOT_DIR, STRONG_MODEL
from flowscout.fetch import USER_AGENT, fetch_page
from flowscout.llm import LLM
from flowscout.models import PlayType, Precedent, Stage
from flowscout.segments import SegmentConfig
from flowscout.text import normalize, quote_in_text

SITE = "https://www.flowcode.com"
SITEMAP_URL = f"{SITE}/sitemap.xml"
DOCS_PATH = ROOT_DIR / "docs" / "flowcode.md"
DOCS_URL_REL = "docs/flowcode.md"

# key -> (path prefix used to filter sitemap URLs, seed index page used as fallback)
SECTIONS: dict[str, tuple[str, str]] = {
    "product": ("/product/", "/product"),
    "industry": ("/industry/", "/industry"),
    "customer_story": ("/case-study/", "/customer-stories"),
    "feature_release": ("/feature-release", "/feature-release"),
}

# Section hub pages whose links are also crawled (Resources, Getting Started, ...), besides the homepage.
HUB_PATHS = ["/customer-stories", "/company/blog", "/feature-release", "/get-started", "/pricing",
             "/platform", "/enterprise-onboarding-guide"]
# Legal pages, contact/request forms and site search are not product knowledge.
SKIP_PATH = re.compile(r"^/(terms(/|$)|contact|cdn-cgi/|company/search-blog|request-demo)|-request$")
SKIP_EXT = re.compile(r"\.(xml|pdf|png|jpe?g|gif|svg|webp|zip|css|js)$", re.I)

PAGE_CHARS = kb.PAGE_CHARS
PRODUCT_CHARS = 1500


class Case(BaseModel):
    brand: str
    industry: str
    touchpoints: list[str] = Field(default_factory=list)
    journey_steps: list[str] = Field(default_factory=list)
    flowcode_products: list[str] = Field(default_factory=list)
    results: list[str] = Field(default_factory=list)
    quotes: list[str] = Field(default_factory=list)
    usage: list[CaseUsage] = Field(default_factory=list)  # touchpoint -> products -> steps -> data -> results
    source_url: str = ""  # always set by code from the fetched page, never by the model


class Play(BaseModel):
    id: str
    name: str
    touchpoints: list[str] = Field(default_factory=list)
    lifecycle_stages: list[Stage] = Field(default_factory=list)
    flowcode_products: list[str] = Field(default_factory=list)
    precedent: Precedent | None = None
    industries_proven: list[str] = Field(default_factory=list)


class PlaysDraft(BaseModel):
    plays: list[Play]


class FlowcodeCatalog(BaseModel):
    built_at: datetime
    products: list[dict] = Field(default_factory=list)
    cases: list[Case] = Field(default_factory=list)
    plays: list[Play] = Field(default_factory=list)
    releases: list[dict] = Field(default_factory=list)
    terms: list[str] = Field(default_factory=list)
    pages: list[PageKnowledge] = Field(default_factory=list)
    product_profiles: list[ProductProfile] = Field(default_factory=list)
    channel_matrix: ChannelMatrix | None = None
    build_errors: list[str] = Field(default_factory=list)
    # usage-chain retention (chains_kept/dropped, labels_verified/unverified), partial, skipped_calls
    build_stats: dict[str, int] = Field(default_factory=dict)

    def products_for(self, channel_kind: str) -> list[str]:
        """Entry products for a physical / digital / both touchpoint (docs defaults if not built)."""
        matrix = self.channel_matrix or build_channel_matrix([], [])
        return matrix.products_for(channel_kind)

    def play_type(self, play: Play, segment: SegmentConfig) -> PlayType:
        if segment.name in play.industries_proven:
            return "proven"
        return "adjacent" if play.industries_proven else "new"


# ---------------------------------------------------------------- URL discovery

def _clean(url: str) -> str:
    p = urlsplit(url.strip())
    return f"{p.scheme}://{p.netloc}{p.path.rstrip('/')}"


def _in_site(url: str) -> bool:
    return urlsplit(url).netloc.lower().removeprefix("www.") == "flowcode.com"


def _get_text(client: httpx.Client, url: str) -> str | None:
    try:
        r = client.get(url, headers={"User-Agent": USER_AGENT}, timeout=15,
                       follow_redirects=True)
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError):
        return None
    return r.text if r.status_code == 200 else None


def _sitemap_locs(client: httpx.Client, url: str, depth: int = 0) -> list[str]:
    body = _get_text(client, url)
    if body is None:
        return []
    locs = [m.strip() for m in re.findall(r"<loc>\s*(.*?)\s*</loc>", body, re.S)]
    out: list[str] = []
    for loc in locs:
        if loc.endswith(".xml") and depth < 1:  # sitemap index: one level of children
            out += _sitemap_locs(client, loc, depth + 1)
        else:
            out.append(loc)
    return out


def _classify(urls: list[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {k: [] for k in SECTIONS}
    for raw in urls:
        if not _in_site(raw):
            continue
        url = _clean(raw)
        path = urlsplit(url).path
        for key, (prefix, _seed) in SECTIONS.items():
            if prefix.endswith("/") and path == prefix:  # bare section index, not a page
                continue
            if path.startswith(prefix) and url not in found[key]:
                found[key].append(url)
    return found


def _links(client: httpx.Client, url: str) -> list[str]:
    body = _get_text(client, url) or ""
    return [urljoin(url, h) for h in re.findall(r'href=["\']([^"\']+)', body)]


def _keep(url: str) -> bool:
    path = urlsplit(url).path
    return (_in_site(url) and urlsplit(url).scheme in ("http", "https")
            and not SKIP_PATH.search(path) and not SKIP_EXT.search(path))


HELP_BASES = ["https://help.flowcode.com/en", "https://help.flowcode.com/enterprise/en"]
MAX_HELP_ARTICLES = 400
_HELP_COLLECTION = re.compile(r"^/(?:enterprise/)?en/collections/\d+-[\w-]+$")
_HELP_ARTICLE = re.compile(r"^/(?:enterprise/)?en/articles/\d+-[\w-]+$")


def discover_help(client: httpx.Client, errors: list[str] | None = None) -> list[str]:
    """Help-center article URLs: each base's home -> collection pages -> article links, deduped,
    capped at MAX_HELP_ARTICLES. A page that fails to load is recorded in `errors`, not raised."""
    def links(url: str, pattern: re.Pattern) -> list[str]:
        body = _get_text(client, url)
        if body is None:
            if errors is not None:
                errors.append(f"{url}: help center page not fetched")
            return []
        found = (_clean(urljoin(url, h)) for h in re.findall(r'href=["\']([^"\']+)', body))
        return [u for u in found if urlsplit(u).hostname == kb.HELP_HOST
                and pattern.match(urlsplit(u).path)]

    articles: list[str] = []
    for base in HELP_BASES:
        for col in dict.fromkeys(links(base + "/", _HELP_COLLECTION)):
            articles += links(col, _HELP_ARTICLE)
    return list(dict.fromkeys(articles))[:MAX_HELP_ARTICLES]


def discover_site(client: httpx.Client | None = None) -> list[str]:
    """Every flowcode.com page: sitemap.xml + homepage nav/footer links + section hub links, plus
    help-center articles (help.flowcode.com, capped), deduped.

    Skips legal pages and contact/request forms."""
    own = client is None
    c = client or httpx.Client()
    try:
        raw = _sitemap_locs(c, SITEMAP_URL)
        home = _links(c, SITE)
        raw += [SITE] + home
        hubs = [SITE + p for p in HUB_PATHS]
        hubs += [u for u in home if _in_site(u) and _clean(u).count("/") == 3]  # top-level nav pages
        for hub in dict.fromkeys(_clean(h) for h in hubs):
            raw += _links(c, hub)
        out: list[str] = []
        for u in raw:
            if not _keep(u):
                continue
            u = _clean(u)
            u = SITE if urlsplit(u).path == "" else u
            if u not in out:
                out.append(u)
        return out + [u for u in discover_help(c) if u not in out]
    finally:
        if own:
            c.close()


def discover_urls(client: httpx.Client | None = None,
                  site: list[str] | None = None) -> dict[str, list[str]]:
    own = client is None
    c = client or httpx.Client()
    try:
        found = _classify(site if site is not None else discover_site(c))
        # A section the sitemap and nav did not cover: read its known index page for links.
        for key, (_prefix, seed) in SECTIONS.items():
            if found[key]:
                continue
            seed_url = SITE + seed
            links = [seed_url] + _links(c, seed_url)
            found[key] = _classify(links)[key]
            if key != "feature_release":  # index pages are not content, except the release log
                found[key] = [u for u in found[key] if u != seed_url]
        return found
    finally:
        if own:
            c.close()


# ------------------------------------------------------------------- docs fallback

def _docs_text() -> str:
    try:
        return DOCS_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


def _docs_section(doc: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", doc, re.M | re.S)
    return m.group(1) if m else ""


def _docs_products() -> list[dict]:
    rows = re.findall(r"^\| (.+?) \| (.+?) \|$", _docs_section(_docs_text(), "Products"), re.M)
    return [{"name": n, "what_it_does": w, "source_url": "docs/flowcode.md"}
            for n, w in rows if n != "Product" and not set(n) <= {"-"}]


def _product_aliases(products: list[dict] | None = None) -> dict[str, str]:
    """match key -> canonical product name (docs/flowcode.md Products table, or the given products).

    Each "/"-separated part is an alias, and so is its singular ("FlowHub" -> "FlowHubs™")."""
    out: dict[str, str] = {}
    for p in _docs_products() if products is None else products:
        out[_pkey(p["name"])] = p["name"]
        for part in p["name"].split("/"):
            key = _pkey(part)
            out.setdefault(key, p["name"])
            if key.endswith("s") and len(key) > 3:
                out.setdefault(key[:-1], p["name"])
    return out


def _docs_proof() -> list[str]:
    """The "Proof (their published results)" bullet lines from docs/flowcode.md."""
    body = _docs_section(_docs_text(), "Proof")
    return [m.strip() for m in re.findall(r"^- (.+)$", body, re.M)]


def _docs_industries() -> list[str]:
    m = re.search(r"Customer stories by industry:(.+)", _docs_text())
    names: list[str] = []
    for chunk in (m.group(1).split(",") if m else []):
        for part in re.sub(r"\s+\d+\s*$", "", chunk.strip()).split("/"):
            if part.strip():
                names.append(part.strip())
    return names


def _ikey(name: str) -> str:
    return re.sub(r"\s+", " ", name.lower().replace(" and ", " & ")).strip()


def _canonical_industry(name: str, industries: list[str]) -> str | None:
    k = _ikey(name)
    for ind in industries:
        ik = _ikey(ind)
        if k == ik or k.startswith(ik) or (len(k) > 3 and ik.startswith(k)):
            return ind
    return None


def _docs_terms() -> list[str]:
    return re.findall(r'"([^"]+)"', _docs_section(_docs_text(), "Their words (use these)"))


def _docs_releases() -> list[dict]:
    body = _docs_section(_docs_text(), "2026 product releases").strip().split("\n")[0]
    titles = [t.strip() for t in body.split(".")[0].split(",") if t.strip()]
    return [{"date": None, "title": t, "source_url": "docs/flowcode.md"} for t in titles]


# ------------------------------------------------------------------------- build

class ReleaseEntry(BaseModel):
    title: str
    date: date_type | None = None


class ReleasesDraft(BaseModel):
    releases: list[ReleaseEntry]


def _extract_releases(llm: LLM, url: str, text: str, errors: list[str],
                      cap: CostCap | None = None) -> list[dict]:
    try:
        if cap is not None:
            cap.check()
        draft = llm.parse(model=CHEAP_MODEL, system=RELEASES_SYSTEM,
                          user=f"URL: {url}\n\n{text[:PAGE_CHARS]}", schema=ReleasesDraft)
    except SkippedForCost:
        return []
    except Exception as e:  # noqa: BLE001
        errors.append(f"{url}: release extraction failed ({type(e).__name__})")
        return []
    return [{"date": r.date.isoformat() if r.date else None, "title": r.title.strip(),
             "source_url": url}
            for r in draft.releases if quote_in_text(r.title, text)]


def _fetch_ok(url: str, cache: PageCache, client: httpx.Client | None) -> tuple[str | None, str]:
    page = fetch_page(url, cache, client)
    if page is None:
        return None, "fetch failed"
    if page.status != 200 or not page.text.strip():
        return None, f"status {page.status}" if page.status != 200 else "empty page"
    return page.text, ""


CASE_SYSTEM = (
    "You extract one structured customer story from a flowcode.com page. Use only facts stated "
    "on the page. `results` and `quotes` must be copied verbatim from the page text. "
    "`industry` is one of: {industries}. `touchpoints` are physical or digital touchpoints "
    "(e.g. packaging, TV, event). `flowcode_products` use only Flowcode's own product names: "
    "{products}. `usage`: one chain per touchpoint showing HOW the brand used Flowcode: `touchpoint` "
    "(a short phrase copied from the page), `channel_kind` physical, digital or both, "
    "`flowcode_products`, `flowhub_variant` if named, `journey_steps` and `data_captured` as short "
    "phrases copied verbatim from the page, `results` copied verbatim, and a verbatim `quote` that "
    "shows the touchpoint in use. Leave `source_url` empty.")

RELEASES_SYSTEM = (
    "You list the entries of Flowcode's Feature Release Log page. One entry per shipped "
    "feature: `title` copied verbatim from the page, `date` if the page gives one. Use only "
    "what the page states.")

PLAYS_SYSTEM = (
    "You derive reusable Flowcode plays from customer cases and product pages. A play is a "
    "repeatable way to use Flowcode at a touchpoint. Each play's `precedent.brand` must be the "
    "brand of one of the provided cases; omit the precedent if none fits. `industries_proven` "
    "lists only industries of provided cases that prove the play. Use only the provided facts.")


def _extract_case(llm: LLM, url: str, text: str, errors: list[str], cap: CostCap | None = None,
                  ecache: ExtractionCache | None = None,
                  stats: dict[str, int] | None = None) -> Case | None:
    sent = text[:PAGE_CHARS]
    try:
        system = CASE_SYSTEM.format(industries=", ".join(_docs_industries()),
                                    products=", ".join(_product_aliases().values()))
        case = cached_parse(cap, ecache, url, sent, Case, lambda: llm.parse(
            model=CHEAP_MODEL, system=system, user=f"URL: {url}\n\n{sent}", schema=Case),
                            system)
    except SkippedForCost:
        return None
    except Exception as e:  # noqa: BLE001 - any LLM failure must not abort the crawl
        errors.append(f"{url}: case extraction failed ({type(e).__name__})")
        return None
    if not case.brand.strip():
        errors.append(f"{url}: no brand extracted")
        return None
    industry = _canonical_industry(case.industry, _docs_industries())
    if industry is None:
        errors.append(f"{url}: unknown industry {case.industry!r} kept as-is")
    return case.model_copy(update={
        "source_url": url,
        "industry": industry or case.industry,
        "flowcode_products": _canonical_products(case.flowcode_products, _product_aliases(), url, errors),
        "results": [r for r in case.results if quote_in_text(r, text)],
        "quotes": [q for q in case.quotes if quote_in_text(q, text)],
        "usage": verify_usages(case.usage, text, _product_aliases(), url, errors, stats),
    })


def _validate_plays(draft: list[Play], cases: list[Case], errors: list[str]) -> list[Play]:
    aliases = _product_aliases()
    by_brand = {normalize(c.brand): c for c in cases}
    industries = {c.industry for c in cases}
    plays: list[Play] = []
    seen: set[str] = set()
    for p in draft:
        case = by_brand.get(normalize(p.precedent.brand)) if p.precedent else None
        precedent = None
        proven = [i for i in dict.fromkeys(p.industries_proven) if i in industries]
        if case and p.precedent:
            wanted = normalize(p.precedent.result)
            result = next((r for r in case.results if normalize(r) == wanted),
                          case.results[0] if case.results else "")
            if result:
                precedent = Precedent(brand=case.brand, industry=case.industry, result=result,
                                      source_url=case.source_url)
                if case.industry not in proven:
                    proven.append(case.industry)
        pid = re.sub(r"[^a-z0-9]+", "-", (p.id or p.name).lower()).strip("-") or f"play-{len(plays)+1}"
        while pid in seen:
            pid += "-2"
        seen.add(pid)
        plays.append(p.model_copy(update={"id": pid, "precedent": precedent,
                                          "industries_proven": proven,
                                          "flowcode_products": _canonical_products(
                                              p.flowcode_products, aliases, f"play {pid}", errors)}))
    return plays


@dataclass
class CatalogPlan:
    """What a build will crawl, known before any model call (the CLI's cost guard)."""
    pages: list[str]
    urls: dict[str, list[str]]

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def help_count(self) -> int:
        return sum(1 for u in self.pages if kb.page_type(u) == "help")

    @property
    def model_calls(self) -> int:
        """Upper bound: one cheap call per page, case and release page; one strong call per
        product profile; one strong call for plays."""
        return (self.page_count + len(self.urls["customer_story"]) + len(self.urls["feature_release"])
                + kb.product_count() + 1)


def plan_catalog(client: httpx.Client | None = None) -> CatalogPlan:
    own = client is None
    c = client or httpx.Client()
    try:
        site = discover_site(c)
        urls = discover_urls(c, site)
        pages = list(dict.fromkeys(site + [u for v in urls.values() for u in v]))
        return CatalogPlan(pages=pages, urls=urls)
    finally:
        if own:
            c.close()


def build_catalog(llm: LLM, cache: PageCache, client: httpx.Client | None = None,
                  plan: CatalogPlan | None = None, max_cost: float | None = None) -> FlowcodeCatalog:
    """Crawl and build. `max_cost` (USD, from llm.budget) stops new model calls once reached:
    the catalog is then marked partial. Page and case extractions are cached under cache.dir."""
    own = client is None
    c = client or httpx.Client()
    try:
        return _build(llm, cache, c, plan or plan_catalog(c), CostCap(llm.budget, max_cost))
    finally:
        if own:
            c.close()


def _case_from(llm: LLM, url: str, cache: PageCache, client: httpx.Client, cap: CostCap,
               ecache: ExtractionCache) -> tuple[Case | None, list[str], dict[str, int]]:
    errs: list[str] = []
    stats: dict[str, int] = {}
    text, why = _fetch_ok(url, cache, client)
    if text is None:
        return None, [f"{url}: {why}"], stats
    return _extract_case(llm, url, text, errs, cap, ecache, stats), errs, stats


def _build(llm: LLM, cache: PageCache, client: httpx.Client, plan: CatalogPlan,
           cap: CostCap) -> FlowcodeCatalog:
    urls = plan.urls
    errors: list[str] = []
    if not plan.pages:
        errors.append("discovery found no flowcode.com URLs; using docs/flowcode.md only")
    aliases = _product_aliases()
    ecache = ExtractionCache(cache.dir)

    # 1. Whole-site knowledge: every page, one cheap extraction each, quotes verified.
    pages = crawl_pages(llm, plan.pages, lambda u: fetch_page(u, cache, client), aliases, errors,
                        cap, ecache)

    # Canonical names come from docs/flowcode.md; crawled pages only enrich them.
    products = _docs_products()
    by_name = {p["name"]: p for p in products}
    for url in urls["product"]:
        text, why = _fetch_ok(url, cache, client)
        if text is None:
            errors.append(f"{url}: {why}")
            continue
        covered = page_products(url)
        if not covered:
            errors.append(f"{url}: product page matches no canonical product name")
            continue
        for name in covered:
            if by_name[name]["source_url"] == DOCS_URL_REL:
                by_name[name].update(what_it_does=text[:PRODUCT_CHARS], source_url=url)

    # 2. Customer stories, each with its usage chains.
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        case_results = list(pool.map(lambda u: _case_from(llm, u, cache, client, cap, ecache),
                                     urls["customer_story"]))
    cases: list[Case] = []
    stats: dict[str, int] = {k: 0 for k in USAGE_STATS}
    for case, errs, case_stats in case_results:
        errors += errs
        for k, v in case_stats.items():
            stats[k] += v
        if case:
            cases.append(case)

    releases: list[dict] = []
    for url in urls["feature_release"]:
        text, why = _fetch_ok(url, cache, client)
        if text is None:
            errors.append(f"{url}: {why}")
            continue
        releases += _extract_releases(llm, url, text, errors, cap)

    if not releases:
        releases = _docs_releases()

    # 3. Product profiles (one strong call per product) and the channel matrix (deterministic).
    profiles = build_profiles(llm, products, pages, cases, errors, cap)
    for prof in profiles:
        if not prof.from_docs and prof.what_it_is:
            by_name[prof.name]["what_it_does"] = prof.what_it_is
            if by_name[prof.name]["source_url"] == DOCS_URL_REL and prof.source_urls:
                by_name[prof.name]["source_url"] = prof.source_urls[0]
    matrix = build_channel_matrix(profiles, cases)

    plays: list[Play] = []
    if cases:
        context = json.dumps({
            "cases": [c.model_dump() for c in cases],
            "products": [{"name": p["name"], "what_it_does": p["what_it_does"][:PRODUCT_CHARS]}
                         for p in products]}, ensure_ascii=False)
        try:
            cap.check()
            draft = llm.parse(model=STRONG_MODEL, system=PLAYS_SYSTEM, user=context,
                              schema=PlaysDraft)
            plays = _validate_plays(draft.plays, cases, errors)
        except SkippedForCost:
            pass
        except Exception as e:  # noqa: BLE001
            errors.append(f"plays derivation failed ({type(e).__name__})")

    stats["partial"] = int(cap.tripped)
    stats["skipped_calls"] = cap.skipped
    if cap.tripped:
        errors.append(f"build partial: cost cap ${cap.max_cost:.2f} reached; {cap.skipped} model "
                      "calls skipped (re-run resumes from cached extractions)")
    return FlowcodeCatalog(built_at=datetime.now(timezone.utc), products=products, cases=cases,
                           plays=plays, releases=releases, terms=_docs_terms(), pages=pages,
                           product_profiles=profiles, channel_matrix=matrix, build_errors=errors,
                           build_stats=stats)


# --------------------------------------------------------------------- persistence

def load_catalog(path: Path = CATALOG_PATH) -> FlowcodeCatalog:
    return FlowcodeCatalog.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_catalog(cat: FlowcodeCatalog, path: Path, conn) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = cat.model_dump_json(indent=2)
    path.write_text(payload, encoding="utf-8")
    storage.save_catalog_version(conn, cat.built_at.isoformat(), payload)


def refusal_reason(old: FlowcodeCatalog | None, new: FlowcodeCatalog) -> str | None:
    """Why `new` must not replace `old` (a failed crawl), or None if it is safe to save."""
    if not new.cases:
        return "new catalog has 0 cases"
    if old and new.build_stats.get("partial") and not old.build_stats.get("partial"):
        return "new catalog is partial (cost cap reached); the existing complete catalog is kept"
    if old and len(new.cases) * 2 < len(old.cases):
        return f"new catalog has {len(new.cases)} cases, fewer than half of the existing {len(old.cases)}"
    if old and len(new.pages) * 2 < len(old.pages):
        return f"new catalog has {len(new.pages)} pages, fewer than half of the existing {len(old.pages)}"
    return None


def diff_catalog(old: FlowcodeCatalog, new: FlowcodeCatalog) -> dict:
    """New cases (brand names), new releases (release dicts) and new plays (ids)."""
    old_brands = {normalize(c.brand) for c in old.cases}
    old_releases = {(normalize(r.get("title", "")), r.get("date")) for r in old.releases}
    old_plays = {p.id for p in old.plays}
    return {
        "new_cases": [c.brand for c in new.cases if normalize(c.brand) not in old_brands],
        "new_releases": [r for r in new.releases
                         if (normalize(r.get("title", "")), r.get("date")) not in old_releases],
        "new_plays": [p.id for p in new.plays if p.id not in old_plays],
    }
