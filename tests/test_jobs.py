"""Jobs behind the live-run / replay page: step labels, replay from a saved run, live-run guard."""
from types import SimpleNamespace

import pytest

from flowscout import jobs
from flowscout.models import Touchpoint
from flowscout.storage import connect, save_run
from tests.test_account_page import account_run


def deps_with(tmp_path, *runs):
    conn = connect(tmp_path / "t.db")
    for r in runs:
        save_run(conn, r)
    return SimpleNamespace(conn=conn)


def test_replay_steps_follow_the_graph_with_real_counts():
    run = account_run()
    run.meta.query_plan = {"retail": ["q1", "q2"], "events": ["q3"]}
    run.touchpoints.append(Touchpoint(id="new-1", name="Box insert", lifecycle_stage="own", controlled_by="brand",
                                      status="new", can_place_code=True, signal_ids=["retail-0"], rationale="r"))
    steps = jobs.replay_steps(run)
    assert [s.label for s in steps] == [label for _, label in jobs.STEPS]
    detail = {s.name: s.detail for s in steps}
    assert detail["resolve"].startswith("Navimow")
    assert detail["plan_queries"] == "3 searches planned across 2 channels"
    assert detail["research"] == "1 sources kept"
    assert detail["account_intel"] == "3 campaigns, 3 people, 1 partners"
    assert detail["touchpoints"] == "1 touchpoints the company uses today"
    assert detail["ideate_touchpoints"] == "1 new touchpoint ideas"
    assert detail["journeys_and_match"] == "7 opportunities written"
    assert detail["rank"] == "Top idea: Title 1"
    assert detail["rep_kit"] == "1 outreach emails drafted"


def test_live_step_detail_reads_each_node_update():
    assert jobs.step_detail("plan_queries", {"query_plan": {"retail": ["a", "b"]}}) == \
        "2 searches planned across 1 channels"
    assert jobs.step_detail("journeys_and_match", {"opportunities": [1, 2, 3]}) == "3 opportunities written"
    assert jobs.step_detail("resolve", {"errors": ["x"]}) == ""  # nothing to report is fine


def test_replay_finds_the_latest_saved_run_and_finishes(tmp_path):
    run = account_run()
    store = jobs.JobStore()
    job = jobs.start_replay(store, deps_with(tmp_path, run), "navimow", delay=0, wait=True)
    assert job.kind == "replay" and job.status == "done" and job.run_id == "navimow-1"
    assert len(job.steps) == len(jobs.STEPS)
    assert job.label == ""  # owner, Nov 30: no replay notice on the page
    assert store.get(job.id) is job


def test_replay_without_saved_research_fails_clearly(tmp_path):
    job = jobs.start_replay(jobs.JobStore(), deps_with(tmp_path), "Husqvarna", delay=0, wait=True)
    assert job.status == "failed"
    assert job.error == "No saved research for 'Husqvarna'. Run it live instead."


def test_replay_posts_to_slack_only_when_asked(tmp_path, monkeypatch):
    posted = []
    monkeypatch.setattr(jobs, "post_run_summary", lambda run, deps: posted.append(run.meta.run_id))
    deps = deps_with(tmp_path, account_run())
    jobs.start_replay(jobs.JobStore(), deps, "Navimow", delay=0, wait=True)
    assert posted == []
    jobs.start_replay(jobs.JobStore(), deps, "Navimow", post_slack=True, delay=0, wait=True)
    assert posted == ["navimow-1"]


def test_only_one_live_run_at_a_time(monkeypatch):
    store = jobs.JobStore()
    first = store.create("live", "Navimow")
    assert first.status == "running"
    with pytest.raises(jobs.Busy):
        jobs.start_live(store, SimpleNamespace(), "Husqvarna")


def test_live_run_records_steps_and_failures(monkeypatch):
    def fake_run(query, deps, on_step):
        on_step("resolve", {"company": SimpleNamespace(name="Navimow", parent=None, domain="navimow.com")})
        on_step("plan_queries", {"query_plan": {"retail": ["a"]}})
        raise RuntimeError("search API down")
    monkeypatch.setattr(jobs.service, "run_company", fake_run)
    job = jobs.start_live(jobs.JobStore(), SimpleNamespace(), "Navimow", wait=True)
    assert job.status == "failed" and "search API down" in job.error
    assert [s.name for s in job.steps] == ["resolve", "plan_queries"]  # the steps so far are kept


def test_an_exact_company_name_beats_a_newer_partial_match(tmp_path):
    # "Navimow" must replay the Navimow plan, not a newer "Segway Navimow" run that also contains the word.
    from datetime import datetime, timezone

    navimow = account_run()
    segway = account_run()
    segway.meta = segway.meta.model_copy(update={"run_id": "segway-navimow-1", "company": "Segway Navimow",
                                                 "run_at": datetime(2026, 11, 24, 5, tzinfo=timezone.utc)})
    deps = deps_with(tmp_path, navimow, segway)
    assert jobs.start_replay(jobs.JobStore(), deps, "Navimow", delay=0, wait=True).run_id == "navimow-1"
    assert jobs.start_replay(jobs.JobStore(), deps, "segway navimow", delay=0, wait=True).run_id == "segway-navimow-1"
    assert jobs.start_replay(jobs.JobStore(), deps, "Segway", delay=0, wait=True).run_id == "segway-navimow-1"


def test_replay_needs_a_real_name_not_a_fragment(tmp_path):
    deps = deps_with(tmp_path, account_run())
    for q in ("a", "Na", "mow"):
        assert jobs.start_replay(jobs.JobStore(), deps, q, delay=0, wait=True).status == "failed"
    assert jobs.start_replay(jobs.JobStore(), deps, "navimow", delay=0, wait=True).status == "done"


def test_a_slack_problem_never_fails_a_finished_replay(tmp_path, monkeypatch):
    def boom(run, deps):
        raise RuntimeError("invalid_auth")
    monkeypatch.setattr(jobs, "post_run_summary", boom)
    job = jobs.start_replay(jobs.JobStore(), deps_with(tmp_path, account_run()), "Navimow", post_slack=True,
                            delay=0, wait=True)
    assert job.status == "done" and job.run_id == "navimow-1"
    assert "Slack" in job.error  # shown as a note, not a failure


def test_found_panel_keeps_only_page_safe_values():
    from flowscout.models import BrandAssets, Video

    run = account_run()
    found: dict = {}
    jobs.merge_found(found, {"company": run.company, "signals": run.signals})
    jobs.merge_found(found, {"brand": BrandAssets(
        logo_url="http://insecure.example/logo.png", image_url="https://navimow.com/hero.jpg",
        videos=[Video(id="abc", title="ok", url="https://www.youtube.com/watch?v=abc"),
                Video(id='x"><script>', title="bad", url="https://www.youtube.com/watch?v=x")])})
    assert found["logo"] is None and found["image"] == "https://navimow.com/hero.jpg"  # https only
    assert [v["id"] for v in found["videos"]] == ["abc"]  # odd ids dropped
    assert found["site_count"] == len(found["sites"]) and "news.example" in found["sites"]
