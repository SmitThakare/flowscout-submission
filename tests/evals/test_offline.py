"""The offline eval report: every metric, old-vs-new evaluator comparison, failure examples, holdout split."""
from datetime import date, datetime, timezone

from flowscout.cache import PageCache
from flowscout.evals.offline import offline_evals, render_offline_report
from flowscout.models import CitedSentence
from tests.evals.test_claims import TODAY, cache_with_pages, cited_run, sig

NOW = datetime(2026, 11, 25, tzinfo=timezone.utc)


def two_sentence_run():
    """The opportunity has one source on its page (so the old, per-opportunity check passes it), but its second
    sentence cites only a source whose quote is not on its page: only the claim-level check sees that."""
    run = cited_run()
    o = run.opportunities[0]
    o.sources = [run.signals[0].source, run.signals[1].source]
    o.whats_happening_cited = [CitedSentence(sentence="X3 launches at Home Depot.", signal_ids=["a"]),
                               CitedSentence(sentence="The X3 costs $499.", signal_ids=["b"])]
    return run


def test_offline_evals_find_what_the_old_evaluator_misses(tmp_path):
    res = offline_evals([two_sentence_run()], cache_with_pages(tmp_path), reviews=[], today=TODAY)
    [c] = res["companies"]
    assert c["old"]["verified_on_page"] == 1 and c["old"]["total"] == 2  # old: 1 of 2 sources found
    assert c["new"]["claims"] == 2 and c["new"]["claims_supported_on_page"] == 1
    # the old check passes the opportunity (one source verified); the new one names the sentence that fails
    assert [m["sentence"] for m in c["missed_by_old"]] == ["The X3 costs $499."]
    assert c["missed_by_old"][0]["severity"] == "fail"  # the page loaded and the quote is not on it


def test_unverifiable_claims_are_flagged_for_a_look_not_counted_as_failures(tmp_path):
    run = two_sentence_run()
    cache = cache_with_pages(tmp_path)
    run.signals[1].source.url = "https://p.example/c"  # sentence 2 now cites a page that is not cached
    run.opportunities[0].sources = [run.signals[0].source, run.signals[1].source]
    [c] = offline_evals([run], cache, reviews=[], today=TODAY)["companies"]
    assert [(m["severity"], m["why"]) for m in c["missed_by_old"]] == [("check", "its cited page could not be checked")]
    md = render_offline_report(offline_evals([run], cache, reviews=[], today=TODAY))
    assert "Real failures: 0" in md and "Needs a look: 1" in md


def test_report_has_every_metric_examples_and_labels_its_limits(tmp_path):
    reviews = [{"run_id": "navimow-1", "opportunity_id": "opp-1", "verdict": "approve", "grade": 3,
                "reason_code": "good", "id": 1}]
    res = offline_evals([cited_run()], cache_with_pages(tmp_path), reviews=reviews, today=TODAY, holdout=["Acme"])
    md = render_offline_report(res)
    for heading in ("## Old vs new evaluator", "## 1. Claim checks", "## 4. Ranking", "## 6. Volume estimates",
                    "## 7. Cost and latency", "## Not measured yet"):
        assert heading in md
    assert "https://p.example/b" in md  # a failure example with its URL
    assert "Holdout: Acme" in md and "nDCG@5" in md
    assert "LLM support judge" in md and "campaign recall" in md.lower()  # what this offline slice does not cover


def test_cli_evals_writes_the_offline_report_and_keeps_eval_working(tmp_path, monkeypatch, capsys):
    from flowscout import cli, service
    from flowscout.storage import save_run
    from tests.test_cli import _deps

    deps = _deps(tmp_path)
    save_run(deps.conn, cited_run())
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    monkeypatch.setattr("flowscout.config.OUTPUTS_DIR", tmp_path / "out")
    assert cli.main(["evals"]) == 0
    assert (tmp_path / "out" / "evals" / "offline-report.md").exists()
    assert cli.main(["eval", "navimow-1", "--no-llm"]) == 0  # the old command still works
