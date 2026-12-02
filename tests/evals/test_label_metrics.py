"""E: after you label, `make eval` computes every label-based metric with no code changes, with N = what you labelled:
judge calibration (Sonnet and MiniCheck), nDCG@5 / P@5, role-fit %, and your email grades vs the email judge."""
from fastapi.testclient import TestClient

from flowscout import storage
from flowscout.evals import labels as lb
from flowscout.evals.emails import EMAIL_DIMENSIONS, EmailScore, email_eval
from flowscout.evals.full import full_eval, render_report
from flowscout.web.app import create_app
from tests.evals.test_claims import TODAY, cache_with_pages
from tests.evals.test_email_judge import kit_run
from tests.evals.test_labels import FORM, deps  # noqa: F401 - fixture
from tests.fakes import FakeLLM


def test_email_grades_round_trip_and_judge_scores_are_saved_with_the_same_key(tmp_path):
    conn = storage.connect(tmp_path / "t.db")
    run = kit_run()
    llm = FakeLLM(parse_responses={"EmailScore": [EmailScore(reasoning="r", **{d: 4 for d in EMAIL_DIMENSIONS}),
                                                  EmailScore(reasoning="r", **{d: 2 for d in EMAIL_DIMENSIONS})]})
    email_eval(run, llm, conn=conn)
    items = lb.emails_to_label(run)
    assert [i["audience"] for i in items] == ["economic_buyer", "champion"]
    lb.save_grade(conn, "email_grade", run.meta.run_id, items[0]["key"], 5)
    lb.save_grade(conn, "email_grade", run.meta.run_id, items[1]["key"], 2)
    agree = lb.email_agreement(conn)
    assert agree == {"n": 2, "human_mean": 3.5, "judge_mean": 3.0, "mean_abs_diff": 0.5, "within_1": 1.0}
    conn.close()


def test_partial_labels_report_their_own_n(tmp_path):
    conn = storage.connect(tmp_path / "t.db")
    run = kit_run()
    keys = [lb.claim_key("r", "o", f"c{i}", "https://u") for i in range(30)]
    for i, k in enumerate(keys):
        lb.save_label(conn, "claim", "r", k, i % 2 == 0)
        lb.save_verdict(conn, "sonnet-support", "r", k, True)
        lb.save_verdict(conn, "minicheck", "r", k, i % 2 == 0)
    lb.save_label(conn, "role_fit", "r", "role-a", True)
    lb.save_label(conn, "role_fit", "r", "role-b", False)
    res = full_eval({"after": [run]}, cache_with_pages(tmp_path), llm=None, verifier=None, conn=conn, today=TODAY)
    md = render_report(res)
    assert "sonnet-support: N=30" in md and "minicheck: N=30" in md
    assert "Role fit (your labels): 50% fit, N=2" in md
    assert "Email grades (your labels): no grades yet" in md
    conn.close()


def test_label_page_lets_you_grade_emails_1_to_5(deps):  # noqa: F811
    run = kit_run()
    run.meta = run.meta.model_copy(update={"run_id": "navimow-emails"})
    storage.save_run(deps.conn, run)
    with TestClient(create_app(deps)) as c:
        page = c.get(f"/evals/label?run={run.meta.run_id}").text
        assert "Grade the emails" in page and "Hi Jane" in page
        key = lb.emails_to_label(run)[0]["key"]
        ok = c.post("/evals/label", headers=FORM, follow_redirects=False,
                    content=f"kind=email_grade&run={run.meta.run_id}&key={key}&value=4")
        assert ok.status_code == 303
        bad = c.post("/evals/label", headers=FORM, follow_redirects=False,
                     content=f"kind=email_grade&run={run.meta.run_id}&key={key}&value=7")
        assert bad.status_code == 400
    assert lb.grades(deps.conn, "email_grade")[key] == 4
