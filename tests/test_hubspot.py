import csv

from fastapi.testclient import TestClient

from flowscout import cli
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.export.hubspot import COLUMNS, hubspot_rows, write_hubspot_csv
from flowscout.segments import load_active_segment
from flowscout.storage import connect, save_review, save_run
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_render import make_run


def _conn(tmp_path):
    conn = connect(tmp_path / "t.db")
    run = make_run(3)
    run.company.domain = "navimow.com"
    save_run(conn, run)
    return conn, run


def test_only_latest_approved_opportunities_are_exported(tmp_path):
    conn, run = _conn(tmp_path)
    save_review(conn, "navimow-1", "opp-1", "approve", "real activity", "smit")
    save_review(conn, "navimow-1", "opp-2", "approve", "", "smit")
    save_review(conn, "navimow-1", "opp-2", "reject", "too generic", "smit")  # latest wins
    save_review(conn, "navimow-1", "opp-3", "reject", "", "smit")
    rows = hubspot_rows(run, conn)
    assert [r["Flowscout Opportunity ID"] for r in rows] == ["opp-1"]


def test_row_maps_company_and_deal_without_inventing_an_amount(tmp_path):
    conn, run = _conn(tmp_path)
    save_review(conn, "navimow-1", "opp-1", "approve", "real activity", "smit")
    (row,) = hubspot_rows(run, conn)
    o = run.opportunities[0]
    assert row["Company name"] == "Navimow" and row["Company Domain Name"] == "navimow.com"
    assert row["Deal Name"] == f"Navimow — {o.title}"
    assert row["Amount"] == ""  # Flowcode pricing is not public; never invent a deal value
    assert row["Est. FlowIDs per month (model estimate)"] == f"{o.est_monthly_flowids.low}-{o.est_monthly_flowids.high}"
    assert o.whats_happening in row["Deal Description"] and o.next_step in row["Deal Description"]
    assert o.sources[0].url in row["Sources"]
    assert row["Reviewer note"] == "real activity"
    assert list(row) == COLUMNS


def test_write_csv_and_cli(tmp_path, monkeypatch):
    conn, run = _conn(tmp_path)
    save_review(conn, "navimow-1", "opp-1", "approve", "", "smit")
    out = tmp_path / "hubspot.csv"
    assert write_hubspot_csv(["navimow-1"], conn, out) == 1
    with out.open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1 and rows[0]["Pipeline"] == "Sales Pipeline"

    from flowscout import service
    monkeypatch.setattr(service, "default_deps", lambda offline=False: Deps(
        llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None, segment=load_active_segment()))
    out2 = tmp_path / "all.csv"
    assert cli.main(["export", "hubspot", "--out", str(out2)]) == 0
    assert out2.exists()


def test_cli_export_with_nothing_approved_fails_clearly(tmp_path, monkeypatch, capsys):
    conn, _ = _conn(tmp_path)
    from flowscout import service
    monkeypatch.setattr(service, "default_deps", lambda offline=False: Deps(
        llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None, segment=load_active_segment()))
    assert cli.main(["export", "hubspot", "--out", str(tmp_path / "x.csv")]) == 1
    assert "no approved opportunities" in capsys.readouterr().out


def test_web_download(tmp_path):
    conn, _ = _conn(tmp_path)
    save_review(conn, "navimow-1", "opp-1", "approve", "", "smit")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    with TestClient(create_app(deps)) as c:
        r = c.get("/runs/navimow-1/hubspot.csv")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert "opp-1" in r.text
        assert c.get("/runs/missing/hubspot.csv").status_code == 404
