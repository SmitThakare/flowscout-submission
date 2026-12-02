"""Final-pass fixes (Step 1): weak sources background-only, unverified quotes excluded, unsourced numbers removed,
past events can't lead without a dated future trigger, benchmarks linked and never raised without a reason."""
from datetime import date, datetime, timezone

from flowscout.cache import PageCache
from flowscout.models import Signal, Source
from flowscout.nodes.source_check import SupportVerdict, check_signal
from flowscout.scoring import is_weak_source
from tests.fakes import FakeLLM

TODAY = date(2026, 11, 26)
NOW = datetime(2026, 11, 26, tzinfo=timezone.utc)
OK = SupportVerdict(supports=True, reason="ok")


def sig(url, quote="Navimow planned indoor and outdoor booths at the 2026 Equip Exposition", sid="events-1"):
    return Signal(id=sid, claim="Navimow at Equip Expo 2026", channel="events", touchpoint="booth",
                  controlled_by="brand", confidence="high", source=Source(url=url, date=date(2026, 10, 1), quote=quote))


def deps_with(make_deps, tmp_path, *pages):
    d = make_deps(FakeLLM(parse_responses={"SupportVerdict": [OK] * 5}))
    d.cache = PageCache(tmp_path)
    for url, text in pages:
        d.cache.put(url, 200, text, NOW)
    return d


# a. weak sources
def test_linkedin_social_and_aggregators_are_weak_but_brand_and_press_are_not():
    for url in ["https://www.linkedin.com/in/louis-hoffmann/", "https://www.linkedin.com/posts/navimow_equip-expo",
                "https://www.facebook.com/navimow/posts/1", "https://x.com/navimow/status/1",
                "https://www.instagram.com/p/abc/", "https://www.webull.ca/news-detail/14155611000964096",
                "https://www.jobilize.com/job/x"]:
        assert is_weak_source(url), url
    for url in ["https://navimow.com/pages/black-friday", "https://www.prnewswire.com/news-releases/x",
                "https://www.youtube.com/watch?v=abc", "https://www.techradar.com/x"]:
        assert not is_weak_source(url), url


def test_the_linkedin_equip_expo_source_is_background_only(make_deps, tmp_path):
    url = "https://www.linkedin.com/in/louis-hoffmann/"
    d = deps_with(make_deps, tmp_path, (url, "Navimow planned indoor and outdoor booths at the 2026 Equip Exposition. "
                                             + "Profile text. " * 60))
    out = check_signal(sig(url), d, TODAY)
    assert out.background is True  # can be context, never the support for a claim


# e. benchmarks
CASES = [("Waterpik", "https://www.flowcode.com/case-study/waterpik"),
         ("Welch's", "https://www.flowcode.com/case-study/welchs")]


def test_a_named_benchmark_gets_its_case_study_url_and_is_never_raised_without_a_reason():
    from flowscout.models import Assumption
    from flowscout.nodes.journeys import ground_benchmark

    a = ground_benchmark(Assumption(name="identify rate: Waterpik 76% benchmark, discounted to 35% for a booth",
                                    value=0.35, source_url=None, is_estimate=True), CASES)
    assert a.source_url == "https://www.flowcode.com/case-study/waterpik" and a.value == 0.35
    up = ground_benchmark(Assumption(name="identify rate: Welch's 5% conversion benchmark, adjusted to 10%",
                                     value=0.10, source_url=None, is_estimate=True), CASES)
    assert up.value == 0.05 and "held at the benchmark" in up.name
    why = ground_benchmark(Assumption(name="identify rate: Welch's 5% benchmark, raised to 10% because the code "
                                           "is the only way to claim the rebate", value=0.10, source_url=None,
                                      is_estimate=True), CASES)
    assert why.value == 0.10  # a stated reason keeps the higher rate
    plain = Assumption(name="model estimate: share who scan", value=0.2, source_url=None, is_estimate=True)
    assert ground_benchmark(plain, CASES) == plain


# b. quote not on its page or archive
def test_a_quote_missing_from_its_loaded_page_is_marked_unverified(make_deps, tmp_path):
    url = "https://news.example/equip"
    d = deps_with(make_deps, tmp_path, (url, "A page about something else entirely. " * 40))
    out = check_signal(sig(url), d, TODAY)
    assert out.source.verified_via == "search_citation" and out.source.unverified is True


def test_unverified_sources_score_nothing_and_sentences_backed_only_by_them_are_dropped():
    from flowscout.nodes.journeys import sentence_problem
    from flowscout.scoring import evidence_score
    good = Source(url="https://a.example/1", date=TODAY, quote="q", verified_via="fetched")
    bad = Source(url="https://b.example/2", date=TODAY, quote="q", verified_via="search_citation", unverified=True)
    assert evidence_score([bad]) == 0 and evidence_score([good, bad]) == 8
    by = {"g": sig("https://a.example/1", sid="g"), "u": sig("https://b.example/2", sid="u")}
    by["g"].source, by["u"].source = good, bad
    assert sentence_problem(["u"], by) == "unverified_only"
    assert sentence_problem(["g", "u"], by) is None
    assert sentence_problem(["w"], {"w": sig("https://www.linkedin.com/in/x/", sid="w")}) == "weak_only"
