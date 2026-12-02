from flowscout.cli import main


def test_cli_ping(capsys):
    assert main(["ping"]) == 0
    assert capsys.readouterr().out.strip() == "pong"


def _deps(tmp_path):
    from flowscout.cache import PageCache
    from flowscout.deps import Deps
    from flowscout.segments import load_active_segment
    from flowscout.storage import connect
    from tests.fakes import FakeLLM

    return Deps(llm=FakeLLM(), conn=connect(tmp_path / "t.db"), cache=PageCache(tmp_path / "c"),
                catalog=None, segment=load_active_segment(), offline=True)


def test_cli_eval_unknown_run(monkeypatch, tmp_path, capsys):
    from flowscout import service

    deps = _deps(tmp_path)
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    assert main(["eval", "nope"]) == 1
    assert "run not found: nope" in capsys.readouterr().out
    deps.conn.close()


def test_cli_eval_no_llm_writes_report(monkeypatch, tmp_path, capsys):
    from flowscout import cli, service
    from flowscout.storage import save_run
    from tests.test_render import make_run

    deps = _deps(tmp_path)  # FakeLLM has nothing queued: any LLM call would raise
    save_run(deps.conn, make_run(3))
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    monkeypatch.setattr("flowscout.config.OUTPUTS_DIR", tmp_path / "out")
    assert cli.main(["eval", "navimow-1", "--no-llm"]) == 0
    md = (tmp_path / "out" / "evals" / "navimow-1.md").read_text()
    assert "## Cost & speed" in md and "Skipped (--no-llm)" in md and not deps.llm.calls
    assert "verified" in capsys.readouterr().out
    deps.conn.close()


def test_cli_replay_unknown_run(monkeypatch, tmp_path, capsys):
    from flowscout import service
    from flowscout.cache import PageCache
    from flowscout.deps import Deps
    from flowscout.segments import load_active_segment
    from flowscout.storage import connect
    from tests.fakes import FakeLLM

    deps = Deps(llm=FakeLLM(), conn=connect(tmp_path / "t.db"), cache=PageCache(tmp_path / "c"),
                catalog=None, segment=load_active_segment())
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    assert main(["replay", "nope"]) == 1
    assert "run not found: nope" in capsys.readouterr().out
    deps.conn.close()


def test_cli_catalog_build(monkeypatch, tmp_path, capsys):
    from datetime import datetime, timezone

    from flowscout import service
    from flowscout.cache import PageCache
    from flowscout.catalog import build as cb
    from flowscout.deps import Deps
    from flowscout.segments import load_active_segment
    from flowscout.storage import connect
    from tests.fakes import FakeLLM

    deps = Deps(llm=FakeLLM(), conn=connect(tmp_path / "t.db"), cache=PageCache(tmp_path / "c"),
                catalog=None, segment=load_active_segment())
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    monkeypatch.setattr("flowscout.config.CATALOG_PATH", tmp_path / "cat.json")
    _fake_plan(monkeypatch, cb)
    order = []

    def fake_build(llm, cache, plan=None, max_cost=None):
        order.append(("build", plan.page_count, max_cost))
        llm.budget.cost_usd = 1.234
        return cb.FlowcodeCatalog(built_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
                                  cases=[cb.Case(brand="A", industry="Travel")],
                                  build_stats={"chains_kept": 3, "chains_dropped": 1,
                                               "labels_verified": 2, "labels_unverified": 1})
    monkeypatch.setattr(cb, "build_catalog", fake_build)
    assert main(["catalog", "build"]) == 0
    out = capsys.readouterr().out
    assert order == [("build", 3, 5.0)]
    first = out.splitlines()[0]
    assert "3 pages" in first and "up to 19 model calls" in first
    assert "1 cases" in out
    assert "cost $1.23" in out and "cap $5.00" in out
    assert "usage chains: 3 kept, 1 dropped (75%); labels verified 2, model labels 1" in out
    assert main(["catalog", "build", "--max-cost", "0.5"]) == 0
    assert order[-1] == ("build", 3, 0.5)
    assert (tmp_path / "cat.json").exists()
    deps.conn.close()


def _fake_plan(monkeypatch, cb):
    plan = cb.CatalogPlan(pages=["a", "b", "c"], urls={
        "product": [], "industry": [], "customer_story": ["c"], "feature_release": ["b"]})
    monkeypatch.setattr(cb, "plan_catalog", lambda client=None: plan)
    return plan  # 3 pages + 1 case + 1 release + 13 profiles + 1 plays = 19 model calls


def test_cli_catalog_build_dry_run_prints_plan_only(monkeypatch, tmp_path, capsys):
    deps, path, cb, when = _catalog_cli_setup(monkeypatch, tmp_path, ["A"])
    monkeypatch.setattr(cb, "build_catalog", lambda *a, **k: (_ for _ in ()).throw(AssertionError("built")))
    assert main(["catalog", "build", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "3 pages" in out and "model calls" in out
    assert not path.exists()
    deps.conn.close()


def _catalog_cli_setup(monkeypatch, tmp_path, new_cases):
    from datetime import datetime, timezone

    from flowscout import service
    from flowscout.cache import PageCache
    from flowscout.catalog import build as cb
    from flowscout.deps import Deps
    from flowscout.segments import load_active_segment
    from flowscout.storage import connect
    from tests.fakes import FakeLLM

    deps = Deps(llm=FakeLLM(), conn=connect(tmp_path / "t.db"), cache=PageCache(tmp_path / "c"),
                catalog=None, segment=load_active_segment())
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    path = tmp_path / "cat.json"
    monkeypatch.setattr("flowscout.config.CATALOG_PATH", path)
    when = datetime(2026, 11, 1, tzinfo=timezone.utc)
    _fake_plan(monkeypatch, cb)
    monkeypatch.setattr(cb, "build_catalog", lambda llm, cache, plan=None, max_cost=None: cb.FlowcodeCatalog(
        built_at=when, cases=[cb.Case(brand=b, industry="Travel") for b in new_cases]))
    return deps, path, cb, when


def test_cli_catalog_build_refuses_empty_and_keeps_old(monkeypatch, tmp_path, capsys):
    deps, path, cb, when = _catalog_cli_setup(monkeypatch, tmp_path, [])
    old = cb.FlowcodeCatalog(built_at=when, cases=[cb.Case(brand="A", industry="Travel")])
    path.write_text(old.model_dump_json())
    assert main(["catalog", "build"]) == 1
    assert "0 cases" in capsys.readouterr().out
    assert cb.load_catalog(path) == old
    deps.conn.close()


def test_cli_catalog_build_refuses_less_than_half(monkeypatch, tmp_path, capsys):
    deps, path, cb, when = _catalog_cli_setup(monkeypatch, tmp_path, ["A"])
    old = cb.FlowcodeCatalog(
        built_at=when, cases=[cb.Case(brand=b, industry="Travel") for b in "ABCD"])
    path.write_text(old.model_dump_json())
    assert main(["catalog", "build"]) == 1
    assert "fewer than half" in capsys.readouterr().out
    assert len(cb.load_catalog(path).cases) == 4
    deps.conn.close()


def test_cli_company_unresolved_prints_note(monkeypatch, capsys):
    from flowscout import service
    from flowscout.models import Company

    def boom(query, deps):
        raise service.CompanyNotResolved(Company(input=query, name=query, domain=None, parent=None,
                                                 segment="x", status="ambiguous", note="Navimow or Segway?"))
    monkeypatch.setattr(service, "default_deps", lambda offline=False: None)
    monkeypatch.setattr(service, "run_company", boom)
    assert main(["company", "Navimow"]) == 1
    assert "Navimow or Segway?" in capsys.readouterr().out


def test_cli_eval_exits_2_when_every_llm_call_fails(monkeypatch, tmp_path, capsys):
    from flowscout import cli, service
    from flowscout.storage import save_run
    from tests.test_render import make_run

    deps = _deps(tmp_path)  # nothing queued: every citation and judge call fails
    save_run(deps.conn, make_run(3))
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    monkeypatch.setattr("flowscout.config.OUTPUTS_DIR", tmp_path / "out")
    assert cli.main(["eval", "navimow-1"]) == 2
    out = capsys.readouterr().out
    assert "citation failed 3/3, judge failed 3/3" in out
    assert (tmp_path / "out" / "evals" / "navimow-1.md").exists()
    deps.conn.close()


def test_load_dotenv_sets_missing_and_keeps_existing(monkeypatch, tmp_path):
    import os

    from flowscout.cli import load_dotenv

    env = tmp_path / ".env"
    env.write_text('# c\n\nFS_A=1\nFS_B="two words"\nFS_C=\'x\'\nFS_KEEP=new\nFS_EMPTY=\nFS_EMPTYQ=""\n')
    for k in ("FS_A", "FS_B", "FS_C", "FS_EMPTY", "FS_EMPTYQ"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FS_KEEP", "old")
    load_dotenv(env)
    assert (os.environ["FS_A"], os.environ["FS_B"], os.environ["FS_C"]) == ("1", "two words", "x")
    assert os.environ["FS_KEEP"] == "old"
    # an empty value (copied .env.example) must not set the variable and defeat fail-fast
    assert "FS_EMPTY" not in os.environ and "FS_EMPTYQ" not in os.environ
    for k in ("FS_A", "FS_B", "FS_C"):
        monkeypatch.delenv(k)
    load_dotenv(tmp_path / "missing.env")  # no file: no error


def test_cli_load_imports_a_saved_run_json_once(monkeypatch, tmp_path, capsys):
    # A fresh clone has no database: `flowscout load samples/navimow.json` makes the sample viewable with no API key.
    from pathlib import Path

    from flowscout import service

    deps = _deps(tmp_path)
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    sample = Path(__file__).resolve().parent.parent / "samples" / "navimow.json"
    assert main(["load", str(sample)]) == 0
    run_id = service.list_runs(deps)[0].run_id
    assert "loaded" in capsys.readouterr().out and service.get_run(run_id, deps).company.name == "Segway Navimow"
    assert main(["load", str(sample)]) == 0  # loading again changes nothing
    assert "already loaded" in capsys.readouterr().out and len(service.list_runs(deps)) == 1
    assert main(["load", str(tmp_path / "missing.json")]) == 1
