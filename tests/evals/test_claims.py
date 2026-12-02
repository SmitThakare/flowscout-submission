"""Claim-level checks: each "What's happening" sentence with the sources it cites, checked against cached pages."""
from datetime import date, datetime, timezone

from flowscout.cache import PageCache
from flowscout.evals.claims import claim_checks, claims
from flowscout.models import CitedSentence, Signal, Source
from tests.test_render import make_run

TODAY = date(2026, 11, 25)
NOW = datetime(2026, 11, 25, tzinfo=timezone.utc)


def sig(sid, url, quote, d=date(2026, 11, 1)):
    return Signal(id=sid, claim="c", channel="press", touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url=url, date=d, quote=quote, verified_via="fetched"))


def cited_run():
    """One opportunity with four sentences: on-page quote, quote missing from page, undated + uncached, no citation."""
    run = make_run(1)
    run.signals = [sig("a", "https://p.example/a", "X3 launches at Home Depot"),
                   sig("b", "https://p.example/b", "Price drops to 499 dollars"),
                   sig("c", "https://p.example/c", "Booth at CES in January", d=None),
                   sig("old", "https://p.example/old", "Old launch news", d=date(2024, 1, 1))]
    o = run.opportunities[0]
    o.whats_happening_cited = [
        CitedSentence(sentence="X3 launches at Home Depot.", signal_ids=["a"]),
        CitedSentence(sentence="The X3 costs $499.", signal_ids=["b", "old"]),
        CitedSentence(sentence="Navimow shows at CES.", signal_ids=["c"]),
        CitedSentence(sentence="Navimow is the leading brand.", signal_ids=[]),
    ]
    return run


def cache_with_pages(tmp_path):
    cache = PageCache(tmp_path / "c")
    body = " Navigation, cookie notice and other page text." * 12  # real pages are longer than the thin-page floor
    cache.put("https://p.example/a", 200, "Today the X3 launches at Home Depot nationwide." + body, NOW)
    cache.put("https://p.example/b", 200, "A page about something else entirely." + body, NOW)
    cache.put("https://p.example/old", 404, "", NOW)
    return cache  # /c is not cached at all


def test_a_thin_page_is_unavailable_and_a_reworded_quote_is_not_called_missing(tmp_path):
    run = cited_run()
    run.signals[1].source.quote = "Navimow pricing update: the X3 price drops sharply to 499 dollars"
    cache = PageCache(tmp_path / "c")
    cache.put("https://p.example/a", 200, "Watch on YouTube. Sign in.", NOW)  # a 26-character shell, not the content
    # every key word of quote b is on the page, in a different layout: reworded, not missing
    cache.put("https://p.example/b", 200, "Navimow | Pricing update | " + "filler text " * 60
              + "the X3 price - drops sharply - to 499 dollars", NOW)
    rep = claim_checks(run, cache, today=TODAY)
    assert rep.quote_found == 0 and rep.quote_missing == 0 and rep.quote_reworded == 1
    assert {f.kind for f in rep.failures if f.url == "https://p.example/a"} == {"page_unavailable"}


def test_a_short_quote_is_never_softened_to_reworded():
    from flowscout.evals.claims import key_word_share
    page = "Navimow " + "unrelated page text " * 40
    assert key_word_share("Navimow wins", page) == 0.0  # one key word on the page is not evidence of layout drift


def test_claims_are_cited_sentences_with_their_sources():
    cs = claims(cited_run())
    assert [c.sentence for c in cs][:2] == ["X3 launches at Home Depot.", "The X3 costs $499."]
    assert [s.url for s in cs[1].sources] == ["https://p.example/b", "https://p.example/old"]
    assert cs[3].sources == [] and all(c.per_sentence for c in cs)


def test_an_older_run_without_cited_sentences_still_gives_one_claim_per_opportunity():
    run = make_run(2)
    for o in run.opportunities:
        o.whats_happening_cited = []
    cs = claims(run)
    assert len(cs) == 2 and not cs[0].per_sentence
    assert cs[0].sentence == run.opportunities[0].whats_happening and cs[0].sources == run.opportunities[0].sources


def test_claim_checks_count_each_failure_kind(tmp_path):
    rep = claim_checks(cited_run(), cache_with_pages(tmp_path), today=TODAY)
    assert rep.claims == 4 and rep.claims_with_citation == 3
    assert rep.pairs == 4  # a, b, old, c
    assert rep.quote_found == 1  # only a
    assert rep.page_unavailable == 2  # old (404) and c (not cached): never counted as "quote missing"
    assert rep.quote_missing == 1  # b
    assert rep.url_loaded == 2 and rep.undated == 1 and rep.stale == 1
    assert rep.claims_supported_on_page == 1  # only the first sentence has a source whose quote is on its page
    kinds = {f.kind for f in rep.failures}
    assert kinds == {"no_citation", "quote_missing", "page_unavailable", "undated", "stale", "no_source_on_page"}
    missing = next(f for f in rep.failures if f.kind == "quote_missing")
    assert missing.url == "https://p.example/b" and missing.sentence == "The X3 costs $499."
