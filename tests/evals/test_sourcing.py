from datetime import date, datetime, timezone

import pytest

from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.evals.sourcing import Entailment, Statements, citation_eval, sourcing_eval
from flowscout.models import Source
from flowscout.segments import load_active_segment
from flowscout.storage import connect
from tests.fakes import FakeLLM
from tests.test_render import make_run

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)
TODAY = date(2026, 11, 22)


def mk_deps(tmp_path, llm=None):
    return Deps(llm=llm or FakeLLM(), conn=connect(tmp_path / "t.db"), cache=PageCache(tmp_path / "c"),
                catalog=None, segment=load_active_segment(), offline=True)


def run_with(sources, n=1):
    run = make_run(n)
    for o in run.opportunities:
        o.sources = sources
    return run


def test_sourcing_counts_tiers_and_missing(tmp_path):
    deps = mk_deps(tmp_path)
    deps.cache.put("https://a.example/1", 200, "Robot mower X3 launches today", NOW)
    deps.cache.put("https://a.example/2", 200, "short", NOW, full_text="Big sale &amp; free shipping")
    deps.cache.put("https://a.example/3", 200, "nothing relevant here", NOW)
    srcs = [Source(url="https://a.example/1", date=TODAY, quote="X3 launches", verified_via="fetched"),
            Source(url="https://a.example/2", date=date(2025, 1, 1), quote="Big sale & free shipping",
                   verified_via="archive"),
            Source(url="https://a.example/3", date=None, quote="absent quote", verified_via="fetched")]
    r = sourcing_eval(run_with(srcs), deps, today=TODAY)
    assert (r.total, r.verified) == (3, 2)
    assert r.verified_pct == pytest.approx(66.7, abs=0.05)
    assert r.verified_on_page == 2 and r.by_tier == {"fetched": 1, "archive": 1}
    assert r.undated == 1 and r.stale == 1
    assert (r.cached_quote_missing, r.page_unavailable) == (1, 0)
    deps.conn.close()


def test_cached_error_page_is_unavailable_and_keeps_citation_credit(tmp_path):
    deps = mk_deps(tmp_path)
    deps.cache.put("https://blocked.example/p", 403, "", NOW)
    deps.cache.put("https://blocked.example/q", 403, "", NOW)
    srcs = [Source(url="https://blocked.example/p", date=TODAY, quote="q", verified_via="search_citation"),
            Source(url="https://blocked.example/q", date=TODAY, quote="q", verified_via="fetched")]
    r = sourcing_eval(run_with(srcs), deps, today=TODAY)
    assert (r.page_unavailable, r.cached_quote_missing) == (2, 0)
    assert r.verified == 1 and r.verified_on_page == 0 and r.by_tier == {"search_citation": 1}
    deps.conn.close()


def test_uncached_search_citation_counts_separately(tmp_path):
    deps = mk_deps(tmp_path)
    deps.cache.put("https://a.example/1", 200, "X3 launches", NOW)
    srcs = [Source(url="https://a.example/1", date=TODAY, quote="X3 launches", verified_via="fetched"),
            Source(url="https://blocked.example/p", date=TODAY, quote="q", verified_via="search_citation"),
            Source(url="https://nocache.example/p", date=TODAY, quote="q", verified_via="fetched")]
    r = sourcing_eval(run_with(srcs), deps, today=TODAY)
    assert r.verified == 2 and r.verified_on_page == 1
    assert r.by_tier == {"fetched": 1, "search_citation": 1}
    assert r.verified_on_page_pct == pytest.approx(33.3, abs=0.05)
    deps.conn.close()


def test_citation_recall_precision(tmp_path):
    llm = FakeLLM({"Statements": [Statements(items=["s one", "s two"])],
                   "Entailment": [Entailment(statement="s one", supported_by=[0]),
                                  Entailment(statement="s two", supported_by=[])]})
    srcs = [Source(url="https://a.example/1", date=TODAY, quote="q1"),
            Source(url="https://a.example/2", date=TODAY, quote="q2")]
    deps = mk_deps(tmp_path, llm)
    r = citation_eval(run_with(srcs), deps)
    assert r.recall == 0.5 and r.precision == 0.5 and r.failed == 0
    assert all(c["model"] == "claude-haiku-5-5" for c in llm.calls)
    deps.conn.close()


def test_citation_failure_recorded_not_crash(tmp_path):
    llm = FakeLLM({"Statements": [Statements(items=["s one"]), Statements(items=[])],
                   "Entailment": []})  # opp 1: Entailment missing -> error; opp 2: no statements
    deps = mk_deps(tmp_path, llm)
    r = citation_eval(run_with([Source(url="https://a.example/1", date=TODAY, quote="q")], n=2), deps)
    assert r.failed == 2 and r.recall is None and r.precision is None
    assert all("error" in p for p in r.per_opportunity)
    deps.conn.close()


def test_stale_split_background_and_zero_total_is_none(tmp_path):
    from flowscout.models import Signal
    deps = mk_deps(tmp_path)
    old = date(2024, 1, 1)
    srcs = [Source(url="https://bg.example/1", date=old, quote="q"),
            Source(url="https://old.example/1", date=old, quote="q")]
    run = run_with(srcs)
    run.signals = [Signal(id="s", claim="c", channel="x", touchpoint="t", controlled_by="brand",
                          source=srcs[0], confidence="high", background=True)]
    r = sourcing_eval(run, deps, today=TODAY)
    assert (r.stale, r.stale_background) == (1, 1)
    empty = sourcing_eval(make_run(0), deps, today=TODAY)
    assert empty.total == 0 and empty.verified_pct is None and empty.verified_on_page_pct is None
    deps.conn.close()


def test_report_leads_with_on_page_and_separates_citation_credit(tmp_path):
    from flowscout.evals.report import render_eval_report
    from flowscout.evals.ranking import ranking_eval
    deps = mk_deps(tmp_path)
    deps.cache.put("https://a.example/1", 200, "X3 launches", NOW)
    srcs = [Source(url="https://a.example/1", date=TODAY, quote="X3 launches", verified_via="fetched"),
            Source(url="https://blocked.example/p", date=TODAY, quote="q", verified_via="search_citation")]
    run = run_with(srcs)
    md = render_eval_report(sourcing_eval(run, deps, today=TODAY), None, ranking_eval([run], []), None, run.meta)
    sec = md.split("## Sourcing")[1]
    assert sec.index("verified on page") < sec.index("search citation only")
    assert "1/2 (50.0%)" in sec and "+1 verified by search citation only (no usable cached page)" in sec
    assert "Cached page available but quote not found: 0" in sec
    assert "No usable cached page: 1" in sec
    assert "background sources" in sec
    deps.conn.close()
