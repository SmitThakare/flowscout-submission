from unittest.mock import MagicMock

from flowscout.slack.bot import create_slack_app, handle_flowscout, post_webhook


def test_slack_ping_handler():
    respond = MagicMock()
    ack = MagicMock()
    handle_flowscout(ack, {"text": "ping"}, respond)
    ack.assert_called_once()
    respond.assert_called_once_with("pong")


def test_create_slack_app_registers_command():
    app = create_slack_app(deps=None)
    assert app is not None


def test_post_webhook_without_url_returns_false(monkeypatch):
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    assert post_webhook("hi") is False


def test_post_run_summary_routes_by_env(monkeypatch, capsys):
    from flowscout.slack import bot
    from tests.test_render import make_run

    run = make_run(4)
    for k in ["SLACK_BOT_TOKEN", "SLACK_CHANNEL", "SLACK_WEBHOOK_URL"]:
        monkeypatch.delenv(k, raising=False)
    bot.post_run_summary(run, None)  # nothing configured: silent skip
    assert capsys.readouterr().err == ""

    sent = {}
    monkeypatch.setattr(bot.httpx, "post", lambda url, json, timeout: sent.update(url=url, json=json)
                        or type("R", (), {"status_code": 200})())
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.example/x")
    monkeypatch.setenv("FLOWSCOUT_BASE_URL", "https://fs.example")
    bot.post_run_summary(run, None)
    body = str(sent["json"]["blocks"])
    assert "https://fs.example/runs/navimow-1#lead" in body and "Title 1" in body
    assert "Evidence (" in body and "Next action:" in body
    assert "Title 3" not in body and "review_approve" not in body

    monkeypatch.setattr(bot.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    bot.post_run_summary(run, None)  # failure is logged, never raised
    assert "Slack summary failed" in capsys.readouterr().err
