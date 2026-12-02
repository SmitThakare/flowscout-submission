from datetime import date, datetime, timezone
from pathlib import Path

import httpx

from flowscout.cache import PageCache
from flowscout.fetch import fetch_archive, fetch_page, page_published, url_date
from flowscout.text import quote_in_text

FIXTURE = Path(__file__).parent / "fixtures" / "pages" / "navimow_press.html"
URL = "https://example.com/press"
NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_uses_cache_offline(tmp_path):
    cache = PageCache(tmp_path)
    cache.put(URL, 200, FIXTURE.read_text(), NOW)
    page = fetch_page(URL, cache, offline=True)
    assert "QR code on every box" in page.text
    assert fetch_page("https://example.com/none", cache, offline=True) is None


def test_fetch_403_is_cached_with_empty_text(tmp_path):
    cache = PageCache(tmp_path)
    page = fetch_page(URL, cache, client=client(lambda r: httpx.Response(403)))
    assert page.status == 403 and page.text == ""
    assert cache.get(URL).status == 403


def test_fetch_extracts_text_and_caches(tmp_path):
    cache = PageCache(tmp_path)
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(200, text=FIXTURE.read_text())

    page = fetch_page(URL, cache, client=client(handler))
    assert quote_in_text("QR code on every box", page.text)
    fetch_page(URL, cache, client=client(handler))
    assert len(calls) == 1


def test_network_error_returns_none(tmp_path):
    def boom(req):
        raise httpx.ConnectError("down")

    assert fetch_page(URL, PageCache(tmp_path), client=client(boom)) is None


def test_fetch_archive_and_cached_lookup(tmp_path):
    cache = PageCache(tmp_path)
    calls = []

    def handler(req):
        calls.append(str(req.url))
        if "archive.org/wayback/available" in str(req.url):
            return httpx.Response(200, json={"archived_snapshots": {"closest": {
                "available": True, "url": "https://web.archive.org/web/2026/" + URL}}})
        return httpx.Response(200, text=FIXTURE.read_text())

    page = fetch_archive(URL, cache, client=client(handler))
    assert "QR code" in page.text
    n = len(calls)
    assert fetch_archive(URL, cache, client=client(handler), offline=True).text == page.text
    assert len(calls) == n


def test_fetch_archive_no_snapshot_and_offline(tmp_path):
    cache = PageCache(tmp_path)
    h = lambda r: httpx.Response(200, json={"archived_snapshots": {}})
    assert fetch_archive(URL, cache, client=client(h)) is None
    assert fetch_archive("https://x.com/y", PageCache(tmp_path / "o"), offline=True) is None


def test_503_page_not_cached(tmp_path):
    cache = PageCache(tmp_path)
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503)

    assert fetch_page(URL, cache, client=client(handler)) is None
    assert fetch_page(URL, cache, client=client(handler)) is None
    assert len(calls) == 2 and cache.get(URL) is None


def test_429_page_not_cached(tmp_path):
    cache = PageCache(tmp_path)
    assert fetch_page(URL, cache, client=client(lambda r: httpx.Response(429))) is None
    assert cache.get(URL) is None


def test_archive_503_lookup_not_cached_and_retried(tmp_path):
    cache = PageCache(tmp_path)
    calls = []

    def down(req):
        calls.append(1)
        return httpx.Response(503)

    assert fetch_archive(URL, cache, client=client(down)) is None
    assert fetch_archive(URL, cache, client=client(down)) is None
    assert len(calls) == 2 and cache.get(f"archive:{URL}") is None


def test_bad_url_returns_none(tmp_path):
    cache = PageCache(tmp_path)
    assert fetch_page("http://[bad", cache) is None
    assert fetch_archive("http://[bad", cache, client=client(lambda r: httpx.Response(200, json={}))) is None


def test_raw_fallback_strips_tags(tmp_path):
    cache = PageCache(tmp_path)
    frag = "<p>Launch <b>in</b>to Mars</p>"
    page = fetch_page(URL, cache, client=client(lambda r: httpx.Response(200, text=frag)))
    assert "<" not in page.text
    assert quote_in_text("launch into mars", page.text)


def test_cache_put_is_atomic_and_leaves_no_temp_files(tmp_path, monkeypatch):
    import os
    cache = PageCache(tmp_path)
    calls = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (calls.append((a, b)), real(a, b)))
    cache.put(URL, 200, "hello", NOW)
    assert len(calls) == 1 and str(calls[0][1]) == str(cache._path(URL))
    assert [p.name for p in tmp_path.iterdir()] == [cache._path(URL).name]
    assert cache.get(URL).text == "hello"


def test_cache_get_treats_corrupt_or_truncated_json_as_miss(tmp_path):
    cache = PageCache(tmp_path)
    cache.put(URL, 200, "hello", NOW)
    cache._path(URL).write_text('{"url": "x", "sta')
    assert cache.get(URL) is None
    cache._path(URL).write_text('{"url": "x"}')  # missing keys
    assert cache.get(URL) is None
    cache._path(URL).write_bytes(b"\xff\xfe\x00")
    assert cache.get(URL) is None


# ------------------------------------------------------------------ publication dates


ARTICLE = """<html><head><title>Navimow X3 at OPE+</title>
<meta property="article:modified_time" content="2026-01-04T09:00:00Z">
<meta property="article:published_time" content="2025-05-30T10:00:00+00:00">
</head><body><article><p>Navimow showed the X3 at the OPE+ fair.</p></article></body></html>"""


def test_page_published_from_article_meta():
    assert page_published(ARTICLE) == date(2025, 5, 30)  # published, never the modified date


def test_page_published_from_json_ld_article_not_nested_review():
    raw = """<html><head><script type="application/ld+json">
    {"@context": "https://schema.org", "@graph": [
      {"@type": "Product", "name": "X3", "review": [{"@type": "Review", "datePublished": "2024-03-03"}]},
      {"@type": "NewsArticle", "headline": "X3", "datePublished": "2025-06-02T08:00:00Z"}]}
    </script></head><body><p>x</p></body></html>"""
    assert page_published(raw) == date(2025, 6, 2)


def test_page_published_ignores_review_dates_and_product_pages():
    product = """<html><head><script type="application/ld+json">
    {"@type": "Product", "review": {"@type": "Review", "datePublished": "2024-03-03"}}</script></head>
    <body><h1>X3</h1><div class="review"><span class="date">March 3, 2024</span> Great</div>
    <time datetime="2026-12-05">Demo day</time><footer>(c) 2025</footer></body></html>"""
    assert page_published(product) is None


def test_page_published_from_time_pubdate_and_itemprop():
    assert page_published('<article><time pubdate datetime="2025-02-03">Feb 3</time></article>') \
        == date(2025, 2, 3)
    assert page_published('<div itemscope itemtype="https://schema.org/NewsArticle">'
                          '<span itemprop="datePublished" content="2025-02-04"></span></div>') == date(2025, 2, 4)
    assert page_published('<main><time class="entry-date published" datetime="2025-02-05T10:00">x</time></main>') \
        == date(2025, 2, 5)
    assert page_published('<head><meta itemprop="datePublished" content="2025-02-06"></head>') == date(2025, 2, 6)


def test_microdata_review_dates_are_never_the_page_date():
    review = """<html><head><title>X3</title></head><body>
    <div itemscope itemtype="https://schema.org/Product"><h1>X3</h1>
      <div itemprop="review" itemscope itemtype="https://schema.org/Review">
        <meta itemprop="datePublished" content="2024-03-03">
        <span itemprop="datePublished" content="2024-03-04">March 4, 2024</span>
      </div></div>
    <div itemscope itemtype="http://schema.org/Comment"><span itemprop="datePublished" content="2024-05-05"></span></div>
    <span itemprop="datePublished" content="2024-06-06"></span>
    </body></html>"""
    assert page_published(review) is None


def test_body_meta_has_no_head_shortcut():
    raw = """<html><head><title>t</title></head><body>
    <meta property="article:published_time" content="2024-01-01">
    <div itemscope itemtype="https://schema.org/BlogPosting">
      <meta itemprop="datePublished" content="2025-08-01"></div></body></html>"""
    assert page_published(raw) == date(2025, 8, 1)


def test_time_counts_only_inside_article_and_only_without_metadata():
    assert page_published('<div><time pubdate datetime="2025-02-03">x</time></div>') is None
    raw = """<html><head><meta property="article:published_time" content="2025-03-01"></head>
    <body><article><time pubdate datetime="2025-02-03">x</time></article></body></html>"""
    assert page_published(raw) == date(2025, 3, 1)


def test_article_json_ld_preferred_over_webpage():
    raw = """<script type="application/ld+json">{"@graph": [
      {"@type": "WebPage", "datePublished": "2025-11-05"},
      {"@type": "Article", "datePublished": "2026-11-04"}]}</script>"""
    assert page_published(raw) == date(2026, 11, 4)
    page_only = '<script type="application/ld+json">{"@type": "WebPage", "datePublished": "2025-11-05"}</script>'
    assert page_published(page_only) == date(2025, 11, 5)


def test_generic_meta_date_lowest_priority_and_never_today():
    raw = """<head><meta name="date" content="2026-11-22"></head>"""
    assert page_published(raw, today=date(2026, 11, 22)) is None
    assert page_published(raw, today=date(2026, 11, 30)) == date(2026, 11, 22)
    both = """<head><meta name="date" content="2026-01-01"></head><body>
    <article><time pubdate datetime="2025-02-03">x</time></article></body>"""
    assert page_published(both, today=date(2026, 11, 22)) == date(2025, 2, 3)


def test_page_published_rejects_garbage():
    assert page_published('<meta property="article:published_time" content="soon">') is None
    assert page_published('<meta property="article:published_time" content="2025-13-40">') is None
    assert page_published('<script type="application/ld+json">{not json</script>') is None
    assert page_published("") is None


def test_url_date_patterns():
    assert url_date("https://ope-plus.com/2025/05/30/navimow-x3/") == (date(2025, 5, 30), "url")
    assert url_date("https://blog.example.com/2025/05/navimow") == (date(2025, 5, 1), "url_month")
    assert url_date("https://example.com/news/navimow-launch-2025-04-12") == (date(2025, 4, 12), "url")
    assert url_date("https://example.com/p/12345?d=2025/05/30") == (None, "none")  # path only
    assert url_date("https://navimow.com/products/x3") == (None, "none")
    assert url_date("https://example.com/2025/13/40/x") == (None, "none")
    assert url_date("https://example.com/sku/1220250530/x") == (None, "none")  # digits glued on


def test_url_date_ignores_asset_paths():
    assert url_date("https://site.com/wp-content/uploads/2025/05/x3-brochure.pdf") == (None, "none")
    assert url_date("https://site.com/uploads/2025/05/30/banner") == (None, "none")
    assert url_date("https://cdn.site.com/2025/05/30/hero.webp") == (None, "none")
    assert url_date("https://site.com/2025/05/30/launch.mp4") == (None, "none")
    assert url_date("https://site.com/2025/05/30/launch.html") == (date(2025, 5, 30), "url")


def test_fetch_stores_published_and_cache_roundtrips(tmp_path):
    cache = PageCache(tmp_path)
    page = fetch_page(URL, cache, client=client(lambda r: httpx.Response(200, text=ARTICLE)))
    assert page.published == date(2025, 5, 30)
    assert PageCache(tmp_path).get(URL).published == date(2025, 5, 30)


def test_old_cache_file_without_published_loads_and_refetches_online(tmp_path):
    import json
    cache = PageCache(tmp_path)
    cache.put(URL, 200, "old text", NOW)
    data = json.loads(cache._path(URL).read_text())
    data.pop("published", None)
    data.pop("published_checked", None)
    cache._path(URL).write_text(json.dumps(data))
    old = cache.get(URL)
    assert old.published is None and old.published_checked is False
    assert fetch_page(URL, cache, offline=True).text == "old text"  # offline: old entry served as is
    page = fetch_page(URL, cache, client=client(lambda r: httpx.Response(200, text=ARTICLE)))
    assert page.published == date(2025, 5, 30) and cache.get(URL).published_checked is True
    down = client(lambda r: httpx.Response(503))
    cache.put(URL, 200, "old text", NOW)
    cache._path(URL).write_text(json.dumps(data))
    assert fetch_page(URL, cache, client=down).text == "old text"  # refetch failed: keep the old entry
