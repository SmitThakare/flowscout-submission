import pytest
from fastapi.testclient import TestClient

from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.segments import load_active_segment
from flowscout.storage import connect, save_run
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_storage import make_run


@pytest.fixture
def client(tmp_path):
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"),
                catalog=None, segment=load_active_segment())
    save_run(conn, make_run(company="Navimow"))
    with TestClient(create_app(deps)) as c:
        yield c
    conn.close()


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_runs_page_lists_saved_run(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Navimow" in r.text


def _home_client(tmp_path, run):
    conn = connect(tmp_path / "h.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "hc"),
                catalog=None, segment=load_active_segment())
    save_run(conn, run)
    return TestClient(create_app(deps)), conn


def test_home_card_shows_brand_image_and_three_stats(tmp_path):
    from flowscout.models import BrandAssets, RosterPerson

    people = [RosterPerson(name="Ryan Kong", title="GM Europe", provider="public", confidence="verified"),
              RosterPerson(name="Freya Z***", title="Digital Marketing Manager", provider="apollo",
                           confidence="likely")]
    run = make_run(company="Segway Navimow").model_copy(update={
        "brand": BrandAssets(image_url="https://navimow.example/hero.jpg"), "roster": people})
    c, conn = _home_client(tmp_path, run)
    with c:
        html = c.get("/").text
    conn.close()
    assert 'src="https://navimow.example/hero.jpg"' in html
    assert '<ul class="account-stats">' in html
    assert "0 ideas" in html and "<li>2 people</li>" in html and "confirmed" not in html.split("account-stats")[1][:300]
    assert "est. FlowIDs/mo" in html


def test_home_card_without_brand_has_no_image(client):
    html = client.get("/").text
    assert 'class="account-hero"' not in html


def test_home_has_no_research_helper_line(client):
    assert "every fact linked to its source" not in client.get("/").text


def test_catalog_page_empty(client):
    r = client.get("/catalog")
    assert r.status_code == 200
    assert "No catalog built yet" in r.text


def test_catalog_page_groups_cases_by_industry(tmp_path):
    from datetime import datetime, timezone

    from flowscout.catalog.build import Case, FlowcodeCatalog

    cat = FlowcodeCatalog(built_at=datetime(2026, 11, 1, tzinfo=timezone.utc), cases=[
        Case(brand="Waterpik", industry="Retail & CPG", results=["76% conversion"],
             source_url="https://www.flowcode.com/case-study/waterpik"),
        Case(brand="CLEAR", industry="Travel", source_url="https://www.flowcode.com/case-study/clear")])
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=cat,
                segment=load_active_segment())
    with TestClient(create_app(deps)) as c:
        text = c.get("/catalog").text
    conn.close()
    assert "Retail &amp; CPG (1)" in text and "Travel (1)" in text
    assert "Waterpik" in text and "76% conversion" in text


def test_catalog_page_shows_profiles_matrix_and_usage_chains(tmp_path):
    from datetime import datetime, timezone

    from flowscout.catalog.build import Case, FlowcodeCatalog
    from flowscout.catalog.knowledge import (
        CaseUsage, PageKnowledge, ProductCapability, ProductProfile, Proof, build_channel_matrix)

    story = "https://www.flowcode.com/case-study/waterpik"
    usage = CaseUsage(touchpoint="product packaging", channel_kind="physical",
                      flowcode_products=["Flowcodes®", "FlowHubs™"], flowhub_variant="ShopperHub",
                      journey_steps=["scanned the Flowcode on the package"],
                      data_captured=["join the brand's email list"], results=["76% conversion rate"],
                      quote="printed Flowcodes on its product packaging")
    case = Case(brand="Waterpik", industry="Retail & CPG", usage=[usage], source_url=story)
    hubs = ProductProfile(
        name="FlowHubs™", what_it_is="Personalized mobile experience routers.",
        capabilities=[ProductCapability(capability="branded hub", quote="a branded FlowHub",
                                        source_url=story)],
        best_channels=["packaging"], channel_kind="both", variants=["ShopperHub"],
        proof=[Proof(brand="Waterpik", result="76% conversion rate", source_url=story)],
        source_urls=[story])
    gs1 = ProductProfile(name="GS1 Code Templates", what_it_is="GS1 Digital Link codes.",
                         source_urls=["docs/flowcode.md"], from_docs=True)
    cat = FlowcodeCatalog(
        built_at=datetime(2026, 11, 1, tzinfo=timezone.utc), cases=[case],
        product_profiles=[hubs, gs1], channel_matrix=build_channel_matrix([hubs], [case]),
        pages=[PageKnowledge(url="https://www.flowcode.com/blog/x", page_type="blog", summary="s")])
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=cat,
                segment=load_active_segment())
    with TestClient(create_app(deps)) as c:
        text = c.get("/catalog").text
    conn.close()
    assert "Product profiles" in text and "Personalized mobile experience routers." in text
    assert "ShopperHub" in text
    assert f'<a href="{story}">Waterpik</a>: 76% conversion rate' in text
    assert "docs/flowcode.md only" in text  # GS1 profile is flagged as not site-grounded
    assert "Channel matrix" in text and "FlowURLs™" in text and "physical" in text
    assert "product packaging" in text
    assert "scanned the Flowcode on the package" in text and "join the brand&#39;s email list" in text
    assert "1 pages" in text and "blog 1" in text
    assert "(model label)" in text  # usage labels not verified on the page
    assert "FanHub (default, unverified)" in text  # docs-inferred variant, no case source
    assert "ShopperHub (default, unverified)" not in text  # verified by the Waterpik chain


def test_home_search_button_says_search(client):
    html = client.get("/").text
    assert ">Search</button>" in html and "Replay saved research" not in html


def test_nav_links_segment_and_watch(client):
    """Owner, Nov 30: the scale and always-on pages are reachable from every page."""
    html = client.get("/").text
    nav = html.split("<nav>", 1)[1].split("</nav>", 1)[0]
    assert 'href="/segment"' in nav and 'href="/watch"' in nav
