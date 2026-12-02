"""Segment mode: seeds mapped to saved plans, a sourced leaderboard and insights for $0, and paid runs only on yes."""
from datetime import date, datetime, timezone

import pytest

from flowscout import segment_mode as sm
from flowscout.models import Signal, Source
from flowscout.render.segment import segment_markdown
from flowscout.storage import connect, list_runs, save_run
from tests.test_account_page import account_run

TODAY = date(2026, 11, 24)


def company_run(run_id, name, score, flowids=(100, 300), channels=("retail", "events"), at=22, campaigns=True):
    run = account_run()
    run.meta = run.meta.model_copy(update={"run_id": run_id, "company": name,
                                           "run_at": datetime(2026, 11, at, tzinfo=timezone.utc)})
    run.company = run.company.model_copy(update={"name": name, "domain": f"{run_id}.com"})
    sigs = [Signal(id=f"{ch}-9", claim=f"{name} {ch}", channel=ch, touchpoint="t", controlled_by="brand",
                   confidence="high", source=Source(url=f"https://{run_id}.example/{ch}", date=date(2026, 11, 1),
                                                    quote="q", verified_via="fetched"))
            for ch in channels]
    run.signals = list(run.signals) + sigs
    run.opportunities = [o.model_copy(update={
        "score": score, "est_monthly_flowids": o.est_monthly_flowids.model_copy(update={"low": flowids[0],
                                                                                        "high": flowids[1]}),
        "signal_ids": [s for s in o.signal_ids if not s.startswith(("events", "ads"))]}) for o in run.opportunities]
    if not campaigns:
        run.campaigns = []
    return run


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    save_run(c, company_run("navimow-1", "Navimow", 50, at=23))
    save_run(c, company_run("husq-1", "Husqvarna Group", 60, campaigns=False))
    save_run(c, company_run("robo-1", "Beijing Roborock Technology Co., Ltd.", 50, flowids=(900, 2000),
                            channels=("retail", "ads_social", "events")))
    yield c
    c.close()


def test_seeds_match_saved_plans_by_brand_word_and_price_the_rest(conn):
    rows = {r["seed"]: r for r in sm.plan(conn, ["Navimow", "Husqvarna Automower", "Roborock", "iRobot"])}
    assert rows["Husqvarna Automower"]["company"] == "Husqvarna Group"
    assert rows["Roborock"]["run_id"] == "robo-1" and rows["Roborock"]["est_cost"] == 0
    assert rows["iRobot"]["run_id"] is None and rows["iRobot"]["est_cost"] == pytest.approx(1.5)
    assert sm.match_run(list_runs(conn), "Ir") is None  # fragments under 3 letters match nothing


def test_leaderboard_ranks_by_top5_score_then_flowids_with_brand_names(conn):
    runs = sm.latest_runs(conn, ["Navimow", "Husqvarna Automower", "Roborock"])
    board = sm.leaderboard(runs, TODAY)
    assert [(p["rank"], p["company"]) for p in board] == [(1, "Husqvarna Automower"), (2, "Roborock"), (3, "Navimow")]
    assert board[0]["total_score"] == 300  # top 5 of 7 opportunities at 60
    assert board[1]["est_monthly_flowids"] == {"low": 2700, "high": 6000}  # top 3
    assert board[1]["legal_name"] == "Beijing Roborock Technology Co., Ltd."


def test_insights_are_sourced_and_flag_unpitched_channels(conn):
    runs = sm.latest_runs(conn, ["Navimow", "Husqvarna Automower", "Roborock"])
    ins = sm.insights(runs, TODAY)
    common = {c["channel"]: c for c in ins["common_touchpoints"]}
    assert set(common["events"]["companies"]) == {"Navimow", "Husqvarna Automower", "Roborock"}
    assert all(s.url.startswith("https://") for c in ins["common_touchpoints"] for s in c["sources"])
    white = {w["channel"]: w for w in ins["white_space"]}
    assert "events" in white and len(white["events"]["companies"]) == 3  # active everywhere, pitched nowhere
    assert all(w["company"] == "Navimow" or w["status"] in ("live", "upcoming") for w in ins["why_now"])


def test_markdown_report_states_estimates_and_older_plans(conn):
    runs = sm.latest_runs(conn, ["Navimow", "Husqvarna Automower", "Roborock", "iRobot"])
    md = segment_markdown("Home Robotics", sm.leaderboard(runs, TODAY), sm.insights(runs, TODAY),
                          sm.plan(conn, ["Navimow", "Husqvarna Automower", "Roborock", "iRobot"]))
    assert "(model estimate)" in md and "| 1 | Husqvarna Automower | 300 |" in md
    assert "Husqvarna Automower was researched by an earlier agent version" in md
    assert "1 seed companies have no plan: iRobot" in md and "asks before spending" in md


def test_cli_segment_run_asks_and_spends_nothing_on_no(tmp_path, monkeypatch, capsys):
    from flowscout import cli, service
    from tests.test_cli import _deps

    deps = _deps(tmp_path)
    save_run(deps.conn, company_run("navimow-1", "Navimow", 50))
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    monkeypatch.setattr("flowscout.config.OUTPUTS_DIR", tmp_path / "out")
    paid = []
    monkeypatch.setattr(service, "run_company", lambda q, d, **k: paid.append(q))
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    assert cli.main(["segment", "run", "--max", "2"]) == 1
    out = capsys.readouterr().out
    assert "This researches 2 companies" in out and "nothing was spent" in out and paid == []
    assert cli.main(["segment", "plan"]) == 0
    assert "1 of 10 seed companies have a saved plan" in capsys.readouterr().out
    assert cli.main(["segment", "leaderboard"]) == 0
    assert (tmp_path / "out" / "segments").exists()


def test_segment_page_is_free_unlinked_and_has_no_paid_button(tmp_path):
    from fastapi.testclient import TestClient

    from flowscout.cache import PageCache
    from flowscout.deps import Deps
    from flowscout.segments import load_active_segment
    from flowscout.web.app import create_app
    from tests.fakes import FakeLLM

    c = connect(tmp_path / "t.db")
    save_run(c, company_run("navimow-1", "Navimow", 50, at=23))
    save_run(c, company_run("husq-1", "Husqvarna Group", 60, campaigns=False))
    deps = Deps(llm=FakeLLM(), conn=c, cache=PageCache(tmp_path / "c"), catalog=None, segment=load_active_segment())
    with TestClient(create_app(deps, today=lambda: TODAY)) as client:
        page, home = client.get("/segment").text, client.get("/").text
    assert "Husqvarna Automower" in page and "older agent version" in page and "(model estimate)" in page
    assert "<form" not in page.split("<main>")[1] and "flowscout segment run" in page
    assert 'href="/segment"' in home  # owner, Nov 30: in the nav
    c.close()


def test_seed_segway_navimow_matches_the_newest_plan_saved_as_navimow(tmp_path):
    """The account is Segway Navimow; most plans were saved under "Navimow". The newest one is used, never an older
    plan just because its name matches exactly."""
    c = connect(tmp_path / "s.db")
    save_run(c, company_run("segway-navimow-old", "Segway Navimow", 40, at=24))
    save_run(c, company_run("navimow-new", "Navimow", 60, at=27))
    assert sm.match_run(list_runs(c), "Segway Navimow").run_id == "navimow-new"
    assert sm.match_run(list_runs(c), "Navimow").run_id == "navimow-new"
