"""Shipping gate: a claim shown in the plan needs one cited source with (1) the quote found on the page or its archive
copy, (2) a date within 12 months, and (3) a judge verdict "supported". Other claims move to the idea's "Unverified"
list and don't count in scoring; an idea left with no supported claim is flagged."""
from datetime import date

from flowscout.evals import labels as lb
from flowscout.gate import gate_run
from flowscout.models import CitedSentence, Signal, Source
from tests.test_render import make_run

TODAY = date(2026, 11, 29)


def sig(sid, url, d=date(2026, 10, 1), via="fetched", unverified=False):
    return Signal(id=sid, claim="c", channel="press", touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url=url, date=d, quote="q", verified_via=via, unverified=unverified))


def setup():
    run = make_run(2)
    run.signals = [sig("ok", "https://navimow.com/a"), sig("old", "https://navimow.com/old", d=date(2025, 6, 1)),
                   sig("snip", "https://news.example/s", via="search_citation"),
                   sig("bad", "https://news.example/b")]
    o = sorted(run.opportunities, key=lambda o: o.rank)[0]
    o.whats_happening_cited = [CitedSentence(sentence="A is true.", signal_ids=["ok"]),
                               CitedSentence(sentence="B is old.", signal_ids=["old"]),
                               CitedSentence(sentence="C is a snippet.", signal_ids=["snip"]),
                               CitedSentence(sentence="D is unsupported.", signal_ids=["bad"])]
    o.whats_happening = " ".join(c.sentence for c in o.whats_happening_cited)
    o.signal_ids = ["ok", "old", "snip", "bad"]
    o.sources = [s.source for s in run.signals]
    rid = run.meta.run_id
    supported = {lb.claim_key(rid, o.id, "A is true.", "https://navimow.com/a"): True,
                 lb.claim_key(rid, o.id, "B is old.", "https://navimow.com/old"): True,
                 lb.claim_key(rid, o.id, "C is a snippet.", "https://news.example/s"): True,
                 lb.claim_key(rid, o.id, "D is unsupported.", "https://news.example/b"): False}
    return run, o, supported


def test_only_claims_passing_all_three_checks_ship():
    run, o, supported = setup()
    gated, stats = gate_run(run, supported, TODAY)
    g = next(x for x in gated.opportunities if x.id == o.id)
    assert [c.sentence for c in g.whats_happening_cited] == ["A is true."]
    assert [c.sentence for c in g.unverified_cited] == ["B is old.", "C is a snippet.", "D is unsupported."]
    assert g.whats_happening == "A is true."
    assert stats["moved"] >= 3 and stats["claims"] >= 4  # the other idea (no verdict) moves too


def test_unverified_claims_dont_count_in_scoring():
    run, o, supported = setup()
    gated, _ = gate_run(run, supported, TODAY)
    g = next(x for x in gated.opportunities if x.id == o.id)
    assert [s.url for s in g.sources] == ["https://navimow.com/a"] and g.signal_ids == ["ok"]


def test_an_idea_with_no_supported_claim_is_flagged():
    run, o, supported = setup()
    supported = {k: False for k in supported}
    gated, stats = gate_run(run, supported, TODAY)
    g = next(x for x in gated.opportunities if x.id == o.id)
    assert g.no_support and g.whats_happening_cited == [] and o.id in stats["no_support"]


def test_a_claim_without_a_verdict_is_unverified():
    run, o, _ = setup()
    gated, _ = gate_run(run, {}, TODAY)
    g = next(x for x in gated.opportunities if x.id == o.id)
    assert g.whats_happening_cited == [] and g.no_support


def test_the_page_shows_unverified_claims_folded_and_drops_no_support_ideas(tmp_path):
    from tests.test_account_page import account_run, page
    run = account_run()
    top = sorted(run.opportunities, key=lambda o: o.rank)[0]
    top.unverified_cited = [CitedSentence(sentence="D is unsupported.", signal_ids=[])]
    html = page(tmp_path, run)
    assert "Unverified (not counted)" in html and "D is unsupported." in html
    top.no_support = True  # no claim left: the idea is dropped from the plan (tests/test_tiers.py)
    (tmp_path / "b").mkdir()
    assert f'id="opp-{top.id}"' not in page(tmp_path / "b", run)


def test_an_overstated_claim_does_not_ship_even_when_supported():
    run, o, supported = setup()
    rid = run.meta.run_id
    overstated = {lb.claim_key(rid, o.id, "A is true.", "https://navimow.com/a"): True}
    gated, stats = gate_run(run, supported, TODAY, overstated=overstated)
    g = next(x for x in gated.opportunities if x.id == o.id)
    assert g.whats_happening_cited == [] and g.no_support
    assert "A is true." in [c.sentence for c in g.unverified_cited]


def _undated_run(url, fetched_days_ago):
    from datetime import datetime, timedelta
    run, o, _ = setup()
    run.company.domain = "navimow.com"
    run.signals.append(sig("live", url, d=None))
    o.whats_happening_cited = [CitedSentence(sentence="E is on the product page.", signal_ids=["live"])]
    o.signal_ids = ["live"]
    supported = {lb.claim_key(run.meta.run_id, o.id, "E is on the product page.", url): True}
    fetched = {url: datetime(2026, 11, 29) - timedelta(days=fetched_days_ago)}
    return run, o, supported, fetched


def test_an_undated_own_domain_page_fetched_in_the_last_30_days_counts_as_a_live_page():
    run, o, supported, fetched = _undated_run("https://navimow.com/products/x4", 2)
    gated, _ = gate_run(run, supported, TODAY, fetched=fetched)
    g = next(x for x in gated.opportunities if x.id == o.id)
    assert [c.sentence for c in g.whats_happening_cited] == ["E is on the product page."]
    live = next(s for s in gated.signals if s.id == "live").source
    assert live.date_basis == "live_page" and live.date == date(2026, 11, 27)  # the fetch date, for timing only
    from flowscout.render.markdown import date_label
    assert date_label(live) == "live page, undated"


def test_an_undated_own_page_fetched_long_ago_or_an_undated_third_party_page_still_fails():
    run, o, supported, fetched = _undated_run("https://navimow.com/products/x4", 45)
    g = next(x for x in gate_run(run, supported, TODAY, fetched=fetched)[0].opportunities if x.id == o.id)
    assert g.no_support
    run, o, supported, fetched = _undated_run("https://reseller.example/navimow", 2)
    g = next(x for x in gate_run(run, supported, TODAY, fetched=fetched)[0].opportunities if x.id == o.id)
    assert g.no_support


def test_ideas_with_no_shipped_claim_rank_after_every_supported_idea():
    from types import SimpleNamespace

    from flowscout.nodes.rank import rank
    run, o, supported = setup()
    gated, _ = gate_run(run, {k: False for k in supported}, TODAY)
    opps = [x if x.id == o.id else x.model_copy(update={"no_support": False}) for x in gated.opportunities]
    state = {"company": gated.company, "signals": gated.signals, "campaigns": [], "roster": [], "opportunities": opps}
    ranked = sorted(rank(state, SimpleNamespace(segment=None), today=TODAY)["opportunities"], key=lambda x: x.rank)
    assert ranked[-1].id == o.id and ranked[-1].no_support


def test_the_sources_menu_dates_each_source_and_labels_live_pages(tmp_path):
    from tests.test_account_page import account_run, page
    run = account_run()
    top = sorted(run.opportunities, key=lambda o: o.rank)[0]
    sid = (top.whats_happening_cited[0].signal_ids if top.whats_happening_cited else top.signal_ids)[0]
    sg = next(s for s in run.signals if s.id == sid)
    sg.source = sg.source.model_copy(update={"date_basis": "live_page"})
    assert "live page, undated" in page(tmp_path, run)
