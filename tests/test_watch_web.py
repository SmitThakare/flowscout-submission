"""The /watch page: separate from the main pages, free checks, and approval only with live runs switched on."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from flowscout import jobs, watch
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.nodes import free_sources
from flowscout.segments import load_active_segment
from flowscout.storage import connect, save_run
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_account_page import account_run
from tests.test_watch import Feed, item

FORM = {"content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    conn = connect(tmp_path / "t.db")
    run = account_run()
    run.company.domain = "navimow.com"
    save_run(conn, run)
    feed = Feed()
    monkeypatch.setattr(free_sources, "_collect", feed)
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    watch.add(conn, "Navimow")
    watch.check(conn, collect=feed)  # baseline
    feed.items += [item("youtube", "https://youtube.com/watch?v=n", "H5 Pro winter tips"),
                   item("news", "https://news.example/9", "Navimow Black Friday")]
    watch.check(conn, collect=feed)
    yield create_app(deps, today=lambda: date(2026, 11, 24)), conn, feed
    conn.close()


def test_watch_page_lists_new_items_and_is_linked_from_the_nav(setup, monkeypatch):
    monkeypatch.delenv("FLOWSCOUT_ALLOW_LIVE", raising=False)
    app, _, _ = setup
    with TestClient(app) as c:
        page = c.get("/watch").text
        home, plan = c.get("/").text, c.get("/runs/navimow-1").text
    assert "1 new video, 1 press article" in page and "H5 Pro winter tips" in page
    assert "flowscout watch approve 1" in page and 'action="/watch/1/approve"' not in page  # live runs off
    assert 'href="/watch"' in home and 'href="/watch"' in plan  # owner, Nov 30: in the nav


def test_approve_is_refused_while_live_runs_are_off(setup, monkeypatch):
    monkeypatch.delenv("FLOWSCOUT_ALLOW_LIVE", raising=False)
    app, conn, _ = setup
    monkeypatch.setattr(jobs, "start_live", lambda *a, **k: pytest.fail("paid run started"))
    with TestClient(app) as c:
        r = c.post("/watch/1/approve", headers=FORM, follow_redirects=False)
    assert r.status_code == 403 and watch.suggestions(conn)[0]["status"] == "pending"


def test_approve_with_live_runs_on_starts_the_run_and_closes_the_suggestion(setup, monkeypatch):
    monkeypatch.setenv("FLOWSCOUT_ALLOW_LIVE", "1")
    app, conn, _ = setup
    started = []

    def fake_start(store, deps, company, wait=False):
        started.append(company)
        return store.create("live", company)

    monkeypatch.setattr(jobs, "start_live", fake_start)
    with TestClient(app) as c:
        assert 'action="/watch/1/approve"' in c.get("/watch").text
        r = c.post("/watch/1/approve", headers=FORM, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/jobs/") and started == ["Navimow"]
    assert watch.suggestions(conn, status=None)[0]["status"] == "approved"


def test_cross_site_posts_are_refused(setup, monkeypatch):
    monkeypatch.setenv("FLOWSCOUT_ALLOW_LIVE", "1")
    app, conn, _ = setup
    evil = {**FORM, "origin": "https://evil.example"}
    with TestClient(app) as c:
        for path in ("/watch/1/approve", "/watch/1/dismiss", "/watch/check"):
            assert c.post(path, headers=evil, follow_redirects=False).status_code == 403
    assert watch.suggestions(conn)[0]["status"] == "pending"


def test_dismiss_and_free_check_from_the_page(setup):
    app, conn, feed = setup
    with TestClient(app) as c:
        assert c.post("/watch/1/dismiss", headers=FORM, follow_redirects=False).status_code == 303
        feed.items.append(item("newsroom", "https://navimow.com/blogs/news/x", "Winter storage"))
        r = c.post("/watch/check", headers=FORM, follow_redirects=False)
        assert r.headers["location"] == "/watch?checked=1"
        page = c.get("/watch?checked=1").text
    assert "Checked just now." in page and "1 newsroom post" in page and "Dismissed" in page
