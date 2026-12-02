"""The research form and the live-run / replay progress page."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from flowscout import jobs
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.segments import load_active_segment
from flowscout.storage import connect, save_run
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_account_page import account_run


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "REPLAY_DELAY", 0)
    monkeypatch.setenv("FLOWSCOUT_ALLOW_LIVE", "1")  # the tests below exercise the live path
    conn = connect(tmp_path / "t.db")
    save_run(conn, account_run())
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    yield create_app(deps, today=lambda: date(2026, 11, 23))
    conn.close()


def post(client, body):
    return client.post("/jobs", content=body, headers={"content-type": "application/x-www-form-urlencoded"},
                       follow_redirects=False)


def test_home_has_the_research_form(app):
    with TestClient(app) as c:
        home = c.get("/").text
    assert 'action="/jobs"' in home and 'name="company"' in home
    assert 'value="replay"' in home and 'value="live"' in home
    # owner, Dec 1: the shipped sample run measured 12.3 min and $4.52 (before the in-run judge)
    assert "Run live" in home and "about $4.50" in home and "12 minutes" in home


def test_replay_redirects_to_a_labelled_progress_page_that_ends_on_the_plan(app):
    with TestClient(app) as c:
        r = post(c, "company=Navimow&mode=replay")
        assert r.status_code == 303 and r.headers["location"].startswith("/jobs/")
        job_url = r.headers["location"]
        jobs.JobStore  # the replay runs on a thread; wait for it via the JSON endpoint
        for _ in range(200):
            data = c.get(job_url + ".json").json()
            if data["status"] != "running":
                break
        page = c.get(job_url).text
    assert data["status"] == "done" and data["run_url"] == "/runs/navimow-1"
    assert [s["label"] for s in data["steps"]] == [label for _, label in jobs.STEPS]
    details = {s["name"]: s["detail"] for s in data["steps"]}
    assert details["journeys_and_match"] == "7 opportunities written"
    assert details["glance"].startswith("Not part of this saved run")  # an older saved run says so, plainly
    found = data["found"]  # the "Found so far" panel
    assert found["sites"] and all("/" not in h for h in found["sites"])
    assert [p["name"] for p in found["people"]][:1] == ["Ana Ruiz"] and found["campaigns"]
    assert 'id="found"' in page and "Found so far" in page
    assert "Replay of saved research" not in page and "No new searches" not in page  # owner, Nov 30: no notice
    assert 'href="/runs/navimow-1"' in page


def test_unknown_job_is_404(app):
    with TestClient(app) as c:
        assert c.get("/jobs/nope").status_code == 404
        assert c.get("/jobs/nope.json").status_code == 404


def test_second_live_run_is_refused_clearly(app):
    app.state.jobs.create("live", "Navimow")  # one already running
    with TestClient(app) as c:
        r = post(c, "company=Husqvarna&mode=live")
    assert r.status_code == 409 and "already in progress" in r.text


def test_missing_research_and_names_are_shown_safely(app):
    with TestClient(app) as c:
        r = post(c, "company=%3Cb%3EAcme%3C%2Fb%3E&mode=replay")
        page = c.get(r.headers["location"]).text
    assert "No saved research for" in page and "Run it live instead." in page
    assert "<b>Acme</b>" not in page and "&lt;b&gt;Acme&lt;/b&gt;" in page


def test_empty_company_or_bad_mode_is_400(app):
    with TestClient(app) as c:
        assert post(c, "company=&mode=replay").status_code == 400
        assert post(c, "company=Navimow&mode=delete").status_code == 400


# ---- pre-release review fixes ------------------------------------------------------------------------------
def test_requests_from_another_site_cannot_start_a_job(app):
    with TestClient(app) as c:
        r = c.post("/jobs", content="company=Navimow&mode=replay", follow_redirects=False,
                   headers={"content-type": "application/x-www-form-urlencoded", "origin": "https://evil.example"})
        assert r.status_code == 403
        ok = c.post("/jobs", content="company=Navimow&mode=replay", follow_redirects=False,
                    headers={"content-type": "application/x-www-form-urlencoded", "origin": "http://testserver"})
        assert ok.status_code == 303


def test_live_runs_are_off_unless_explicitly_enabled(app, monkeypatch):
    monkeypatch.delenv("FLOWSCOUT_ALLOW_LIVE", raising=False)
    with TestClient(app) as c:
        r = post(c, "company=Navimow&mode=live")
        assert r.status_code == 403 and "FLOWSCOUT_ALLOW_LIVE=1" in r.text
        assert 'value="live"' not in c.get("/").text  # the button is hidden too
