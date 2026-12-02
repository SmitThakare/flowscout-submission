from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from flowscout import service
from flowscout.cache import PageCache
from flowscout.cli import main
from flowscout.deps import Deps
from flowscout.segments import load_active_segment
from flowscout.slack.bot import create_slack_app, handle_review_action, summary_blocks
from flowscout.storage import connect, list_reviews, save_run
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_render import make_run

URLENC = {"content-type": "application/x-www-form-urlencoded"}


@pytest.fixture
def deps(tmp_path):
    conn = connect(tmp_path / "t.db")
    d = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
             segment=load_active_segment())
    save_run(conn, make_run(7))
    yield d
    conn.close()


@pytest.fixture
def client(deps):
    with TestClient(create_app(deps)) as c:
        yield c


def post(client, run="navimow-1", opp="opp-1", body="verdict=approve&reason=good+fit&reviewer=smit"):
    return client.post(f"/runs/{run}/opportunities/{opp}/review", content=body, headers=URLENC,
                       follow_redirects=False)


def test_web_review_post_saves_and_redirects(client, deps):
    r = post(client)
    assert r.status_code == 303 and r.headers["location"] == "/runs/navimow-1"
    rows = list_reviews(deps.conn, "navimow-1")
    assert [(x["opportunity_id"], x["verdict"], x["reason"], x["reviewer"]) for x in rows] == [
        ("opp-1", "approve", "good fit", "smit")]


def test_web_review_default_reviewer_and_errors(client, deps):
    assert post(client, body="verdict=reject&reviewer=").status_code == 303
    assert list_reviews(deps.conn)[0]["reviewer"] == "web"
    assert post(client, body="verdict=maybe").status_code == 400
    assert post(client, body="").status_code == 400
    assert post(client, run="nope").status_code == 404
    assert post(client, opp="nope").status_code == 404
    assert len(list_reviews(deps.conn)) == 1


def test_web_review_invalid_verdict_400(client, deps):
    assert post(client, body="verdict=bogus").status_code == 400
    assert list_reviews(deps.conn) == []


def test_brief_shows_latest_review_and_explicit_rank(client):
    post(client, body="verdict=approve&reason=first&reviewer=a")
    post(client, body="verdict=reject&reason=changed+mind&reviewer=b")
    text = client.get("/runs/navimow-1").text
    assert "reject" in text and "changed mind" in text and "by b" in text and "first" not in text
    assert 'name="verdict" value="approve"' in text
    filtered = client.get("/runs/navimow-1?play_type=adjacent").text
    assert "<ol start" not in filtered and "<ol start" not in text
    assert "6. <strong>Title 6</strong>" in text  # rest list carries explicit rank


def test_non_http_urls_not_linked(deps):
    run = make_run(1)
    run.signals[0].source.url = "javascript:alert(1)"
    run.meta.run_id = "bad-1"
    save_run(deps.conn, run)
    with TestClient(create_app(deps)) as c:
        text = c.get("/runs/bad-1").text
    assert 'href="javascript:' not in text and "javascript:alert(1)" in text


def test_slack_review_action_saves(deps):
    ack, respond = MagicMock(), MagicMock()
    body = {"actions": [{"value": "navimow-1|opp-2|approve"}], "user": {"id": "U1", "name": "smit"}}
    handle_review_action(ack, body, respond, deps)
    ack.assert_called_once()
    rows = list_reviews(deps.conn)
    assert rows[0]["reviewer"] == "smit" and rows[0]["verdict"] == "approve" and rows[0]["opportunity_id"] == "opp-2"
    respond.assert_called_once_with("Recorded approve for Title 2", replace_original=False)


def test_slack_summary_approval_appears_on_web_and_in_csv(client, deps):
    run = service.get_run("navimow-1", deps)
    _, blocks = summary_blocks(run, interactive=True)
    button = blocks[-1]["elements"][0]
    handle_review_action(MagicMock(), {"actions": [button], "user": {"name": "Slack QA"}}, MagicMock(), deps)
    assert "by Slack QA" in client.get("/runs/navimow-1").text
    export = client.get("/runs/navimow-1/hubspot.csv")
    assert export.status_code == 200 and "Title 1" in export.text and "Title 2" not in export.text


def test_slack_review_action_fallback_user_and_errors(deps):
    ack, respond = MagicMock(), MagicMock()
    handle_review_action(ack, {"actions": [{"value": "navimow-1|opp-1|reject"}], "user": {"id": "U9"}},
                         respond, deps)
    assert list_reviews(deps.conn)[0]["reviewer"] == "U9"
    for value in ["nope|opp-1|approve", "navimow-1|nope|approve", "navimow-1|opp-1|maybe", "garbage", ""]:
        respond = MagicMock()
        handle_review_action(ack, {"actions": [{"value": value}], "user": {"id": "U9"}}, respond, deps)
        assert respond.call_count == 1 and "Recorded" not in respond.call_args[0][0]
    respond = MagicMock()
    handle_review_action(ack, {}, respond, deps)  # malformed body never raises
    assert respond.call_count == 1
    assert len(list_reviews(deps.conn)) == 1


def test_summary_has_buttons_and_partial_prefix(monkeypatch):
    monkeypatch.setenv("FLOWSCOUT_BASE_URL", "http://localhost:8000")
    run = make_run(4)
    _, blocks = summary_blocks(run, interactive=True)
    assert "localhost" not in str(blocks)
    actions = blocks[-1]["elements"]
    assert [e["action_id"] for e in actions] == ["review_approve", "review_reject"]
    assert actions[1]["value"] == "navimow-1|opp-1|reject"
    run = make_run(2, partial=True, partial_reason="budget exhausted")
    text, blocks = summary_blocks(run)
    assert "Partial run — budget exhausted" in str(blocks) and text.startswith("Partial run — budget exhausted")


def test_slack_app_registers_review_actions(deps):
    assert create_slack_app(deps) is not None


def test_slugify_empty_fallback():
    assert service.slugify("!!!") == "company" and service.slugify("Navimow Co.") == "navimow-co"


def test_cli_company_error_one_line(monkeypatch, capsys):
    def boom(query, deps):
        raise RuntimeError("api down")
    monkeypatch.setattr(service, "default_deps", lambda offline=False: None)
    monkeypatch.setattr(service, "run_company", boom)
    assert main(["company", "Navimow"]) == 1
    assert capsys.readouterr().err == "error: api down\n"


def test_guarded_node_prints_traceback(capsys):
    from flowscout.graph.company import _guarded

    def bad(state, deps):
        raise ValueError("kaboom")
    out = _guarded("research", bad, None)({})
    err = capsys.readouterr().err
    assert out["failed"] and "Traceback" in err and "kaboom" in err
