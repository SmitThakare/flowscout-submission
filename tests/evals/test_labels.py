"""Labels for judge calibration: claim–URL pairs (supported / not) and role fit, collected on an unlinked page that
never shows the judge's verdict; saved judge verdicts + labels give TPR, TNR and Cohen's kappa."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from flowscout import storage
from flowscout.cache import PageCache
from flowscout.committee import assign_committee
from flowscout.deps import Deps
from flowscout.evals import labels as lb
from flowscout.segments import load_active_segment
from flowscout.web.app import create_app
from tests.evals.test_claims import cited_run
from tests.fakes import FakeLLM

FORM = {"content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def deps(tmp_path):
    conn = storage.connect(tmp_path / "t.db")
    run = cited_run()
    run.opportunities[0].buying_committee = assign_committee({"champion": "Channel Marketing Manager"}, [], {}, None)
    storage.save_run(conn, run)
    yield Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None, segment=load_active_segment())
    conn.close()


def test_labels_and_verdicts_give_calibration(deps):
    keys = [lb.claim_key("r", "o", f"claim {i}", "https://u") for i in range(4)]
    for k, human, judge in zip(keys, [True, True, False, False], [True, False, False, False]):
        lb.save_label(deps.conn, "claim", "r", k, human)
        lb.save_verdict(deps.conn, "sonnet-support", "r", k, judge)
    lb.save_label(deps.conn, "claim", "r", keys[0], True)  # relabelling keeps the latest
    cal = lb.calibration(deps.conn, "sonnet-support")
    assert cal == {"n": 4, "tpr": 0.5, "tnr": 1.0, "kappa": 0.5, "agreement": 0.75}
    assert lb.calibration(deps.conn, "minicheck")["n"] == 0


def test_label_page_never_shows_the_judge_and_saves_labels(deps):
    run_id = storage.list_runs(deps.conn)[0].run_id
    claims = lb.claims_to_label(storage.load_run(deps.conn, run_id))
    lb.save_verdict(deps.conn, "sonnet-support", run_id, claims[0]["key"], False)
    with TestClient(create_app(deps)) as c:
        page = c.get(f"/evals/label?run={run_id}").text
        assert "X3 launches at Home Depot." in page and "Supported" in page and "Doesn&#39;t fit" in page
        assert "sonnet" not in page.lower() and "judge said" not in page.lower()
        r = c.post("/evals/label", headers=FORM, follow_redirects=False,
                   content=f"kind=claim&run={run_id}&key={claims[0]['key']}&value=1")
        assert r.status_code == 303
        evil = c.post("/evals/label", headers={**FORM, "origin": "https://evil.example"},
                      content=f"kind=claim&run={run_id}&key=x&value=1", follow_redirects=False)
        assert evil.status_code == 403
        assert 'href="/evals/label"' not in c.get("/").text
    assert lb.labels(deps.conn, "claim")[claims[0]["key"]] is True
