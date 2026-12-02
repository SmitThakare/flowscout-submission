from datetime import date, datetime, timezone

import pytest

from flowscout.cache import PageCache
from flowscout.fetch import fetch_page
from flowscout.models import Signal, Source
from flowscout.nodes.source_check import (
    ConflictPair, Conflicts, SupportVerdict, after_source_check, check_signal, date_in_texts, detect_conflicts,
    source_check,
)
from tests.fakes import FakeLLM

TODAY = date(2026, 11, 22)
NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)
OK = SupportVerdict(supports=True, reason="ok")


def sig(id="retail-0", quote="X3 launches at Home Depot on October 1, 2026", url="https://a/p", d=date(2026, 10, 1),
        channel="retail", confidence="high", claim="X3 launches"):
    return Signal(id=id, claim=claim, channel=channel, touchpoint="shelf", controlled_by="brand",
                  confidence=confidence, source=Source(url=url, date=d, quote=quote))


@pytest.fixture
def deps(make_deps, tmp_path):
    def _make(llm):
        d = make_deps(llm)
        d.cache = PageCache(tmp_path)
        return d
    return _make


def llm(*verdicts):
    return FakeLLM(parse_responses={"SupportVerdict": list(verdicts) or [OK],
                                    "Conflicts": [Conflicts(pairs=[]) for _ in range(5)]})


def test_fetched_tier_when_quote_on_page(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "News: X3 launches at Home Depot on October 1, 2026 today.", NOW)
    assert check_signal(sig(), d, TODAY).source.verified_via == "fetched"


def test_heading_only_quote_matches_full_text(deps):
    import httpx
    d = deps(llm())
    html = "<html><body><h1>X3 Launches At Home Depot On October 1, 2026</h1><p>" + "Body paragraph text. " * 40 + "</p></body></html>"
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=html)))
    d.offline = False
    page = fetch_page("https://a/p", d.cache, client=client)
    assert "launches at home depot" not in page.text.lower()  # trafilatura dropped the heading
    assert "X3 Launches At Home Depot On October 1, 2026" in page.full_text
    d.offline = True
    assert check_signal(sig(), d, TODAY).source.verified_via == "fetched"


def test_old_cache_file_without_full_text_loads(tmp_path):
    import json
    cache = PageCache(tmp_path)
    p = cache.put("https://a/p", 200, "t", NOW)
    path = cache._path("https://a/p")
    data = json.loads(path.read_text())
    del data["full_text"]
    path.write_text(json.dumps(data))
    assert cache.get("https://a/p").full_text == "" and p.full_text == ""


def test_search_citation_tier_when_page_403(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 403, "", NOW)
    assert check_signal(sig(), d, TODAY).source.verified_via == "search_citation"


def test_archive_tier_preferred_over_search_citation(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 403, "", NOW)
    d.cache.put("archive:https://a/p", 200, "https://web.archive.org/x", NOW)
    d.cache.put("https://web.archive.org/x", 200, "X3 launches at Home Depot on October 1, 2026", NOW)
    assert check_signal(sig(), d, TODAY).source.verified_via == "archive"


def test_quote_with_smart_quotes_matches(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "It’s “X3”  launches\nat Home Depot &amp; more", NOW)
    out = check_signal(sig(quote="It's \"X3\" launches at Home Depot & more"), d, TODAY)
    assert out.source.verified_via == "fetched"


def test_loaded_page_missing_quote_is_low_with_error(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "completely different page", NOW)
    errors = []
    out = check_signal(sig(), d, TODAY, errors)
    assert out.source.verified_via == "search_citation" and out.confidence == "low"
    assert errors == ["source_check:quote_absent:retail-0"]


def test_blocked_page_keeps_confidence(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 403, "", NOW)
    errors = []
    out = check_signal(sig(), d, TODAY, errors)
    assert out.confidence == "high" and errors == []


def test_judge_prompt_names_company_and_parent(deps):
    from flowscout.models import Company
    f = llm()
    d = deps(f)
    d.cache.put("https://a/p", 403, "", NOW)
    co = Company(input="N", name="Navimow", domain=None, parent="Segway", segment="S")
    check_signal(sig(), d, TODAY, None, co)
    assert "Navimow" in f.calls[0]["user"] and "Segway" in f.calls[0]["user"]


def test_judge_rejects_unsupported_claim(deps):
    d = deps(llm(SupportVerdict(supports=False, reason="no")))
    assert check_signal(sig(), d, TODAY) is None


def test_judge_error_keeps_signal_low_and_logs(deps):
    d = deps(FakeLLM())  # no SupportVerdict queued -> raises
    errors = []
    out = check_signal(sig(), d, TODAY, errors)
    assert out.confidence == "low"
    assert errors[0].startswith("source_check:judge:retail-0:")


def test_undated_signal_is_background_low_confidence(deps):
    out = check_signal(sig(d=None), deps(llm()), TODAY)
    assert out.background is True and out.confidence == "low" and out.source.date is None


def test_old_signal_marked_background(deps):
    out = check_signal(sig(d=date(2025, 10, 18), quote="Launched 2025-10-18 at Home Depot"), deps(llm()), TODAY)
    assert out.background is True and out.confidence == "high"


def test_thin_channel_retried_twice_then_low_evidence(deps):
    state = {"raw_signals": [sig()], "retries": 0}
    d = deps(llm(OK, OK, OK))
    routes = []
    for _ in range(3):
        out = source_check(state, d, today=TODAY)
        routes.append(after_source_check(out))
        state = {**state, **out, "raw_signals": []}  # research finds nothing new
        if routes[-1] == "touchpoints":
            break
    assert routes == ["research", "research", "touchpoints"]
    assert state["retry_channels"] == [] and "retail" in state["low_evidence_channels"]
    assert state["retries"] == 2


def test_conflict_call_failure_is_logged(deps):
    f = FakeLLM(parse_responses={"SupportVerdict": [OK, OK]})
    state = {"raw_signals": [sig("retail-0"), sig("retail-1", quote="other")], "retries": 0}
    out = source_check(state, deps(f), today=TODAY)
    assert len(out["signals"]) == 2
    assert any(e.startswith("source_check:conflicts:") for e in out["errors"])


def test_healthy_channel_not_retried(deps):
    state = {"raw_signals": [sig("retail-0"), sig("retail-1", quote="other quote, Oct 1, 2026")], "retries": 0}
    out = source_check(state, deps(llm(OK, OK)), today=TODAY)
    assert out["retry_channels"] == [] and out["low_evidence_channels"] == []
    assert len(out["signals"]) == 2


def test_retry_merges_and_dedupes(deps):
    state = {"signals": [sig("retail-0")],
             "raw_signals": [sig("retail-r1-0"), sig("retail-r1-1", quote="Second Quote, 1 October 2026")],
             "retry_channels": ["retail"], "retries": 1, "low_evidence_channels": ["other"]}
    out = source_check(state, deps(llm(OK, OK)), today=TODAY)
    assert [s.id for s in out["signals"]] == ["retail-0", "retail-r1-1"]
    assert out["retry_channels"] == [] and out["low_evidence_channels"] == ["other"]


def test_conflict_marks_both_and_keeps_both(deps):
    a, b = sig("a", claim="price $5"), sig("b", claim="price $9", confidence="medium")
    pairs = Conflicts(pairs=[ConflictPair(a="a", b="b"), ConflictPair(a="a", b="zzz")])
    out = detect_conflicts([a, b], deps(FakeLLM(parse_responses={"Conflicts": [pairs]})))
    assert len(out) == 2 and all(s.conflict for s in out)
    assert out[0].conflict_with == ["b"] and out[1].conflict_with == ["a"]
    assert out[0].confidence == "medium" and out[1].confidence == "low"


def test_conflicts_skipped_under_two_signals(deps):
    f = FakeLLM()
    only = sig()
    assert detect_conflicts([only], deps(f)) == [only]
    assert f.calls == []


def test_date_found_in_quote_formats_is_kept(deps):
    for q in ["out 2026-10-01 now", "on October 1, 2026", "on Oct 1, 2026", "on 1 October 2026",
              "in October 2026", "on Oct. 1, 2026", "on October 01, 2026"]:
        d = deps(llm())
        d.cache.put("https://a/p", 403, "", NOW)
        errors = []
        out = check_signal(sig(quote=q), d, TODAY, errors)
        assert out.source.date == date(2026, 10, 1), q
        assert errors == [], q


def test_date_found_on_cached_page_is_kept(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "Posted October 1, 2026. X3 launches at Home Depot", NOW,
                full_text="Posted October 1, 2026. X3 launches at Home Depot")
    out = check_signal(sig(quote="X3 launches at Home Depot"), d, TODAY)
    assert out.source.date == date(2026, 10, 1) and not out.background


def test_unverified_date_becomes_undated_never_invented(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "X3 launches at Home Depot. Posted October 11, 2026. 11 October 2026", NOW)
    errors = []
    out = check_signal(sig(quote="X3 launches at Home Depot"), d, TODAY, errors)
    assert out.source.date is None and out.background is True and out.confidence == "low"
    assert "source_check:date_unverified:retail-0" in errors


def test_cache_read_error_treated_as_no_page(deps, monkeypatch):
    import flowscout.nodes.source_check as sc
    d = deps(llm())

    def boom(*a, **k):
        raise OSError("disk gone")
    monkeypatch.setattr(sc, "fetch_page", boom)
    errors = []
    out = check_signal(sig(), d, TODAY, errors)
    assert out.source.verified_via == "search_citation"
    assert "source_check:fetch:retail-0: disk gone" in errors


def test_source_check_survives_fetch_errors(deps, monkeypatch):
    import flowscout.nodes.source_check as sc
    monkeypatch.setattr(sc, "fetch_archive", lambda *a, **k: (_ for _ in ()).throw(ValueError("bad json")))
    out = source_check({"raw_signals": [sig()], "retries": 0}, deps(llm()), today=TODAY)
    assert len(out["signals"]) == 1
    assert any(e.startswith("source_check:fetch:retail-0:") for e in out["errors"])


def test_judge_gets_title_and_host_and_may_accept_brand_from_them(deps):
    from flowscout.models import Company
    f = llm()
    d = deps(f)
    d.cache.put("https://navimow.segway.com/news", 403, "", NOW)
    s = sig(url="https://navimow.segway.com/news")
    s.source.title = "Navimow X3 launch"
    co = Company(input="N", name="Navimow", domain=None, parent="Segway", segment="S")
    check_signal(s, d, TODAY, None, co)
    call = f.calls[0]
    assert "Page title: Navimow X3 launch" in call["user"]
    assert "Site: navimow.segway.com" in call["user"]
    assert "page title or site" in call["system"]
    assert "does not support" in call["system"]


def test_raw_duplicates_of_merged_signals_skip_the_judge(deps):
    f = llm(OK)
    state = {"signals": [sig("retail-0")],
             "raw_signals": [sig("retail-r1-0"), sig("retail-r1-1"),
                             sig("retail-r1-2", quote="Second Quote, 1 October 2026")],
             "retry_channels": ["retail"], "retries": 1}
    out = source_check(state, deps(f), today=TODAY)
    assert [c["schema"] for c in f.calls].count("SupportVerdict") == 1
    assert [s.id for s in out["signals"]] == ["retail-0", "retail-r1-2"]


@pytest.mark.parametrize("url,weak", [
    ("https://www.linkedin.com/in/louis-hoffmann/", True),
    ("https://www.dealnews.com/Segway-Navimow-i110/21853240.html", True),
    ("https://dealspotr.com/promo-codes/navimow.com", True),
    ("https://www.retailmenot.com/view/navimow.com", True),
    ("https://www.linkedin.com/company/segway-navimow/", False),
    ("https://www.prnewswire.com/news-releases/x.html", False),
])
def test_weak_source_detection(url, weak):
    from flowscout.scoring import is_weak_source
    assert is_weak_source(url) is weak


def test_weak_source_penalised_one_confidence_level(deps):
    d = deps(llm(OK, OK))
    url = "https://www.linkedin.com/in/someone/"
    d.cache.put(url, 200, "News: X3 launches at Home Depot on October 1, 2026 today.", NOW)
    errors: list[str] = []
    out = check_signal(sig(url=url), d, TODAY, errors)
    assert out.confidence == "medium"
    assert "source_check:weak_source:retail-0" in errors
    d.cache.put("https://a/p", 200, "News: X3 launches at Home Depot on October 1, 2026 today.", NOW)
    assert check_signal(sig(), d, TODAY).confidence == "high"


# ------------------------------------------------------------------ date provenance

def test_verified_stated_date_has_basis_stated(deps):
    out = check_signal(sig(), deps(llm()), TODAY)
    assert out.source.date == date(2026, 10, 1) and out.source.date_basis == "stated"


def test_undated_signal_gets_page_published_date(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "X3 launches at Home Depot", NOW, published=date(2026, 9, 14))
    out = check_signal(sig(d=None, quote="X3 launches at Home Depot"), d, TODAY)
    assert out.source.date == date(2026, 9, 14) and out.source.date_basis == "page_published"
    assert not out.background and out.confidence == "high"


def test_unverified_stated_date_replaced_by_page_date(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "X3 launches at Home Depot", NOW, published=date(2026, 9, 14))
    errors = []
    out = check_signal(sig(quote="X3 launches at Home Depot"), d, TODAY, errors)
    assert out.source.date == date(2026, 9, 14) and out.source.date_basis == "page_published"
    assert "source_check:date_unverified:retail-0" in errors


def test_url_date_fallback_when_page_has_none(deps):
    d = deps(llm())
    url = "https://ope-plus.com/2026/05/30/navimow-x3/"
    d.cache.put(url, 403, "", NOW)
    out = check_signal(sig(d=None, url=url, quote="Navimow X3 shown"), d, TODAY)
    assert out.source.date == date(2026, 5, 30) and out.source.date_basis == "url"


def test_page_date_preferred_over_url_date(deps):
    d = deps(llm())
    url = "https://ope-plus.com/2026/05/30/navimow-x3/"
    d.cache.put(url, 200, "Navimow X3 shown", NOW, published=date(2026, 6, 2))
    out = check_signal(sig(d=None, url=url, quote="Navimow X3 shown"), d, TODAY)
    assert out.source.date == date(2026, 6, 2) and out.source.date_basis == "page_published"


def test_future_page_or_url_date_is_ignored(deps):
    d = deps(llm())
    url = "https://example.com/2027/01/15/preview"
    d.cache.put(url, 200, "Navimow X3 shown", NOW, published=date(2026, 12, 25))
    out = check_signal(sig(d=None, url=url, quote="Navimow X3 shown"), d, TODAY)
    assert out.source.date is None and out.source.date_basis == "none"
    assert out.background is True and out.confidence == "low"


def test_today_is_never_used_as_a_date(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "X3 launches at Home Depot", NOW)  # no published date, no URL date
    out = check_signal(sig(d=None, quote="X3 launches at Home Depot"), d, TODAY)
    assert out.source.date is None and out.source.date_basis == "none"


def test_stale_page_date_source_becomes_background(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 200, "X3 launches at Home Depot", NOW, published=date(2025, 5, 30))
    out = check_signal(sig(d=None, quote="X3 launches at Home Depot"), d, TODAY)
    assert out.source.date == date(2025, 5, 30) and out.background is True


def test_archive_page_published_used_when_live_page_blocked(deps):
    d = deps(llm())
    d.cache.put("https://a/p", 403, "", NOW)
    d.cache.put("archive:https://a/p", 200, "https://web.archive.org/x", NOW)
    d.cache.put("https://web.archive.org/x", 200, "X3 launches at Home Depot", NOW, published=date(2026, 8, 8))
    out = check_signal(sig(d=None, quote="X3 launches at Home Depot"), d, TODAY)
    assert out.source.date == date(2026, 8, 8) and out.source.date_basis == "page_published"


def test_source_without_date_basis_loads_as_none():
    s = Source.model_validate({"url": "https://a/p", "date": "2026-10-01", "quote": "q"})
    assert s.date_basis == "none"


# ------------------------------------------------------------------ fix round 1: date/claim consistency

BF_QUOTE = "From November 4th 2026, save up to $500 on Navimow X3 during Black Friday 2026"


def test_ordinal_dates_verify():
    for text in ("From November 4th 2026, save", "4th November 2026", "Nov. 4th, 2026", "the 4th of November 2026"):
        assert date_in_texts(date(2026, 11, 4), [text]), text


def test_black_friday_ordinal_date_verifies_as_stated(deps):
    d = deps(llm())
    d.cache.put("https://navimow.com/pages/black-friday", 200, BF_QUOTE, NOW, published=date(2025, 11, 5))
    out = check_signal(sig(url="https://navimow.com/pages/black-friday", quote=BF_QUOTE, d=date(2026, 11, 4)),
                       d, TODAY)
    assert out.source.date == date(2026, 11, 4) and out.source.date_basis == "stated"


def test_fallback_older_than_stated_year_is_rejected(deps):
    d = deps(llm())
    url = "https://navimow.com/pages/black-friday"
    d.cache.put(url, 200, BF_QUOTE, NOW, published=date(2025, 11, 5))  # Shopify page creation date
    out = check_signal(sig(url=url, quote=BF_QUOTE, d=None, claim="Black Friday 2026 sale"), d, TODAY)
    assert out.source.date is None and out.source.date_basis == "none" and out.background is True


def test_url_date_older_than_stated_year_is_rejected(deps):
    d = deps(llm())
    url = "https://blog.example.com/2025/05/30/navimow"
    d.cache.put(url, 403, "", NOW)
    out = check_signal(sig(url=url, quote="The 2026 Navimow lineup", d=None), d, TODAY)
    assert out.source.date is None and out.source.date_basis == "none"


def test_recap_of_old_event_stays_background_despite_newer_page_date(deps):
    d = deps(llm())
    q = "At Equip Expo 2024, Navimow showed its commercial mower"
    d.cache.put("https://a/p", 200, q, NOW, published=date(2026, 9, 1))
    out = check_signal(sig(quote=q, d=None, claim="Navimow exhibited at Equip Expo 2024"), d, TODAY)
    assert out.source.date == date(2026, 9, 1) and out.source.date_basis == "page_published"
    assert out.background is True


def test_failed_model_date_is_background_even_with_newer_page_date(deps):
    d = deps(llm())
    q = "Navimow showed its commercial mower at Equip Expo"
    d.cache.put("https://a/p", 200, q, NOW, published=date(2026, 9, 1))
    errors = []
    out = check_signal(sig(quote=q, d=date(2024, 10, 16)), d, TODAY, errors)
    assert out.source.date == date(2026, 9, 1) and out.background is True
    assert "source_check:date_unverified:retail-0" in errors


def test_url_month_basis(deps):
    d = deps(llm())
    url = "https://blog.example.com/2026/05/navimow"
    d.cache.put(url, 403, "", NOW)
    out = check_signal(sig(url=url, quote="Navimow X3 shown", d=None), d, TODAY)
    assert out.source.date == date(2026, 5, 1) and out.source.date_basis == "url_month"
