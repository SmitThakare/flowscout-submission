import json
from datetime import datetime, timezone
from pathlib import Path

import httpx

from flowscout.cache import PageCache
from flowscout.catalog.build import (
    Case, FlowcodeCatalog, Play, PlaysDraft, build_catalog, diff_catalog, discover_urls,
    load_catalog, save_catalog)
from flowscout.models import Precedent
from flowscout.segments import load_active_segment
from flowscout.storage import connect
from tests.fakes import FakeLLM

FIXTURE = Path(__file__).parent / "fixtures" / "pages" / "flowcode_story_waterpik.html"
BASE = "https://www.flowcode.com"
STORY = f"{BASE}/case-study/waterpik"

SITEMAP = f"""<?xml version="1.0"?><urlset>
<url><loc>{BASE}/product/flowcodes</loc></url>
<url><loc>{BASE}/industry/retail-cpg</loc></url>
<url><loc>{STORY}</loc></url>
<url><loc>{BASE}/feature-release</loc></url>
<url><loc>{BASE}/blog/ignored</loc></url>
</urlset>"""


def make_client(sitemap: str | None = SITEMAP, extra: dict | None = None) -> httpx.Client:
    pages = {
        f"{BASE}/product/flowcodes": "<html><body><article><h1>Flowcodes</h1><p>Branded, dynamic QR codes that stay editable after printing.</p></article></body></html>",
        f"{BASE}/industry/retail-cpg": "<html><body><p>Retail and CPG brands use Flowcodes on packaging.</p></body></html>",
        STORY: FIXTURE.read_text(encoding="utf-8"),
        f"{BASE}/feature-release": "<html><body><h1>Feature Release Log</h1><p>GS1 Code Templates shipped.</p></body></html>",
        **(extra or {}),
    }

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url == f"{BASE}/sitemap.xml":
            return httpx.Response(200, text=sitemap) if sitemap is not None else httpx.Response(404)
        if url in pages:
            return httpx.Response(200, text=pages[url])
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def waterpik_case(**kw) -> Case:
    base = dict(brand="Waterpik", industry="Retail & CPG", touchpoints=["packaging"],
                journey_steps=["scan code on box", "register product"],
                flowcode_products=["Flowcodes®", "FlowHubs™"],
                results=["5x the original goal", "76% conversion rate"],
                quotes=["We exceeded our original goal"])
    base.update(kw)
    return Case(**base)


def play(**kw) -> Play:
    base = dict(id="pack-reg", name="Packaging registration", touchpoints=["packaging"],
                lifecycle_stages=["own"], flowcode_products=["Flowcodes®"],
                precedent=Precedent(brand="Waterpik", industry="Retail & CPG",
                                    result="76% conversion rate", source_url="https://x"),
                industries_proven=["Retail & CPG"])
    base.update(kw)
    return Play(**base)


def catalog(**kw) -> FlowcodeCatalog:
    base = dict(built_at=datetime(2026, 11, 1, tzinfo=timezone.utc), products=[], cases=[],
                plays=[], releases=[], terms=[])
    base.update(kw)
    return FlowcodeCatalog(**base)


def test_play_type_mapping():
    seg = load_active_segment()
    assert catalog().play_type(play(industries_proven=["Tech & Telco"]), seg) == "adjacent"
    assert catalog().play_type(play(industries_proven=[seg.name]), seg) == "proven"
    assert catalog().play_type(play(industries_proven=[]), seg) == "new"


def build(tmp_path, llm, client=None):
    return build_catalog(llm, PageCache(tmp_path / "c"), client or make_client())


def test_discover_urls_from_sitemap():
    found = discover_urls(make_client())
    assert found["product"] == [f"{BASE}/product/flowcodes"]
    assert found["industry"] == [f"{BASE}/industry/retail-cpg"]
    assert found["customer_story"] == [STORY]
    assert found["feature_release"] == [f"{BASE}/feature-release"]


def test_discover_urls_falls_back_to_seed_pages():
    extra = {
        f"{BASE}/customer-stories": '<a href="/case-study/waterpik">w</a>'
                                    '<a href="/case-study/lunchables#x">l</a>'
                                    '<a href="/blog/no">b</a>'
                                    '<a href="https://other.com/case-study/z">z</a>',
        f"{BASE}/product": '<a href="https://www.flowcode.com/product/flowurls">u</a>',
    }
    found = discover_urls(make_client(sitemap=None, extra=extra))
    assert found["customer_story"] == [STORY, f"{BASE}/case-study/lunchables"]
    assert f"{BASE}/product/flowurls" in found["product"]


def test_discover_urls_customer_stories_only_under_case_study():
    sitemap = (f"<urlset><url><loc>{BASE}/case-study/x</loc></url>"
               f"<url><loc>{BASE}/case-study/y</loc></url>"
               f"<url><loc>{BASE}/case-study/</loc></url>"
               f"<url><loc>{BASE}/case-study/x</loc></url>"
               f"<url><loc>{BASE}/blog/case-study-z</loc></url></urlset>")
    found = discover_urls(make_client(sitemap))
    assert found["customer_story"] == [f"{BASE}/case-study/x", f"{BASE}/case-study/y"]


def test_discover_urls_fallback_reads_customer_stories_index():
    extra = {f"{BASE}/customer-stories": '<a href="/case-study/a">a</a>'
                                         '<a href="/blog/case-study-b">b</a>'}
    found = discover_urls(make_client(sitemap=None, extra=extra))
    assert found["customer_story"] == [f"{BASE}/case-study/a"]


def test_case_extraction_keeps_source_url(tmp_path):
    llm = FakeLLM({"Case": [waterpik_case(source_url="https://evil.example/made-up")],
                   "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build(tmp_path, llm)
    assert [c.source_url for c in cat.cases] == [STORY]
    assert cat.cases[0].brand == "Waterpik"
    assert [c["model"] for c in llm.calls if c["schema"] == "Case"] == ["claude-haiku-5-5"]
    assert any(p["name"] for p in cat.products)


def test_case_results_must_appear_in_page(tmp_path):
    llm = FakeLLM({"Case": [waterpik_case(
        results=["76% conversion rate", "10x revenue lift"],
        quotes=["We exceeded our original goal", "A quote the page never said"])],
        "PlaysDraft": [PlaysDraft(plays=[])]})
    case = build(tmp_path, llm).cases[0]
    assert case.results == ["76% conversion rate"]
    assert case.quotes == ["We exceeded our original goal"]


def test_plays_must_cite_real_cases(tmp_path):
    ghost = play(id="ghost", precedent=Precedent(brand="Nonexistent", industry="Travel",
                                                 result="9x", source_url="https://made.up"),
                 industries_proven=["Travel", "Retail & CPG"])
    real = play(precedent=Precedent(brand="waterpik", industry="Wrong",
                                    result="76% conversion rate", source_url="https://made.up"))
    llm = FakeLLM({"Case": [waterpik_case()], "PlaysDraft": [PlaysDraft(plays=[real, ghost])]})
    cat = build(tmp_path, llm)
    by_id = {p.id: p for p in cat.plays}
    assert by_id["pack-reg"].precedent.industry == "Retail & CPG"
    assert by_id["pack-reg"].precedent.source_url == STORY
    assert by_id["ghost"].precedent is None
    assert by_id["ghost"].industries_proven == ["Retail & CPG"]  # Travel has no case
    assert [c["model"] for c in llm.calls if c["schema"] == "PlaysDraft"] == ["claude-opus-5-5"]


def test_failed_story_page_is_listed_in_build_errors(tmp_path):
    sitemap = SITEMAP.replace(
        "</urlset>", f"<url><loc>{BASE}/case-study/gone</loc></url></urlset>")
    llm = FakeLLM({"Case": [waterpik_case()], "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build(tmp_path, llm, make_client(sitemap))
    assert [c.brand for c in cat.cases] == ["Waterpik"]
    assert any("case-study/gone" in e for e in cat.build_errors)


def test_failed_product_pages_fall_back_to_docs(tmp_path):
    sitemap = f"<urlset><url><loc>{BASE}/product/flowcodes</loc></url></urlset>"
    client = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, text=sitemap) if str(r.url).endswith("sitemap.xml")
        else httpx.Response(404)))
    cat = build(tmp_path, FakeLLM(), client)
    assert "FlowURLs™" in [p["name"] for p in cat.products]
    assert "connections" in cat.terms
    assert cat.build_errors


def test_diff_catalog_reports_new_release():
    old = catalog(cases=[waterpik_case()],
                  releases=[{"date": None, "title": "A", "source_url": "u"}])
    new = catalog(cases=[waterpik_case(), waterpik_case(brand="Welch's")],
                  releases=[{"date": None, "title": "A", "source_url": "u"},
                            {"date": None, "title": "GS1 Code Templates", "source_url": "u2"}],
                  plays=[play()])
    d = diff_catalog(old, new)
    assert [r["title"] for r in d["new_releases"]] == ["GS1 Code Templates"]
    assert d["new_cases"] == ["Welch's"]
    assert d["new_plays"] == ["pack-reg"]


def test_save_and_load_roundtrip(tmp_path):
    conn = connect(tmp_path / "t.db")
    cat = catalog(cases=[waterpik_case()], build_errors=["x"])
    path = tmp_path / "sub" / "cat.json"
    save_catalog(cat, path, conn)
    assert load_catalog(path) == cat
    assert json.loads(path.read_text())["cases"][0]["brand"] == "Waterpik"
    row = conn.execute("SELECT catalog_json FROM catalog_versions").fetchone()
    assert FlowcodeCatalog.model_validate_json(row["catalog_json"]) == cat
    conn.close()


RELEASE_LOG = """<html><body><h1>Feature Release Log</h1>
<p>GS1 Code Templates (Nov 3, 2026): create GS1 Digital Link codes.</p>
<p>Shopify Revenue Pixel (Oct 12, 2026): attribute purchases to touchpoints.</p>
<p>Custom Dashboards (Sep 1, 2026): build your own views.</p></body></html>"""


def test_releases_extracted_per_entry_and_hallucinations_dropped(tmp_path):
    from datetime import date

    from flowscout.catalog.build import ReleaseEntry, ReleasesDraft
    entries = [ReleaseEntry(title="GS1 Code Templates", date=date(2026, 11, 3)),
               ReleaseEntry(title="Shopify Revenue Pixel", date=date(2026, 10, 12)),
               ReleaseEntry(title="Custom Dashboards"),
               ReleaseEntry(title="Quantum Teleport QR", date=date(2026, 1, 1))]
    llm = FakeLLM({"Case": [waterpik_case()], "PlaysDraft": [PlaysDraft(plays=[])],
                   "ReleasesDraft": [ReleasesDraft(releases=entries)]})
    client = make_client(extra={f"{BASE}/feature-release": RELEASE_LOG})
    cat = build(tmp_path, llm, client)
    assert not [e for e in cat.build_errors if "release extraction" in e], cat.build_errors
    assert [r["title"] for r in cat.releases] == [
        "GS1 Code Templates", "Shopify Revenue Pixel", "Custom Dashboards"]
    assert cat.releases[0] == {"date": "2026-11-03", "title": "GS1 Code Templates",
                               "source_url": f"{BASE}/feature-release"}
    assert cat.releases[2]["date"] is None
    assert [c["model"] for c in llm.calls if c["schema"] == "ReleasesDraft"] == ["claude-haiku-5-5"]


def test_product_names_are_canonical_and_enriched(tmp_path):
    llm = FakeLLM({"Case": [waterpik_case()], "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build(tmp_path, llm)
    by_name = {p["name"]: p for p in cat.products}
    assert "Flowcodes®" in by_name and "Flowcodes" not in by_name
    assert by_name["Flowcodes®"]["source_url"] == f"{BASE}/product/flowcodes"
    assert "editable after printing" in by_name["Flowcodes®"]["what_it_does"]
    assert by_name["FlowURLs™"]["source_url"] == "docs/flowcode.md"


def test_unknown_products_are_dropped_and_logged(tmp_path):
    case = waterpik_case(flowcode_products=["flowhubs", "MagicCode", "Flowcodes®"])
    bad_play = play(flowcode_products=["FlowURLs", "MagicCode"])
    llm = FakeLLM({"Case": [case], "PlaysDraft": [PlaysDraft(plays=[bad_play])]})
    cat = build(tmp_path, llm)
    assert cat.cases[0].flowcode_products == ["FlowHubs™", "Flowcodes®"]
    assert cat.plays[0].flowcode_products == ["FlowURLs™"]
    assert sum("MagicCode" in e for e in cat.build_errors) == 2


def test_industry_is_normalized_to_docs_list(tmp_path):
    llm = FakeLLM({"Case": [waterpik_case(industry="Retail and CPG")],
                   "PlaysDraft": [PlaysDraft(plays=[])]})
    assert build(tmp_path, llm).cases[0].industry == "Retail & CPG"
    llm = FakeLLM({"Case": [waterpik_case(industry="Sports & Entertainment")],
                   "PlaysDraft": [PlaysDraft(plays=[])]})
    assert build(tmp_path / "b", llm).cases[0].industry == "Sports & Ent"
    llm = FakeLLM({"Case": [waterpik_case(industry="Space Mining")],
                   "PlaysDraft": [PlaysDraft(plays=[])]})
    cat = build(tmp_path / "c", llm)
    assert cat.cases[0].industry == "Space Mining"
    assert any("Space Mining" in e for e in cat.build_errors)


def test_refusal_reason():
    from flowscout.catalog.build import refusal_reason
    old = catalog(cases=[waterpik_case(brand=b) for b in "ABCD"])
    assert refusal_reason(old, catalog()) == "new catalog has 0 cases"
    assert "fewer than half" in refusal_reason(old, catalog(cases=[waterpik_case()]))
    assert refusal_reason(old, catalog(cases=[waterpik_case(brand=b) for b in "AB"])) is None
    assert refusal_reason(None, catalog(cases=[waterpik_case()])) is None


def _help_client(down: str | None = None) -> httpx.Client:
    h = "https://help.flowcode.com"
    pages = {
        f"{h}/en/": f'<a href="/en/collections/1-create-edit-codes">c</a><a href="{h}/en/collections/1-create-edit-codes">dup</a><a href="/en/articles/9-stray">s</a>',
        f"{h}/enterprise/en/": '<a href="/enterprise/en/collections/2-build-flows-hubs">c</a><a href="https://example.com/en/collections/3-x">off</a>',
        f"{h}/en/collections/1-create-edit-codes": '<a href="/en/articles/10-make-a-code">a</a><a href="/en/articles/11-edit-a-code">b</a>',
        f"{h}/enterprise/en/collections/2-build-flows-hubs": '<a href="/enterprise/en/articles/20-build-hub">a</a><a href="/en/articles/10-make-a-code">dup</a>',
    }

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url == down:
            return httpx.Response(500)
        return httpx.Response(200, text=pages[url]) if url in pages else httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_discover_help_home_to_collections_to_articles():
    from flowscout.catalog.build import discover_help
    h = "https://help.flowcode.com"
    assert discover_help(_help_client()) == [
        f"{h}/en/articles/10-make-a-code", f"{h}/en/articles/11-edit-a-code",
        f"{h}/enterprise/en/articles/20-build-hub"]


def test_discover_help_records_failures_and_caps(monkeypatch):
    from flowscout.catalog import build as cb
    errors: list[str] = []
    out = cb.discover_help(_help_client(down="https://help.flowcode.com/enterprise/en/"), errors)
    assert len(out) == 2 and errors == ["https://help.flowcode.com/enterprise/en/: help center page not fetched"]
    monkeypatch.setattr(cb, "MAX_HELP_ARTICLES", 1)
    assert len(cb.discover_help(_help_client())) == 1


def test_discover_site_merges_help_articles():
    from flowscout.catalog.build import discover_site
    help_client = _help_client()
    main = make_client()

    def handler(req: httpx.Request) -> httpx.Response:
        c = help_client if req.url.host == "help.flowcode.com" else main
        return c.get(str(req.url))

    site = discover_site(httpx.Client(transport=httpx.MockTransport(handler)))
    assert "https://help.flowcode.com/enterprise/en/articles/20-build-hub" in site
    assert f"{BASE}/product/flowcodes" in site
