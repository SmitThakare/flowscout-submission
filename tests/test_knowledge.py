"""Flowcode knowledge base: whole-site crawl, per-page knowledge, product profiles, channel matrix."""
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx

from flowscout.cache import PageCache
from flowscout.catalog import knowledge as kb
from flowscout.catalog.build import (
    Case, FlowcodeCatalog, PlaysDraft, build_catalog, discover_site, discover_urls, plan_catalog,
    refusal_reason)
from flowscout.catalog.knowledge import (
    CaseUsage, PageCapability, PageDraft, PageKnowledge, PageResult, PageUseCase, ProfileCapability,
    ProfileDraft, ProfileProof)
from tests.fakes import FakeLLM

BASE = "https://www.flowcode.com"
FIXTURE = Path(__file__).parent / "fixtures" / "pages" / "flowcode_story_waterpik.html"
STORY = f"{BASE}/case-study/waterpik"

SITEMAP = f"""<urlset>
<url><loc>{BASE}</loc></url>
<url><loc>{BASE}/product/flowurls</loc></url>
<url><loc>{BASE}/product/ids-personalization</loc></url>
<url><loc>{STORY}</loc></url>
<url><loc>{BASE}/terms/privacy-policy</loc></url>
<url><loc>{BASE}/contact-us</loc></url>
<url><loc>{BASE}/custom-bundle-request</loc></url>
<url><loc>{BASE}/blog/qr-on-tv</loc></url>
</urlset>"""

HOME = """<html><body><nav>
<a href="/product/flowurls">FlowURLs</a>
<a href="/customer-stories">Customer Stories</a>
<a href="/get-started">Getting Started</a>
<a href="/pricing">Pricing</a>
<a href="https://www.flowcode.com/enterprise-onboarding-guide#top">How teams launch</a>
<a href="https://app.flowcode.com/signin">Login</a>
<a href="https://other.com/x">x</a>
</nav><footer><a href="/terms/terms-of-use">Terms</a><a href="/company/team">Team</a></footer>
</body></html>"""

STORIES_HUB = '<a href="/case-study/waterpik">w</a><a href="/case-study/hub-only">h</a>'

FLOWURLS_PAGE = ("<html><body><h1>FlowURLs</h1><p>Branded short links that capture identity at "
                 "every click across email, SMS and social posts.</p><p>Brands see 3x more clicks "
                 "with branded links.</p></body></html>")
IDS_PAGE = ("<html><body><h1>FlowID &amp; Personalization</h1><p>FlowID builds a persistent "
            "first-party identity for every person who connects.</p><p>Smart Rules route each "
            "person by device, location and loyalty tier.</p></body></html>")


def make_client(sitemap: str | None = SITEMAP, extra: dict | None = None) -> httpx.Client:
    pages = {
        BASE: HOME,
        f"{BASE}/customer-stories": STORIES_HUB,
        f"{BASE}/get-started": "<html><body><p>The quickest path to your custom demo starts here.</p>"
                               '<a href="/enterprise-onboarding">onboard</a></body></html>',
        f"{BASE}/pricing": "<html><body><p>Priced by workspaces and monthly FlowIDs.</p></body></html>",
        f"{BASE}/enterprise-onboarding-guide": "<html><body><p>Go live in days.</p></body></html>",
        f"{BASE}/enterprise-onboarding": "<html><body><p>Onboarding steps.</p></body></html>",
        f"{BASE}/company/team": "<html><body><p>Our team.</p></body></html>",
        f"{BASE}/product/flowurls": FLOWURLS_PAGE,
        f"{BASE}/product/ids-personalization": IDS_PAGE,
        f"{BASE}/blog/qr-on-tv": "<html><body><p>QR codes on TV drive connections.</p></body></html>",
        STORY: FIXTURE.read_text(encoding="utf-8"),
        **(extra or {}),
    }

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url).rstrip("/")
        if url == f"{BASE}/sitemap.xml":
            return httpx.Response(200, text=sitemap) if sitemap is not None else httpx.Response(404)
        if url in pages:
            return httpx.Response(200, text=pages[url])
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


class RoutingLLM(FakeLLM):
    """FakeLLM that answers PageDraft by the page URL and ProfileDraft by product name,
    so concurrent calls get deterministic answers."""

    def __init__(self, pages: dict | None = None, profiles: dict | None = None, **kw):
        super().__init__(**kw)
        self.pages = pages or {}
        self.profiles = profiles or {}

    def parse(self, *, model, system, user, schema, effort="medium"):
        if schema.__name__ == "PageDraft":
            url = re.match(r"URL: (\S+)", user).group(1)
            with self._lock:
                self.calls.append({"kind": "parse", "model": model, "system": system, "user": user,
                                   "schema": "PageDraft", "effort": effort})
            if url not in self.pages:
                raise RuntimeError(f"no page answer for {url}")
            return self.pages[url]
        if schema.__name__ == "ProfileDraft":
            name = re.match(r"PRODUCT: (.+)", user).group(1).strip()
            with self._lock:
                self.calls.append({"kind": "parse", "model": model, "system": system, "user": user,
                                   "schema": "ProfileDraft", "effort": effort})
            if name not in self.profiles:
                raise RuntimeError(f"no profile answer for {name}")
            return self.profiles[name]
        return super().parse(model=model, system=system, user=user, schema=schema, effort=effort)


def empty_page(**kw) -> PageDraft:
    base = dict(summary="s", products=[], capabilities=[], use_cases=[], results=[],
                flowhub_variants=[])
    base.update(kw)
    return PageDraft(**base)


FLOWURLS_DRAFT = empty_page(
    summary="FlowURLs are branded, trackable short links.",
    products=["FlowURLs", "MagicLink"],
    capabilities=[
        PageCapability(product="FlowURLs™", capability="identity capture per click",
                       quote="capture identity at every click"),
        PageCapability(product="FlowURLs", capability="teleport", quote="links that teleport users"),
        PageCapability(product="MagicLink", capability="x", quote="Branded short links")],
    use_cases=[PageUseCase(touchpoint="email", channel_kind="digital", industry="",
                           products=["FlowURLs"], quote="across email, SMS and social posts")],
    results=[PageResult(metric="3x more clicks", quote="Brands see 3x more clicks"),
             PageResult(metric="10x revenue", quote="Brands see 10x revenue")],
    flowhub_variants=["ShopperHub"])

WATERPIK_USAGE = CaseUsage(
    touchpoint="product packaging", channel_kind="physical",
    flowcode_products=["Flowcodes", "FlowHubs™", "2-way CRM sync"], flowhub_variant="FlowHub",
    journey_steps=["scanned the Flowcode on the package", "landed on a branded FlowHub",
                   "teleported to the moon"],
    data_captured=["register the product", "join the brand's email list", "social security number"],
    results=["76% conversion rate", "a 500% lift"],
    quote="printed Flowcodes on its product packaging")


def waterpik_case(**kw) -> Case:
    base = dict(brand="Waterpik", industry="Retail & CPG", touchpoints=["packaging"],
                flowcode_products=["Flowcodes®", "FlowHubs™"], results=["76% conversion rate"],
                quotes=["We exceeded our original goal"], usage=[WATERPIK_USAGE])
    base.update(kw)
    return Case(**base)


def build(tmp_path, llm, client=None):
    return build_catalog(llm, PageCache(tmp_path / "c"), client or make_client())


# ------------------------------------------------------------------ discovery

def test_discover_site_merges_sitemap_nav_and_hub_links():
    site = discover_site(make_client())
    assert len(site) == len(set(site))
    for url in (f"{BASE}/product/flowurls", STORY, f"{BASE}/blog/qr-on-tv", BASE,
                f"{BASE}/customer-stories", f"{BASE}/get-started", f"{BASE}/pricing",
                f"{BASE}/company/team"):
        assert url in site, url
    # only on the homepage nav, not in the sitemap
    assert f"{BASE}/enterprise-onboarding-guide" in site
    # only on section hub pages (Customer Stories, Getting Started)
    assert f"{BASE}/case-study/hub-only" in site
    assert f"{BASE}/enterprise-onboarding" in site
    for skipped in ("/terms/privacy-policy", "/terms/terms-of-use", "/contact-us",
                    "/custom-bundle-request"):
        assert BASE + skipped not in site
    assert not [u for u in site if "app.flowcode.com" in u or "other.com" in u]


def test_discover_urls_includes_nav_found_case_studies():
    found = discover_urls(make_client())
    assert found["customer_story"] == [STORY, f"{BASE}/case-study/hub-only"]


def test_page_types_from_url():
    pt = kb.page_type
    assert pt(f"{BASE}/product/flowurls") == "product"
    assert pt(f"{BASE}/platform") == "platform"
    assert pt(f"{BASE}/industry/healthcare") == "industry"
    assert pt(f"{BASE}/case-study/waterpik") == "case_study"
    assert pt(f"{BASE}/feature-release") == "feature_release"
    assert pt(f"{BASE}/pricing") == "pricing"
    assert pt(f"{BASE}/partner/gs1-digital-link") == "partner"
    assert pt(f"{BASE}/blog/qr-on-tv") == "blog"
    assert pt(f"{BASE}/content/how-qr") == "blog"
    assert pt(f"{BASE}/company/team") == "company"
    assert pt(f"{BASE}/get-started") == "other"


def test_plan_counts_pages_and_model_calls():
    plan = plan_catalog(make_client())
    assert plan.page_count == len(plan.pages) == len(set(plan.pages))
    assert set(discover_site(make_client())) <= set(plan.pages)
    assert plan.model_calls == (plan.page_count + len(plan.urls["customer_story"])
                                + len(plan.urls["feature_release"]) + kb.product_count() + 1)
    assert kb.product_count() == 13


# ------------------------------------------------------------ page knowledge

def test_page_knowledge_is_verified_and_url_set_by_code(tmp_path):
    llm = RoutingLLM(pages={f"{BASE}/product/flowurls": FLOWURLS_DRAFT})
    cat = build(tmp_path, llm)
    page = next(p for p in cat.pages if p.url == f"{BASE}/product/flowurls")
    assert isinstance(page, PageKnowledge)
    assert page.page_type == "product"
    assert page.products == ["FlowURLs™"]
    assert [c.capability for c in page.capabilities] == ["identity capture per click"]
    assert [u.touchpoint for u in page.use_cases] == ["email"]
    assert page.use_cases[0].products == ["FlowURLs™"]
    assert [r.metric for r in page.results] == ["3x more clicks"]
    assert page.flowhub_variants == []  # ShopperHub is not on this page
    assert any("MagicLink" in e for e in cat.build_errors)
    models = {c["model"] for c in llm.calls if c["schema"] == "PageDraft"}
    assert models == {"claude-haiku-5-5"}


def test_every_discovered_page_is_extracted_and_failures_logged(tmp_path):
    llm = RoutingLLM(pages={f"{BASE}/product/flowurls": FLOWURLS_DRAFT})
    cat = build(tmp_path, llm)
    extracted = {c["user"].split()[1] for c in llm.calls if c["schema"] == "PageDraft"}
    site = set(discover_site(make_client()))
    fetchable = site - {f"{BASE}/case-study/hub-only"}  # 404 in the fixture
    assert fetchable <= extracted
    assert any("case-study/hub-only" in e for e in cat.build_errors)
    assert any("pricing" in e and "page extraction failed" in e for e in cat.build_errors)
    assert [p.url for p in cat.pages] == [f"{BASE}/product/flowurls"]


def test_multi_product_page_maps_to_all_its_products(tmp_path):
    url = f"{BASE}/product/ids-personalization"
    llm = RoutingLLM(pages={url: empty_page(products=[])})
    page = next(p for p in build(tmp_path, llm).pages if p.url == url)
    assert page.products == ["FlowID", "Smart Rules", "SmartFlow", "Audience Builder"]
    assert kb.page_products(f"{BASE}/product/analytics-integrations") == [
        "2-way CRM sync", "Conversion Pixel / Shopify Revenue Pixel"]
    assert kb.page_products(f"{BASE}/product/workspaces-api") == [
        "Workspaces + Enterprise Governance", "API / Dev Portal"]


def test_page_text_prefers_text_falls_back_to_full_text_and_truncates():
    from flowscout.cache import CachedPage
    when = datetime(2026, 11, 1, tzinfo=timezone.utc)
    text, truncated = kb.page_input(CachedPage("u", 200, "main text", when, "full"))
    assert (text, truncated) == ("main text", False)
    text, truncated = kb.page_input(CachedPage("u", 200, "  ", when, "full text"))
    assert (text, truncated) == ("full text", False)
    text, truncated = kb.page_input(CachedPage("u", 200, "x" * 40000, when, ""))
    assert len(text) == kb.PAGE_CHARS == 30000 and truncated


def test_truncation_is_recorded_in_build_errors(tmp_path):
    long = "<html><body><p>" + "Flowcode connects touchpoints. " * 1500 + "</p></body></html>"
    llm = RoutingLLM(pages={f"{BASE}/blog/qr-on-tv": empty_page()})
    cat = build(tmp_path, llm, make_client(extra={f"{BASE}/blog/qr-on-tv": long}))
    assert any("blog/qr-on-tv" in e and "truncated" in e for e in cat.build_errors)


def test_crawl_uses_six_workers(tmp_path, monkeypatch):
    seen = []
    real = kb.ThreadPoolExecutor

    def spy(*a, **kw):
        seen.append(kw.get("max_workers"))
        return real(*a, **kw)

    monkeypatch.setattr(kb, "ThreadPoolExecutor", spy)
    build(tmp_path, RoutingLLM())
    assert seen and set(seen) == {6}


# --------------------------------------------------------- case usage chains

def test_case_usage_chain_keeps_quote_verified_chain_and_marks_model_labels(tmp_path):
    clean = WATERPIK_USAGE.model_copy(update={
        "journey_steps": ["scanned the Flowcode on the package"],
        "data_captured": ["register the product"], "labels_verified": True})
    llm = RoutingLLM(parse_responses={"Case": [waterpik_case(usage=[WATERPIK_USAGE, clean])],
                                      "PlaysDraft": [PlaysDraft(plays=[])]})
    case = build(tmp_path, llm).cases[0]
    u, v = case.usage
    assert u.touchpoint == "product packaging" and u.channel_kind == "physical"
    assert u.flowcode_products == ["Flowcodes®", "FlowHubs™", "2-way CRM sync"]
    assert u.flowhub_variant == "FlowHub"
    # labels are kept as the model wrote them; one is not on the page, so the chain is flagged
    assert u.journey_steps == WATERPIK_USAGE.journey_steps
    assert u.data_captured == WATERPIK_USAGE.data_captured
    assert u.labels_verified is False
    assert u.results == ["76% conversion rate"]  # results are quotes: still verbatim-only
    assert v.labels_verified is True


def test_paraphrased_touchpoint_kept_unverified_quote_dropped_and_counted(tmp_path):
    bad_quote = WATERPIK_USAGE.model_copy(update={"quote": "a quote the page never said at all"})
    paraphrase = WATERPIK_USAGE.model_copy(update={"touchpoint": "on-box QR", "journey_steps": [],
                                                   "data_captured": [], "labels_verified": True})
    llm = RoutingLLM(parse_responses={"Case": [waterpik_case(usage=[bad_quote, paraphrase])],
                                      "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build(tmp_path, llm)
    [u] = cat.cases[0].usage
    assert u.touchpoint == "on-box QR" and u.labels_verified is False
    assert sum("usage dropped" in e for e in cat.build_errors) == 1
    assert any(f"{STORY}: usage chains kept 1, dropped 1; labels verified 0, unverified 1" in e
               for e in cat.build_errors)
    assert {k: cat.build_stats[k] for k in ("chains_kept", "chains_dropped", "labels_verified",
                                            "labels_unverified")} == {
        "chains_kept": 1, "chains_dropped": 1, "labels_verified": 0, "labels_unverified": 1}


def test_case_without_usage_still_loads():
    assert Case(brand="A", industry="Travel").usage == []
    assert Case.model_validate({"brand": "A", "industry": "Travel", "touchpoints": ["tv"]}).usage == []


# ---------------------------------------------------------- product profiles

def flowurls_profile(**kw) -> ProfileDraft:
    base = dict(
        what_it_is="Branded, trackable short links that capture identity at each click.",
        capabilities=[ProfileCapability(capability="identity capture per click",
                                        quote="capture identity at every click"),
                      ProfileCapability(capability="mind reading", quote="reads minds remotely")],
        best_channels=["email", "SMS"], channel_kind="digital",
        variants=["ShopperHub"],
        proof=[ProfileProof(brand="Waterpik", result="76% conversion rate"),
               ProfileProof(brand="Nonexistent Co", result="9x"),
               ProfileProof(brand="Waterpik", result="900% growth")])
    base.update(kw)
    return ProfileDraft(**base)


def test_one_strong_profile_call_per_product_with_its_own_items(tmp_path):
    llm = RoutingLLM(pages={f"{BASE}/product/flowurls": FLOWURLS_DRAFT},
                     profiles={"FlowURLs™": flowurls_profile()},
                     parse_responses={"Case": [waterpik_case()], "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build(tmp_path, llm)
    calls = [c for c in llm.calls if c["schema"] == "ProfileDraft"]
    names = [re.match(r"PRODUCT: (.+)", c["user"]).group(1) for c in calls]
    assert len(names) == len(set(names))
    assert {c["model"] for c in calls} == {"claude-opus-5-5"}
    urls_call = next(c for c in calls if c["user"].startswith("PRODUCT: FlowURLs™"))
    assert "capture identity at every click" in urls_call["user"]
    assert "printed Flowcodes on its product packaging" not in urls_call["user"]  # not a FlowURLs use
    flowcodes_call = next(c for c in calls if c["user"].startswith("PRODUCT: Flowcodes®"))
    assert "printed Flowcodes on its product packaging" in flowcodes_call["user"]  # case usage chain
    assert "capture identity at every click" not in flowcodes_call["user"]
    # a product with no verified items gets no model call
    assert "GS1 Code Templates" not in names
    by_name = {p.name: p for p in cat.product_profiles}
    assert len(by_name) == 13


def test_profile_is_grounded_in_verified_items(tmp_path):
    flowcodes = ProfileDraft(
        what_it_is="Branded, dynamic QR codes.", capabilities=[ProfileCapability(
            capability="on-pack codes", quote="printed Flowcodes on its product packaging")],
        best_channels=["packaging"], channel_kind="physical", variants=[],
        proof=[ProfileProof(brand="waterpik", result="76% conversion rate"),
               ProfileProof(brand="Waterpik", result="900% growth")])
    llm = RoutingLLM(pages={f"{BASE}/product/flowurls": FLOWURLS_DRAFT},
                     profiles={"FlowURLs™": flowurls_profile(), "Flowcodes®": flowcodes},
                     parse_responses={"Case": [waterpik_case()], "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build(tmp_path, llm)
    p = next(p for p in cat.product_profiles if p.name == "FlowURLs™")
    assert [c.capability for c in p.capabilities] == ["identity capture per click"]
    assert p.capabilities[0].source_url == f"{BASE}/product/flowurls"
    assert p.proof == []  # Waterpik's chain never used FlowURLs; Nonexistent Co is no case
    fc = next(p for p in cat.product_profiles if p.name == "Flowcodes®")
    assert [(x.brand, x.result, x.source_url) for x in fc.proof] == [
        ("Waterpik", "76% conversion rate", STORY)]
    assert fc.capabilities[0].source_url == STORY
    assert fc.source_urls == [STORY]
    assert p.variants == []  # ShopperHub never verified on any page
    assert p.source_urls == [f"{BASE}/product/flowurls"]
    assert p.channel_kind == "digital" and p.best_channels == ["email", "SMS"]
    assert not p.from_docs
    gs1 = next(p for p in cat.product_profiles if p.name == "GS1 Code Templates")
    assert gs1.from_docs and gs1.source_urls == ["docs/flowcode.md"] and gs1.what_it_is
    assert any("Nonexistent Co" in e for e in cat.build_errors)
    # products table picks up the site-grounded description
    prod = next(x for x in cat.products if x["name"] == "FlowURLs™")
    assert prod["what_it_does"] == p.what_it_is


def test_failed_profile_falls_back_to_docs_and_logs(tmp_path):
    llm = RoutingLLM(pages={f"{BASE}/product/flowurls": FLOWURLS_DRAFT})
    cat = build(tmp_path, llm)
    p = next(p for p in cat.product_profiles if p.name == "FlowURLs™")
    assert p.from_docs
    assert any("FlowURLs™" in e and "profile" in e for e in cat.build_errors)


# ------------------------------------------------------------ channel matrix

def test_default_channel_matrix_and_products_for():
    cat = FlowcodeCatalog(built_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
    assert cat.products_for("physical") == ["Flowcodes®", "GS1 Code Templates"]
    assert cat.products_for("digital") == ["FlowURLs™"]
    assert cat.products_for("both") == ["Flowcodes®", "GS1 Code Templates", "FlowURLs™"]
    m = kb.build_channel_matrix([], [])
    layers = {r.layer: r for r in m.rows}
    assert layers["destination"].products[0] == "FlowHubs™"
    assert "FlowID" in layers["identity"].products and "Audience Builder" in layers["identity"].products
    assert "email" in layers["digital"].channels and "podcasts" in layers["digital"].channels
    assert {v.industry: v.variants for v in m.hub_variants}["Sports & Ent"] == ["FanHub"]


def test_channel_matrix_uses_profiles_and_case_usage_chains():
    from flowscout.catalog.knowledge import ProductProfile
    extras = ProductProfile(name="Industry extras", what_it_is="x", channel_kind="physical",
                            best_channels=["seat tags"], source_urls=["u"])
    urls = ProductProfile(name="FlowURLs™", what_it_is="x", channel_kind="digital",
                          best_channels=["creator bios"], source_urls=["u"])
    hubs = ProductProfile(name="FlowHubs™", what_it_is="x", channel_kind="both", source_urls=["u"])
    sms = CaseUsage(touchpoint="SMS blast", channel_kind="digital", flowcode_products=["FlowURLs™"],
                    quote="q")
    case = waterpik_case(usage=[WATERPIK_USAGE.model_copy(update={
        "flowcode_products": ["Flowcodes®", "FlowHubs™"], "flowhub_variant": "ShopperHub"}), sms],
        source_url=STORY)
    m = kb.build_channel_matrix([extras, urls, hubs], [case])
    cat = FlowcodeCatalog(built_at=datetime(2026, 11, 1, tzinfo=timezone.utc), channel_matrix=m)
    assert cat.products_for("physical") == ["Flowcodes®", "GS1 Code Templates", "Industry extras"]
    assert "FlowHubs™" not in cat.products_for("physical")  # layer fixed by docs defaults
    layers = {r.layer: r for r in m.rows}
    assert "creator bios" in layers["digital"].channels
    assert "SMS blast" in layers["digital"].channels
    assert "product packaging" in layers["physical"].channels
    tps = {t.touchpoint: t for t in m.touchpoints}
    assert tps["product packaging"].products == ["Flowcodes®", "FlowHubs™"]
    assert tps["product packaging"].brands == ["Waterpik"]
    assert tps["SMS blast"].channel_kind == "digital"
    assert tps["SMS blast"].source_urls == [STORY]
    variants = {v.industry: v for v in m.hub_variants}
    assert variants["Retail & CPG"].variants == ["ShopperHub"]
    assert STORY in variants["Retail & CPG"].source_urls


def test_catalog_with_matrix_roundtrips(tmp_path):
    from flowscout.catalog.build import load_catalog, save_catalog
    from flowscout.storage import connect
    m = kb.build_channel_matrix([], [waterpik_case(source_url=STORY)])
    cat = FlowcodeCatalog(built_at=datetime(2026, 11, 1, tzinfo=timezone.utc), channel_matrix=m,
                          cases=[waterpik_case()],
                          pages=[PageKnowledge(url="u", page_type="blog", summary="s")])
    conn = connect(tmp_path / "t.db")
    save_catalog(cat, tmp_path / "c.json", conn)
    conn.close()
    assert load_catalog(tmp_path / "c.json") == cat


def test_build_stores_matrix_from_cases(tmp_path):
    llm = RoutingLLM(parse_responses={"Case": [waterpik_case()], "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build(tmp_path, llm)
    assert cat.channel_matrix is not None
    assert "product packaging" in {t.touchpoint for t in cat.channel_matrix.touchpoints}


def test_refusal_when_pages_regress():
    when = datetime(2026, 11, 1, tzinfo=timezone.utc)
    pages = [PageKnowledge(url=f"u{i}", page_type="blog", summary="s") for i in range(10)]
    old = FlowcodeCatalog(built_at=when, cases=[waterpik_case()], pages=pages)
    new = FlowcodeCatalog(built_at=when, cases=[waterpik_case()], pages=pages[:4])
    assert "pages" in refusal_reason(old, new)
    assert refusal_reason(old, new.model_copy(update={"pages": pages[:5]})) is None


# ----------------------------------------------------------- cost controls

def test_profile_input_capped_and_ranked_cases_first_blog_last():
    big = "x" * 900
    def page(url, kind):
        return PageKnowledge(url=url, page_type=kind, summary="s", products=["FlowURLs™"],
                             capabilities=[PageCapability(product="FlowURLs™", capability=f"c{i}",
                                                          quote=f"{big} {url} {i}") for i in range(20)])
    pages = [page(f"{BASE}/blog/b", "blog"), page(f"{BASE}/industry/i", "industry"),
             page(f"{BASE}/product/flowurls", "product")]
    usage = CaseUsage(touchpoint="email", channel_kind="digital", flowcode_products=["FlowURLs™"],
                      quote=big)
    cases = [waterpik_case(usage=[usage], source_url=STORY)]
    errors: list[str] = []
    inputs = kb._product_inputs("FlowURLs™", pages, cases, errors)
    import json as _json
    assert len(_json.dumps(inputs, ensure_ascii=False)) <= kb.PROFILE_INPUT_CHARS == 40000
    assert inputs["cases"][0]["brand"] == "Waterpik"
    urls = [c["url"] for c in inputs["capabilities"]]
    assert urls[0] == f"{BASE}/product/flowurls"
    assert f"{BASE}/industry/i" in urls
    assert f"{BASE}/blog/b" not in urls
    assert any("FlowURLs™" in e and "capped" in e for e in errors)


class CostlyLLM(RoutingLLM):
    """Every parse costs $1."""

    def parse(self, **kw):
        out = super().parse(**kw)
        self.budget.cost_usd += 1.0
        return out


def test_max_cost_stops_calls_and_marks_partial(tmp_path):
    pages = {u: empty_page() for u in discover_site(make_client())}
    llm = CostlyLLM(pages=pages, parse_responses={"Case": [waterpik_case()],
                                                  "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build_catalog(llm, PageCache(tmp_path / "c"), make_client(), max_cost=3.0)
    # workers may have a few calls in flight when the cap trips, never the whole crawl
    assert len(llm.calls) < len(pages)
    assert cat.build_stats["partial"] == 1 and cat.build_stats["skipped_calls"] > 0
    assert any("partial" in e and "$3.00" in e for e in cat.build_errors)
    old = FlowcodeCatalog(built_at=cat.built_at, cases=[waterpik_case()])
    assert "partial" in refusal_reason(old, cat.model_copy(update={"cases": [waterpik_case()]}))


def test_page_and_case_extractions_cached_by_url_and_text(tmp_path):
    def run(client):
        llm = RoutingLLM(pages={u: empty_page() for u in discover_site(make_client())},
                         parse_responses={"Case": [waterpik_case()], "PlaysDraft": [PlaysDraft(plays=[])]})
        build_catalog(llm, PageCache(tmp_path / "c"), client)
        return [c for c in llm.calls if c["schema"] in ("PageDraft", "Case")]

    first = run(make_client())
    assert first
    assert run(make_client()) == []  # unchanged pages: no model calls
    # page text changes -> that page alone is extracted again (fresh page cache dir simulates refetch)
    from flowscout.catalog.knowledge import ExtractionCache
    ec = ExtractionCache(tmp_path / "c")
    assert ec.get("PageDraft", "u", "text", PageDraft) is None
    ec.put("PageDraft", "u", "text", empty_page(summary="cached"))
    assert ec.get("PageDraft", "u", "text", PageDraft).summary == "cached"
    assert ec.get("PageDraft", "u", "other text", PageDraft) is None


def test_page_type_help_center():
    assert kb.page_type("https://help.flowcode.com/enterprise/en/articles/123-x") == "help"
    assert kb.page_type("https://help.flowcode.com/en/collections/1-analytics") == "help"
    assert kb.page_type("https://www.flowcode.com/blog/x") == "blog"


def test_product_inputs_rank_help_between_product_and_industry():
    def pk(ptype):
        return PageKnowledge(url=f"u/{ptype}", page_type=ptype, products=["FlowURLs™"], summary=ptype)
    pages = [pk("blog"), pk("other"), pk("industry"), pk("help"), pk("product")]
    inputs = kb._product_inputs("FlowURLs™", pages, [])
    assert [i["summary"] for i in inputs["page_summaries"]] == [
        "product", "help", "industry", "other", "blog"]


def test_extraction_cache_misses_when_prompt_changes(tmp_path):
    from flowscout.catalog.knowledge import ExtractionCache
    ec = ExtractionCache(tmp_path)
    calls = []

    def call():
        calls.append(1)
        return empty_page(summary="x")

    kb.cached_parse(None, ec, "u", "t", PageDraft, call, "prompt A")
    kb.cached_parse(None, ec, "u", "t", PageDraft, call, "prompt A")
    assert len(calls) == 1
    kb.cached_parse(None, ec, "u", "t", PageDraft, call, "prompt B")
    assert len(calls) == 2


# ------------------------------------------------- product synonyms and FlowHub variants (review fix 1)

def test_product_synonyms_map_to_canonical_products_and_platform_analytics_is_ignored():
    from flowscout.catalog.build import _product_aliases
    aliases = _product_aliases()
    errors: list[str] = []
    got = kb.canonical_products(["Flowpage", "Flowpages", "Flowtag", "Data Properties", "Seat Tags",
                                 "Flowlytics", "Analytics", "Custom Dashboards", "MagicLink"],
                                aliases, "u", errors)
    assert got == ["FlowHubs™", "Flowcodes®", "FlowID", "Industry extras"]
    assert errors == ["u: dropped unknown Flowcode product 'MagicLink'"]  # ignored names are not logged


def test_synonyms_applied_after_extraction_so_cached_prompts_do_not_change():
    from flowscout.catalog.build import _product_aliases
    aliases = _product_aliases()
    assert not {"flowpage", "flowpages", "flowtag", "dataproperties", "seattags"} & set(aliases)
    assert "Flowpage" not in kb.PAGE_SYSTEM.format(products=", ".join(aliases.values()))


def test_docs_document_every_synonym():
    docs = (Path(__file__).resolve().parent.parent / "docs" / "flowcode.md").read_text(encoding="utf-8")
    line = next(x for x in docs.splitlines() if x.startswith("Also called"))
    for name, product in kb.PRODUCT_SYNONYMS.items():
        assert f"{name} → {product}" in line
    for name in kb.NOT_PRODUCTS:
        assert name in line


def test_page_mentioning_flowpages_feeds_the_flowhubs_profile():
    from flowscout.cache import CachedPage
    from flowscout.catalog.build import _product_aliases
    text = "Flowpages are mobile landing pages. Build Flowpages for every event."
    draft = empty_page(products=["Flowpages"], capabilities=[PageCapability(
        product="Flowpages", capability="mobile landing pages", quote="Flowpages are mobile landing pages")])
    llm = FakeLLM({"PageDraft": [draft]})
    page = CachedPage(url=f"{BASE}/blog/x", status=200, text=text, fetched_at=datetime.now(timezone.utc))
    errors: list[str] = []
    pk = kb.extract_page(llm, f"{BASE}/blog/x", page, _product_aliases(), errors)
    assert pk.products == ["FlowHubs™"] and pk.capabilities[0].product == "FlowHubs™"
    inputs = kb._product_inputs("FlowHubs™", [pk], [])
    assert inputs["capabilities"][0]["quote"] == "Flowpages are mobile landing pages"
    assert not any("Flowpages" in e for e in errors)


def test_hub_variant_names():
    for good in ("ShopperHub", "FanHub", "MedHub", "CampusHub"):
        assert kb.is_hub_variant(good)
    for bad in ("Flowtag", "Hub Builder", "Internal FlowHub", "External FlowHub", "FlowHub", "FlowHubs"):
        assert not kb.is_hub_variant(bad)


def test_profile_keeps_hub_variants_and_moves_features_out():
    hubs = ProfileDraft(what_it_is="Mobile hubs.", channel_kind="both",
                        variants=["ShopperHub", "Hub Builder", "Internal FlowHub", "Flowtag"])
    inputs = {"capabilities": [], "use_cases": [], "results": [], "page_summaries": [], "cases": [],
              "flowhub_variants": ["ShopperHub", "Hub Builder", "Internal FlowHub", "Flowtag"]}
    p = kb.validate_profile("FlowHubs™", hubs, inputs, [])
    assert p.variants == ["ShopperHub"]
    assert p.features == ["Hub Builder", "Internal FlowHub"]  # FlowHub features, not variants
    codes = kb.validate_profile("Flowcodes®", hubs.model_copy(update={"variants": ["Flowtag"]}), inputs, [])
    assert codes.variants == [] and codes.features == ["Flowtag"]  # a Flowcodes® form factor


def test_docs_industry_variant_always_wins_in_matrix():
    def case_usage(v):
        return CaseUsage(touchpoint="arena", channel_kind="physical", flowcode_products=["Flowcodes®"],
                         flowhub_variant=v, quote="q")
    cases = [Case(brand="Bucks", industry="Sports & Ent", source_url="https://x/bucks",
                  usage=[case_usage("Hub Builder"), case_usage("FanHub")]),
             Case(brand="Health", industry="Healthcare", source_url="https://x/h",
                  usage=[case_usage("Internal FlowHub"), case_usage("External FlowHub")]),
             Case(brand="Telco", industry="Tech & Telco", source_url="https://x/t",
                  usage=[case_usage("Flowtag"), case_usage("TelcoHub")])]
    m = kb.build_channel_matrix([], cases)
    hubs = {h.industry: h for h in m.hub_variants}
    assert hubs["Sports & Ent"].variants == ["FanHub"] and "https://x/bucks" in hubs["Sports & Ent"].source_urls
    assert hubs["Healthcare"].variants == ["MedHub"]
    assert hubs["Tech & Telco"].variants == ["TelcoHub"]  # no docs mapping: an <X>Hub case variant
    tp = {t.touchpoint: t for t in m.touchpoints}["arena"]
    assert "Flowtag" not in tp.variants and "Hub Builder" not in tp.variants
