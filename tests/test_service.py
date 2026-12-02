from datetime import date

import pytest

from flowscout import service
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.models import FlowIDEstimate, Opportunity, Source
from flowscout.segments import load_active_segment
from flowscout.storage import connect, list_reviews, save_run
from tests.fakes import FakeLLM
from tests.test_storage import make_run


def make_opp(opp_id="o1"):
    return Opportunity(
        id=opp_id, title="t", touchpoint="packaging", controlled_by="brand",
        lifecycle_stage="set_up", whats_happening="w", why_flowcode="y",
        flowcode_products=["Flowcode"], play_type="new", precedent=None,
        signal_ids=[], sources=[Source(url="https://x.com", date=date(2026, 11, 1), quote="q")],
        fit_rationale="r", fit_score=20,
        est_monthly_flowids=FlowIDEstimate(low=1, mid=2, high=3, assumptions=[]),
        buyer_role="b", next_step="n", confidence="high")


@pytest.fixture
def deps(tmp_path):
    conn = connect(tmp_path / "t.db")
    d = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "cache"),
             catalog=None, segment=load_active_segment())
    yield d
    conn.close()


def saved_run_with_opp(deps):
    run = make_run()
    run.opportunities.append(make_opp())
    save_run(deps.conn, run)
    return run


def test_review_unknown_opportunity_raises(deps):
    saved_run_with_opp(deps)
    with pytest.raises(KeyError):
        service.review_opportunity("r1", "nope", "approve", "", "me", deps)


def test_review_saved(deps):
    saved_run_with_opp(deps)
    service.review_opportunity("r1", "o1", "approve", "good", "me", deps)
    rows = list_reviews(deps.conn, "r1")
    assert [(r["opportunity_id"], r["verdict"], r["reviewer"]) for r in rows] == [("o1", "approve", "me")]


def test_get_list_latest(deps):
    saved_run_with_opp(deps)
    assert service.get_run("r1", deps).meta.company == "Navimow"
    assert [m.run_id for m in service.list_runs(deps)] == ["r1"]
    assert service.latest_run("Navimow", deps).meta.run_id == "r1"
    assert service.latest_run("Nobody", deps) is None


def test_review_invalid_verdict_raises_before_storage(deps):
    saved_run_with_opp(deps)
    with pytest.raises(ValueError):
        service.review_opportunity("r1", "o1", "maybe", "", "me", deps)
    assert list_reviews(deps.conn, "r1") == []


def test_default_deps_survives_corrupt_catalog(monkeypatch, tmp_path, capsys):
    bad = tmp_path / "cat.json"
    bad.write_text("{not json")
    monkeypatch.setattr(service, "CATALOG_PATH", bad)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(service.storage, "connect", lambda: connect(tmp_path / "t.db"))
    d = service.default_deps()
    assert d.catalog is None
    assert "ignoring unreadable catalog" in capsys.readouterr().err
    d.conn.close()


def test_recheck_upgrades_search_snippets_found_on_the_cached_page_and_never_downgrades(tmp_path):
    from datetime import datetime, timezone

    from flowscout import service
    from flowscout.storage import save_run
    from tests.test_cli import _deps
    from tests.test_render import make_run

    deps = _deps(tmp_path)
    run = make_run(3)
    base = run.signals[0]  # its source is a shared test object: build copies, never mutate it
    a = base.model_copy(deep=True, update={"source": base.source.model_copy(update={
        "verified_via": "search_citation", "url": "https://news.example/a",
        "quote": "(Image credit: X)\n\nThe X3 mower launches at Home Depot"})})
    b = base.model_copy(deep=True, update={"id": "retail-1", "source": base.source.model_copy(update={
        "verified_via": "search_citation", "url": "https://news.example/b",
        "quote": "Not on any page at all, made up words"})})
    run.signals = [a, b]
    run.opportunities[0] = run.opportunities[0].model_copy(update={"sources": [a.source, b.source]})
    save_run(deps.conn, run)
    now = datetime(2026, 11, 24, tzinfo=timezone.utc)
    deps.cache.put("https://news.example/a", 200, "Today the X3 mower launches at Home Depot nationwide.", now)
    deps.cache.put("https://news.example/b", 200, "Something else entirely.", now)
    assert service.recheck_sources(run.meta.run_id, deps) == (1, 2)
    saved = service.get_run(run.meta.run_id, deps)
    tiers = {s.source.url: s.source.verified_via for s in saved.signals}
    assert tiers["https://news.example/a"] == "fetched" and tiers["https://news.example/b"] == "search_citation"
    assert [s.verified_via for s in saved.opportunities[0].sources] == ["fetched", "search_citation"]
