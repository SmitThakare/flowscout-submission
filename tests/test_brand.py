"""Brand header (logo + brand image), "At a glance" card and their videos, for any company."""
from datetime import date
from types import SimpleNamespace

from flowscout.models import BrandAssets, GlanceLine, Video
from flowscout.nodes import free_sources as fs
from flowscout.nodes.glance import Glance, GlanceDraft, glance
from tests.fakes import FakeLLM
from tests.nodes.test_free_sources import CO, TODAY, WEB, FakeWeb
from tests.test_account_page import account_run, page

HOME_WITH_BRAND = WEB["https://navimow.com"].replace(
    "</head>", '<meta property="og:image" content="http://navimow.com/cdn/hero.jpg"></head>').replace(
    "<body>", '<body><img src="//navimow.com/cdn/logo.svg?width=108" itemprop="logo" class="logo">')


def test_free_sources_read_the_brand_assets_from_the_company_site(monkeypatch):
    monkeypatch.setattr(fs, "_fetch_raw", FakeWeb({**WEB, "https://navimow.com": HOME_WITH_BRAND}))
    out = fs.free_sources({"company": CO, "signals": [], "errors": []}, deps=SimpleNamespace(offline=False),
                          today=TODAY)
    brand = out["brand"]
    assert brand.image_url == "https://navimow.com/cdn/hero.jpg"  # http upgraded to https
    assert brand.logo_url == "https://navimow.com/cdn/logo.svg?width=108"  # protocol-relative made absolute
    [video] = brand.videos  # the 2024 video is older than 12 months
    assert video.id == "abc" and video.date == date(2026, 9, 6) and "IFA Berlin" in video.title


def test_a_site_without_an_image_or_logo_gives_no_brand_assets(monkeypatch):
    monkeypatch.setattr(fs, "_fetch_raw", FakeWeb({"https://navimow.com": "<html><body>hi</body></html>"}))
    out = fs.free_sources({"company": CO, "signals": [], "errors": []}, deps=SimpleNamespace(offline=False),
                          today=TODAY)
    assert out.get("brand") is None


def _glance_state():
    run = account_run()
    return {"company": run.company, "signals": run.signals, "partners": run.partners, "campaigns": run.campaigns,
            "errors": []}


def test_glance_keeps_only_known_labels_backed_by_known_signals():
    draft = Glance(lines=[
        GlanceDraft(label="What they sell", text="Robot mowers.", signal_ids=["retail-0"]),
        GlanceDraft(label="Size", text="Huge.", signal_ids=["nope"]),            # unknown source: dropped
        GlanceDraft(label="Mood", text="Happy.", signal_ids=["retail-0"]),       # unknown label: dropped
        GlanceDraft(label="Why Flowcode", text="Retail hides the shopper.", signal_ids=["retail-0", "x"])])
    llm = FakeLLM(parse_responses={"Glance": [draft]})
    out = glance(_glance_state(), deps=SimpleNamespace(llm=llm))
    assert [(g.label, g.signal_ids) for g in out["glance"]] == [("What they sell", ["retail-0"]),
                                                               ("Why Flowcode", ["retail-0"])]
    assert llm.calls[0]["model"] == "claude-haiku-5-5"  # cheap model: about a cent per company


def test_glance_without_signals_makes_no_model_call():
    llm = FakeLLM()
    assert glance({"company": CO, "signals": [], "errors": []}, deps=SimpleNamespace(llm=llm)) == {}
    assert llm.calls == []


def branded_run():
    run = account_run()
    run.brand = BrandAssets(logo_url="https://navimow.com/cdn/logo.svg", image_url="https://navimow.com/cdn/hero.jpg",
                            videos=[Video(id="abc", title="H5 Pro at IFA Berlin 2026",
                                          url="https://www.youtube.com/watch?v=abc", date=date(2026, 9, 6))])
    run.glance = [GlanceLine(label="What they sell", text="Wire-free robot mowers.", signal_ids=["retail-0"]),
                  GlanceLine(label="Why Flowcode", text="Retail hides the shopper.", signal_ids=["retail-0"])]
    return run


SIZE_WITH_PARTNER = ("Subsidiary of Ninebot Limited; company claim of 1 million units in cumulative mass production. "
                     "Orgill distributes to over 13,000 retail locations.")


def test_size_line_keeps_only_the_companys_own_numbers():
    from flowscout.models import Partner
    from flowscout.nodes.glance import SYSTEM, own_size
    partners = [Partner(name="Orgill", role="dealer", what_they_did="distributes", signal_ids=[])]
    assert own_size(SIZE_WITH_PARTNER, partners) == ("Subsidiary of Ninebot Limited; company claim of 1 million "
                                                     "units in cumulative mass production.")
    assert own_size("Orgill distributes to over 13,000 retail locations.", partners) == ""
    assert "partner" in SYSTEM.lower() and "own" in SYSTEM.lower()


def test_glance_node_drops_partner_numbers_from_the_size_line():
    from flowscout.models import Partner
    draft = Glance(lines=[GlanceDraft(label="Size", text=SIZE_WITH_PARTNER, signal_ids=["retail-0"])])
    state = _glance_state()
    state["partners"] = [Partner(name="Orgill", role="dealer", what_they_did="distributes", signal_ids=[])]
    out = glance(state, deps=SimpleNamespace(llm=FakeLLM(parse_responses={"Glance": [draft]})))
    assert "13,000" not in out["glance"][0].text and "Orgill" not in out["glance"][0].text


def test_a_saved_run_with_partner_numbers_in_size_renders_without_them(tmp_path):
    from flowscout.models import Partner
    run = branded_run()
    run.partners = [Partner(name="Orgill", role="dealer", what_they_did="distributes", signal_ids=[])]
    run.glance.append(GlanceLine(label="Size", text=SIZE_WITH_PARTNER, signal_ids=["retail-0"]))
    head = page(tmp_path, run)
    head = head[:head.index('id="overview"')]
    assert "1 million units" in head and "13,000" not in head


def test_page_shows_the_brand_header_glance_videos_and_site_icons_once(tmp_path):
    html = page(tmp_path, branded_run())
    head = html[:html.index('id="overview"')]
    assert 'class="brand-hero"' in head and "https://navimow.com/cdn/hero.jpg" in head
    assert 'src="https://navimow.com/cdn/logo.svg"' in head
    assert "At a glance" in head and "Wire-free robot mowers." in head
    assert "Flowscout found" not in head  # the glance card replaces the lede, not added beside it
    camps = html[html.index('id="campaigns"'):html.index('id="people"')]
    assert "https://i.ytimg.com/vi/abc/mqdefault.jpg" in camps and "Sep 06, 2026" in camps
    assert html.count("https://i.ytimg.com/vi/abc/") == 1  # the videos appear in one place only
    assert "s2/favicons?domain=news.example" in html  # a site icon beside existing source links


def test_a_run_without_brand_assets_shows_an_initials_tile_and_the_lede(tmp_path):
    html = page(tmp_path, account_run())
    head = html[:html.index('id="overview"')]
    assert 'class="brand-initials"' in head and ">NA<" in head
    assert "Flowscout found" in head and 'class="brand-hero"' not in head


def test_cli_brand_backfills_a_saved_run(tmp_path, monkeypatch):
    from flowscout import cli, service
    from flowscout.storage import connect, save_run
    from tests.test_cli import _deps

    deps = _deps(tmp_path)
    deps.llm = FakeLLM(parse_responses={"Glance": [Glance(lines=[
        GlanceDraft(label="What they sell", text="Robot mowers.", signal_ids=["retail-0"])])]})
    run = account_run()
    run.company.domain = "navimow.com"
    save_run(deps.conn, run)
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    monkeypatch.setattr(fs, "_fetch_raw", FakeWeb({**WEB, "https://navimow.com": HOME_WITH_BRAND}))
    assert cli.main(["brand", "navimow-1"]) == 0
    run = service.get_run("navimow-1", deps)
    assert run.brand.image_url == "https://navimow.com/cdn/hero.jpg" and run.glance[0].text == "Robot mowers."
    assert len(run.opportunities) == 7  # nothing else in the run changed


def test_search_snippet_quotes_are_labelled_on_the_page(tmp_path):
    run = account_run()  # the sources are shared test objects: copy, never mutate
    snip = lambda x: x.model_copy(update={"verified_via": "search_citation"})  # noqa: E731
    run.signals = [s.model_copy(update={"source": snip(s.source)}) for s in run.signals]
    run.opportunities = [o.model_copy(update={"sources": [snip(x) for x in o.sources]}) for o in run.opportunities]
    assert 'class="snippet"' in page(tmp_path, run)
    assert 'class="snippet"' not in page(tmp_path / "b", account_run())


def test_an_older_plan_shows_the_brand_header_saved_for_the_same_website(tmp_path):
    from fastapi.testclient import TestClient

    from flowscout.cache import PageCache
    from flowscout.deps import Deps
    from flowscout.segments import load_active_segment
    from flowscout.storage import connect, load_run, save_run
    from flowscout.web.app import create_app

    conn = connect(tmp_path / "t.db")
    branded = branded_run()
    branded.company = branded.company.model_copy(update={"domain": "navimow.com"})
    older = account_run()
    older.meta = older.meta.model_copy(update={"run_id": "segway-navimow-1", "company": "Segway Navimow"})
    older.company = older.company.model_copy(update={"name": "Segway Navimow", "domain": "navimow.com"})
    other = account_run()
    other.meta = other.meta.model_copy(update={"run_id": "acme-1", "company": "Acme"})
    other.company = other.company.model_copy(update={"name": "Acme", "domain": "acme.com"})
    for r in (branded, older, other):
        save_run(conn, r)
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None, segment=load_active_segment())
    with TestClient(create_app(deps)) as c:
        assert "https://navimow.com/cdn/hero.jpg" in c.get("/runs/segway-navimow-1").text  # same website: shared
        assert 'class="brand-hero"' not in c.get("/runs/acme-1").text  # another website: initials tile
    assert load_run(conn, "segway-navimow-1").brand is None  # display only: the saved plan is not changed
    conn.close()
