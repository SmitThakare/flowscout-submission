"""Free, no-key sources: the brand's YouTube feed, newsroom feed and leadership page, and Google News."""
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from flowscout.models import Company, Signal, Source
from flowscout.nodes import free_sources as fs

TODAY = date(2026, 11, 24)
CO = Company(input="Navimow", name="Navimow", domain="navimow.com", parent="Ninebot Limited", segment="x")

HOME = """<html><head>
<link rel="alternate" type="application/atom+xml" href="/blogs/newsroom.atom">
</head><body>
<a href="https://www.youtube.com/@segwaynavimow">YouTube</a>
<a href="/pages/about-us">About us</a>
</body></html>"""
HANDLE = '<script>{"externalId":"UCqpApFeVsUs3tuXEkNuiskg"}</script>'
YOUTUBE = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/" xmlns:yt="http://www.youtube.com/xml/schemas/2015">
<entry><title>True Zero-Edge Mowing | H5 Pro at IFA Berlin 2026</title>
<link rel="alternate" href="https://www.youtube.com/watch?v=abc"/><published>2026-09-06T08:00:00+00:00</published>
<media:group><media:description>Meet the H5 Pro at IFA Berlin, Hall 22.</media:description></media:group></entry>
<entry><title>Old video</title><link rel="alternate" href="https://www.youtube.com/watch?v=old"/>
<published>2024-01-01T08:00:00+00:00</published></entry>
</feed>"""
NEWSROOM = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Segway Navimow and United Football League announce Owning the Turf</title>
<link rel="alternate" href="https://navimow.com/blogs/newsroom/ufl"/><published>2026-05-14T10:00:00-04:00</published>
<summary>The X4 series becomes the official robotic mower of the UFL.</summary></entry>
</feed>"""
NEWS = """<?xml version="1.0"?><rss><channel>
<item><title>Segway Navimow X430 Review - Gizmodo</title><link>https://news.google.com/rss/articles/x1</link>
<pubDate>Sun, 14 Jun 2026 07:00:00 GMT</pubDate><source url="https://gizmodo.com">Gizmodo</source></item>
<item><title>Ancient Navimow story - Old Paper</title><link>https://news.google.com/rss/articles/x2</link>
<pubDate>Mon, 01 Jan 2024 07:00:00 GMT</pubDate><source url="https://old.example">Old Paper</source></item>
</channel></rss>"""
ABOUT = "About Navimow\nLeadership\nCalvin Chen, President and CTO\nRyan Kong, General Manager, Europe Division\nOur mission"


class FakeWeb:
    def __init__(self, pages: dict[str, str], fail: set[str] = frozenset()):
        self.pages, self.fail, self.calls = pages, fail, []

    def __call__(self, url: str) -> str | None:
        self.calls.append(url)
        if any(f in url for f in self.fail):
            raise RuntimeError("network down")
        for key, body in self.pages.items():
            if key in url:
                return body
        return None


WEB = {"news.google.com": NEWS, "youtube.com/feeds": YOUTUBE, "youtube.com/@segwaynavimow": HANDLE,
       "newsroom.atom": NEWSROOM, "about-us": ABOUT, "https://navimow.com": HOME}


def run(web, signals=None, env=None, monkeypatch=None, offline=False):
    if monkeypatch is not None:
        monkeypatch.setattr(fs, "_fetch_raw", web)
        for k, v in (env or {}).items():
            monkeypatch.setenv(k, v)
    deps = SimpleNamespace(offline=offline)
    return fs.free_sources({"company": CO, "signals": signals or [], "errors": []}, deps=deps, today=TODAY)


def by_channel(out, channel):
    return [s for s in out["signals"] if s.channel == channel]


def test_youtube_feed_gives_dated_brand_signals_from_the_last_year(monkeypatch):
    out = run(FakeWeb(WEB), monkeypatch=monkeypatch)
    [yt] = by_channel(out, "ads_social")
    assert yt.source.url == "https://www.youtube.com/watch?v=abc" and yt.source.date == date(2026, 9, 6)
    assert yt.source.verified_via == "fetched" and yt.source.date_basis == "stated"
    assert "H5 Pro at IFA Berlin 2026" in yt.claim and "Hall 22" in yt.source.quote
    assert yt.controlled_by == "brand" and yt.touchpoint == "YouTube channel"


def test_newsroom_feed_is_found_from_the_homepage(monkeypatch):
    out = run(FakeWeb(WEB), monkeypatch=monkeypatch)
    [nr] = by_channel(out, "newsroom")
    assert nr.source.url == "https://navimow.com/blogs/newsroom/ufl" and nr.source.date == date(2026, 5, 14)
    assert "Owning the Turf" in nr.claim and "official robotic mower" in nr.source.quote


def test_google_news_headlines_are_search_citations_from_the_last_year(monkeypatch):
    out = run(FakeWeb(WEB), monkeypatch=monkeypatch)
    [news] = by_channel(out, "press")
    assert news.source.verified_via == "search_citation"  # the article itself was not opened
    assert news.source.date == date(2026, 6, 14) and news.controlled_by == "media"
    assert news.source.title == "Gizmodo" and "X430 Review" in news.source.quote


def test_leadership_page_lines_become_a_people_signal(monkeypatch):
    out = run(FakeWeb(WEB), monkeypatch=monkeypatch)
    [people] = by_channel(out, "people")
    assert "Calvin Chen, President and CTO" in people.source.quote
    assert "Ryan Kong, General Manager, Europe Division" in people.source.quote
    assert "Our mission" not in people.source.quote and people.source.verified_via == "fetched"


def test_known_urls_are_not_added_twice_and_ids_are_unique(monkeypatch):
    existing = Signal(id="press-0", claim="c", channel="press", touchpoint="t", controlled_by="media",
                      source=Source(url="https://www.youtube.com/watch?v=abc", date=date(2026, 9, 6), quote="q"),
                      confidence="high")
    out = run(FakeWeb(WEB), signals=[existing], monkeypatch=monkeypatch)
    urls = [s.source.url for s in out["signals"]]
    assert urls.count("https://www.youtube.com/watch?v=abc") == 1
    ids = [s.id for s in out["signals"]]
    assert len(ids) == len(set(ids)) and ids[0] == "press-0"


def test_a_failing_source_never_breaks_the_run(monkeypatch):
    out = run(FakeWeb(WEB, fail={"news.google.com", "youtube.com"}), monkeypatch=monkeypatch)
    assert by_channel(out, "newsroom") and not by_channel(out, "press")
    assert any(e.startswith("free_sources:") for e in out["errors"])


def test_switched_off_or_offline_adds_nothing(monkeypatch):
    web = FakeWeb(WEB)
    assert run(web, env={"FLOWSCOUT_FREE_SOURCES": "0"}, monkeypatch=monkeypatch) == {}
    monkeypatch.delenv("FLOWSCOUT_FREE_SOURCES")
    assert run(web, offline=True, monkeypatch=monkeypatch) == {} and web.calls == []


def test_the_graph_runs_free_sources_between_checking_and_account_intel():
    from flowscout.graph.company import build_company_graph

    g = build_company_graph(SimpleNamespace()).get_graph()
    edges = {(e.source, e.target) for e in g.edges}
    assert ("free_sources", "account_intel") in edges and ("source_check", "free_sources") in edges


POST = """<html><body><p>Today we announce Owning the Turf.</p>
<p>"Weekends should be for football," said George Ren, CEO of Navimow. "We are proud."</p>
<p>The league agreed, said UFL President and CEO Russ Brandon.</p><p>Fans can win prizes.</p></body></html>"""


def test_press_releases_give_dated_people_quotes(monkeypatch):
    web = FakeWeb({"blogs/newsroom/ufl": POST, **WEB})
    out = run(web, monkeypatch=monkeypatch)
    quotes = [s for s in by_channel(out, "people") if s.source.url == "https://navimow.com/blogs/newsroom/ufl"]
    assert len(quotes) == 1
    q = quotes[0]
    assert "said George Ren, CEO of Navimow" in q.source.quote and "Russ Brandon" in q.source.quote
    assert "Fans can win prizes" not in q.source.quote
    assert q.source.date == date(2026, 5, 14) and q.source.verified_via == "fetched"
    # the same post still gives its newsroom (campaign) signal too
    assert any(s.source.url == "https://navimow.com/blogs/newsroom/ufl" for s in by_channel(out, "newsroom"))
