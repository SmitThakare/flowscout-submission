"""Watch mode: free checks, a baseline first, suggestions for new items, and no paid run without approval."""
from datetime import date

import pytest

from flowscout import watch
from flowscout.storage import connect, save_run
from tests.test_account_page import account_run

TODAY = date(2026, 11, 24)


def item(kind, url, title="t", d=date(2026, 11, 20)):
    return {"kind": kind, "item": {"url": url, "title": title, "date": d}}


class Feed:
    """Stands in for free_sources._collect: returns what the company's free sources show right now."""

    def __init__(self, *items):
        self.items, self.calls = list(items), 0

    def __call__(self, company, today, errors, brand=None):
        self.calls += 1
        return list(self.items)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    run = account_run()
    run.company.domain = "navimow.com"
    save_run(c, run)
    yield c
    c.close()


def test_add_needs_a_saved_plan_and_a_website(conn):
    entry = watch.add(conn, "navimow")
    assert entry["company"] == "Navimow" and entry["domain"] == "navimow.com"
    with pytest.raises(watch.WatchError, match="No saved plan"):
        watch.add(conn, "Roomba")
    assert [w["company"] for w in watch.watchlist(conn)] == ["Navimow"]
    watch.add(conn, "Navimow")  # adding twice keeps one entry
    assert len(watch.watchlist(conn)) == 1


def test_first_check_is_a_baseline_with_no_suggestion(conn):
    watch.add(conn, "Navimow")
    feed = Feed(item("youtube", "https://youtube.com/watch?v=a"), item("news", "https://news.example/1"))
    [res] = watch.check(conn, today=TODAY, collect=feed)
    assert res["baseline"] is True and res["new"] == [] and res["suggestion"] is None
    assert watch.suggestions(conn) == []


def test_first_check_flags_only_items_dated_after_the_saved_plan(conn):
    watch.add(conn, "Navimow")  # the saved plan is from 2026-11-22
    feed = Feed(item("news", "https://news.example/old", d=date(2026, 11, 22)),
                item("news", "https://news.example/undated", d=None),
                item("news", "https://news.example/after", "Navimow winter deal", d=date(2026, 11, 23)))
    [res] = watch.check(conn, today=TODAY, collect=feed)
    assert [i["url"] for i in res["new"]] == ["https://news.example/after"]
    assert watch.suggestions(conn)[0]["item_count"] == 1


def test_new_items_create_one_pending_suggestion_with_a_cost_estimate(conn):
    watch.add(conn, "Navimow")
    feed = Feed(item("youtube", "https://youtube.com/watch?v=a"))
    watch.check(conn, today=TODAY, collect=feed)
    feed.items += [item("youtube", "https://youtube.com/watch?v=b", "H5 Pro winter tips"),
                   item("news", "https://news.example/2", "Navimow i2 Black Friday")]
    [res] = watch.check(conn, today=TODAY, collect=feed)
    assert {i["url"] for i in res["new"]} == {"https://youtube.com/watch?v=b", "https://news.example/2"}
    [s] = watch.suggestions(conn)
    assert s["status"] == "pending" and s["item_count"] == 2 and s["est_cost"] == pytest.approx(1.5, abs=0.01)
    assert "Navimow: 1 new video, 1 press article" in watch.alert_text(s, conn)
    assert "$1.50" in watch.alert_text(s, conn) and "approve" in watch.alert_text(s, conn).lower()
    # a later new item joins the same pending suggestion
    feed.items.append(item("newsroom", "https://navimow.com/blogs/news/winter"))
    watch.check(conn, today=TODAY, collect=feed)
    [s] = watch.suggestions(conn)
    assert s["item_count"] == 3
    # nothing new: no change
    watch.check(conn, today=TODAY, collect=feed)
    assert watch.suggestions(conn)[0]["item_count"] == 3


def test_items_already_cited_in_the_saved_plan_are_not_new(conn):
    watch.add(conn, "Navimow")
    watch.check(conn, today=TODAY, collect=Feed())
    cited = account_run().signals[0].source.url
    [res] = watch.check(conn, today=TODAY, collect=Feed(item("news", cited)))
    assert res["new"] == []


def test_one_failing_company_does_not_stop_the_others(conn):
    other = account_run()
    other.meta.run_id, other.meta.company, other.company.name = "acme-1", "Acme", "Acme"
    other.company.domain = "acme.com"
    save_run(conn, other)
    watch.add(conn, "Navimow")
    watch.add(conn, "Acme")

    def collect(company, today, errors, brand=None):
        if company.name == "Acme":
            raise RuntimeError("site down")
        return []

    results = {r["company"]: r for r in watch.check(conn, today=TODAY, collect=collect)}
    assert "site down" in results["Acme"]["error"] and results["Navimow"]["error"] is None


def test_dismiss_and_approve_close_the_suggestion_and_handle_its_items(conn):
    watch.add(conn, "Navimow")
    feed = Feed()
    watch.check(conn, today=TODAY, collect=feed)
    feed.items.append(item("news", "https://news.example/3"))
    watch.check(conn, today=TODAY, collect=feed)
    [s] = watch.suggestions(conn)
    watch.dismiss(conn, s["id"])
    assert watch.suggestions(conn) == [] and watch.suggestions(conn, status=None)[0]["status"] == "dismissed"
    feed.items.append(item("news", "https://news.example/4"))
    watch.check(conn, today=TODAY, collect=feed)
    [s] = watch.suggestions(conn)
    assert s["item_count"] == 1  # the dismissed item does not come back
    started = []
    out = watch.approve(conn, s["id"], start=lambda company: started.append(company) or "job-1")
    assert started == ["Navimow"] and out == "job-1"
    assert watch.suggestions(conn, status=None)[0]["status"] == "approved"
    with pytest.raises(watch.WatchError, match="not pending"):
        watch.approve(conn, s["id"], start=lambda company: "job-2")


def test_check_never_starts_a_paid_run(conn, monkeypatch):
    from flowscout import service

    monkeypatch.setattr(service, "run_company", lambda *a, **k: pytest.fail("paid run without approval"))
    watch.add(conn, "Navimow")
    feed = Feed()
    watch.check(conn, today=TODAY, collect=feed)
    feed.items.append(item("news", "https://news.example/5"))
    watch.check(conn, today=TODAY, collect=feed)


def test_cli_watch_flow_asks_before_the_paid_run(tmp_path, monkeypatch, capsys):
    from flowscout import cli, service
    from flowscout.nodes import free_sources
    from tests.test_cli import _deps

    deps = _deps(tmp_path)
    run = account_run()
    run.company.domain = "navimow.com"
    save_run(deps.conn, run)
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    feed = Feed()
    monkeypatch.setattr(free_sources, "_collect", feed)
    posted = []
    monkeypatch.setattr("flowscout.slack.bot.post_webhook", lambda text, **k: posted.append(text) or True)
    assert cli.main(["watch", "add", "Navimow"]) == 0
    assert cli.main(["watch", "check"]) == 0
    assert "baseline recorded" in capsys.readouterr().out
    feed.items.append(item("youtube", "https://youtube.com/watch?v=z"))
    assert cli.main(["watch", "check"]) == 0
    out = capsys.readouterr().out
    assert "#1 Navimow: 1 new video" in out and len(posted) == 1
    paid = []
    monkeypatch.setattr(service, "run_company", lambda q, d, **k: paid.append(q))
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    assert cli.main(["watch", "approve", "1"]) == 1
    assert paid == [] and "nothing was spent" in capsys.readouterr().out
    assert cli.main(["watch", "dismiss", "1"]) == 0
    assert cli.main(["watch", "approve", "1", "--yes"]) == 1
    assert "not pending" in capsys.readouterr().out and paid == []
