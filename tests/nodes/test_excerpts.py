"""Item 1: writers see ~1,500 characters of page around each verified quote (arXiv 2607.12257), not a 153-char
search snippet. Snippet-tier signals keep the snippet and are marked weaker."""
from datetime import date, datetime, timezone

from flowscout.cache import PageCache
from flowscout.excerpts import EXCERPT_CHARS, excerpt_around
from flowscout.models import Signal, Source
from flowscout.nodes.source_check import SupportVerdict, check_signal
from flowscout.nodes.touchpoints import _line
from tests.fakes import FakeLLM

TODAY = date(2026, 11, 22)
NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)
BEFORE = "Earlier paragraph about the company history and its dealers. " * 30
AFTER = " Later paragraph about pricing, availability and retail partners in Europe." * 30
PAGE = BEFORE + "News: X3 launches at Home Depot on October 1, 2026 with a new fit quiz." + AFTER


def sig(quote="X3 launches at Home Depot on October 1, 2026", url="https://a/p"):
    return Signal(id="retail-0", claim="X3 launches", channel="retail", touchpoint="shelf", controlled_by="brand",
                  confidence="high", source=Source(url=url, date=date(2026, 10, 1), quote=quote))


def test_excerpt_is_about_1500_chars_centred_on_the_quote():
    ex = excerpt_around("X3 launches at Home Depot on October 1, 2026", PAGE)
    assert "X3 launches at Home Depot on October 1, 2026" in ex
    assert EXCERPT_CHARS - 200 <= len(ex) <= EXCERPT_CHARS
    assert ex.index("X3 launches") > 300  # context before the quote, not only after


def test_excerpt_tolerates_markdown_and_line_breaks_in_the_quote():
    assert "X3 launches at Home Depot" in excerpt_around("**X3 launches**\n\nat Home Depot on October 1, 2026", PAGE)


def test_no_excerpt_when_the_quote_is_not_on_the_page():
    assert excerpt_around("Roomba ships to Mars", PAGE) is None


def test_source_check_attaches_an_excerpt_only_to_page_verified_signals(make_deps, tmp_path):
    llm = FakeLLM(parse_responses={"SupportVerdict": [SupportVerdict(supports=True, reason="ok")] * 2})
    d = make_deps(llm)
    d.cache = PageCache(tmp_path)
    d.cache.put("https://a/p", 200, PAGE, NOW)
    fetched = check_signal(sig(), d, TODAY)
    assert fetched.source.verified_via == "fetched" and "X3 launches at Home Depot" in fetched.source.excerpt
    snippet = check_signal(sig(url="https://not-cached/x"), d, TODAY)
    assert snippet.source.verified_via == "search_citation" and snippet.source.excerpt == ""


def test_writers_see_the_excerpt_and_snippets_are_marked_weaker():
    s = sig()
    s.source.verified_via, s.source.excerpt = "fetched", "…context X3 launches at Home Depot context…"
    line = _line(s)
    assert "[page excerpt]" in line and "context X3 launches" in line
    t = sig()
    t.source.verified_via = "search_citation"
    assert "[search snippet only, weaker]" in _line(t) and t.source.quote in _line(t)
