"""Step 5: a balanced priority set to label first (half likely supported, half likely not, across runs)."""
from fastapi.testclient import TestClient

from flowscout import storage
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.evals import labels as lb
from flowscout.segments import load_active_segment
from flowscout.web.app import create_app
from tests.evals.test_claims import cited_run
from tests.fakes import FakeLLM


def test_selection_is_balanced_and_spread_across_runs(tmp_path):
    conn = storage.connect(tmp_path / "t.db")
    for r in range(3):
        for i in range(30):
            lb.save_verdict(conn, "minicheck", f"run{r}", f"k{r}-{i}", i % 3 != 0)  # 20 likely yes, 10 no per run
    sel = lb.select_claims(conn, ["run0", "run1", "run2"], n=20)
    yes = [s for s in sel if s["likely"]]
    assert len(sel) == 20 and len(yes) == 10
    assert {s["run_id"] for s in sel} == {"run0", "run1", "run2"}
    conn.close()


def test_label_page_lists_the_priority_set_first(tmp_path):
    conn = storage.connect(tmp_path / "t.db")
    run = cited_run()
    storage.save_run(conn, run)
    claim = lb.claims_to_label(run)[0]
    lb.save_label_set(conn, {"claims": [{"run_id": run.meta.run_id, "key": claim["key"], "likely": True}],
                             "ideas": [{"run_id": run.meta.run_id, "opp_id": run.opportunities[0].id,
                                        "group": "after"}]})
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None, segment=load_active_segment())
    with TestClient(create_app(deps)) as c:
        page = c.get("/evals/label").text
    assert page.index("Priority set") < page.index("1. Does the page support the claim?")
    assert claim["sentence"] in page and "Grade these ideas 0–3" in page
    conn.close()
