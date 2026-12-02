import html
import json
import re
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urlsplit

import httpx
import trafilatura

from flowscout.cache import CachedPage, PageCache

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
WAYBACK = "https://archive.org/wayback/available"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _get(url: str, client: httpx.Client | None, params: dict | None = None) -> httpx.Response | None:
    own = client is None
    c = client or httpx.Client()
    try:
        return c.get(url, params=params, headers={"User-Agent": USER_AGENT},
                     timeout=15, follow_redirects=True)
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError):
        return None
    finally:
        if own:
            c.close()


def fetch_page(url: str, cache: PageCache, client: httpx.Client | None = None,
               offline: bool = False) -> CachedPage | None:
    cached = cache.get(url)
    # A 200 page cached before publication dates were extracted is refreshed once when online; if the
    # refresh fails, the old entry is still served.
    if offline or (cached is not None and (cached.published_checked or cached.status != 200)):
        return cached
    resp = _get(url, client)
    if cached is not None and (resp is None or resp.status_code != 200):
        return cached
    if resp is None:
        return None
    if resp.status_code != 200:
        if resp.status_code < 500 and resp.status_code != 429:
            return cache.put(url, resp.status_code, "", _now())
        return None  # transient: do not cache, retry next time
    raw = resp.text
    text = trafilatura.extract(raw) or _strip_tags(raw)
    return cache.put(url, 200, text, _now(), full_text=_strip_tags(raw), published=page_published(raw))


def _strip_tags(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    return html.unescape(re.sub(r"<[^>]+>", "", raw))


# --------------------------------------------------------------------------- publication dates
# Only explicit publication metadata counts. trafilatura's date extraction (htmldate) was not used: even
# with extensive search off it returns review dates, "last-modified" headers and dates in body text,
# which would date a product page by a customer review.

_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
_META_KEYS = {
    "article:published_time", "og:article:published_time", "og:published_time", "published_time",
    "article.published", "datepublished", "pubdate", "publishdate", "publish-date", "publish_date",
    "publication_date", "dc.date.issued", "dcterms.issued", "sailthru.date", "parsely-pub-date",
    "citation_publication_date",
}
_GENERIC_META_KEYS = {"date", "dc.date", "citation_date"}  # often the render date: lowest priority
# Schema.org types whose datePublished is the page's own publication date. Article types are preferred:
# a CMS (Shopify, Yoast) stamps WebPage datePublished with the page's creation date, not its content's.
_ARTICLE_TYPES = {"article", "newsarticle", "blogposting", "reportagenewsarticle", "analysisnewsarticle",
                  "pressrelease", "report", "scholarlyarticle", "techarticle", "socialmediaposting",
                  "liveblogposting", "videoobject"}
_PAGE_TYPES = {"webpage", "itempage", "collectionpage", "aboutpage"}
_LD = re.compile(r"""(?is)<script[^>]*type\s*=\s*["']application/ld\+json["'][^>]*>(.*?)</script>""")
_TIME_CLASS = re.compile(r"publish|entry-date|post-date|posted-on|article-date", re.I)
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
MIN_YEAR = 1995
# Ranks: lower wins. A <time> date counts only when nothing above it exists; a generic meta date last.
_R_LD_ARTICLE, _R_HEAD, _R_MICRO_ARTICLE, _R_PAGE, _R_TIME, _R_GENERIC = range(6)


def _iso_date(value: str) -> date | None:
    m = _ISO.search(value or "")
    if not m:
        return None
    try:
        d = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None
    return d if d.year >= MIN_YEAR else None


def _types(value) -> set[str]:
    """Schema.org type names, lower-case, from "@type" or an itemtype URL list."""
    values = value if isinstance(value, list) else str(value or "").split()
    return {str(v).rstrip("/").rsplit("/", 1)[-1].lower() for v in values if v}


def _ld_nodes(data):
    """Top-level JSON-LD nodes, @graph members and a node's mainEntity (never nested reviews)."""
    items = data if isinstance(data, list) else [data]
    for item in items:
        if not isinstance(item, dict):
            continue
        yield item
        graph = item.get("@graph")
        for sub in graph if isinstance(graph, list) else []:
            if isinstance(sub, dict):
                yield sub
                if isinstance(sub.get("mainEntity"), dict):
                    yield sub["mainEntity"]
        if isinstance(item.get("mainEntity"), dict):
            yield item["mainEntity"]


def _ld_dates(raw: str) -> list[tuple[int, date]]:
    out = []
    for block in _LD.findall(raw):
        try:
            data = json.loads(block.strip(), strict=False)
        except ValueError:
            continue
        for node in _ld_nodes(data):
            types = _types(node.get("@type"))
            rank = _R_LD_ARTICLE if types & _ARTICLE_TYPES else _R_PAGE if types & _PAGE_TYPES else None
            if rank is None:
                continue
            d = _iso_date(str(node.get("datePublished") or node.get("uploadDate") or ""))
            if d:
                out.append((rank, d))
    return out


class _DateMarkup(HTMLParser):
    """Collects (rank, date) from publication markup, tracking <head>, <article>/<main> and the nearest
    microdata itemscope: itemprop datePublished counts in <head> or inside an Article/WebPage-family scope,
    never inside a Review, Comment, Offer or Product scope."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[int, date]] = []
        self.stack: list[tuple[str, set[str] | None]] = []  # (tag, itemscope types or None)
        self.in_head = False

    def _scope(self) -> set[str] | None:
        return next((types for _, types in reversed(self.stack) if types is not None), None)

    def handle_starttag(self, tag: str, attrs_list) -> None:
        a = {k.lower(): v or "" for k, v in attrs_list}
        if tag == "head":
            self.in_head = True
        elif tag == "body":
            self.in_head = False
        self._date(tag, a)
        if tag not in _VOID:
            self.stack.append((tag, _types(a.get("itemtype")) if "itemscope" in a else None))

    def handle_startendtag(self, tag: str, attrs_list) -> None:
        self._date(tag, {k.lower(): v or "" for k, v in attrs_list})

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self.in_head = False
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def _date(self, tag: str, a: dict[str, str]) -> None:
        scope = self._scope()
        if a.get("itemprop", "").lower() == "datepublished":
            d = _iso_date(a.get("datetime") or a.get("content", ""))
            if scope is None:
                rank = _R_HEAD if self.in_head else None
            else:
                rank = _R_MICRO_ARTICLE if scope & _ARTICLE_TYPES else _R_PAGE if scope & _PAGE_TYPES else None
            if d and rank is not None:
                self.found.append((rank, d))
            return
        if tag == "meta" and scope is None:
            key = (a.get("property") or a.get("name") or "").lower()
            # a published meta tag counts fully only in <head>; in the body it ranks with page dates
            rank = (_R_HEAD if key in _META_KEYS and self.in_head else _R_PAGE if key in _META_KEYS
                    else _R_GENERIC if key in _GENERIC_META_KEYS else None)
            d = _iso_date(a.get("content", "")) if rank is not None else None
            if d:
                self.found.append((rank, d))
        elif (tag == "time" and ("pubdate" in a or _TIME_CLASS.search(a.get("class", "")))
              and any(t in ("article", "main") for t, _ in self.stack)):
            d = _iso_date(a.get("datetime", ""))
            if d:
                self.found.append((_R_TIME, d))


def page_published(raw: str, today: date | None = None) -> date | None:
    """The page's publication date from its metadata, best source first: JSON-LD Article-family
    datePublished; published meta tags in <head>; microdata in an Article scope; WebPage-family dates;
    a <time> marked as the publish date inside <article>/<main>; last, a generic "date" meta (never when
    it equals today, the render date of many pages). Modified dates never count. None if nothing."""
    if not raw:
        return None
    found = _ld_dates(raw)
    parser = _DateMarkup()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:  # noqa: BLE001 - malformed markup: keep what was collected
        pass
    found += parser.found
    today = today or date.today()
    found = [(r, d) for r, d in found if not (r == _R_GENERIC and d in (today, _now().date()))]
    return min(found, key=lambda x: x[0])[1] if found else None


_URL_DMY = re.compile(r"(?<![\w-])((?:19|20)\d{2})/(\d{1,2})/(\d{1,2})(?![\w])")
_URL_YM = re.compile(r"/((?:19|20)\d{2})/(\d{1,2})(?=/|$)")
_URL_ISO = re.compile(r"(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})(?!\d)")
_ASSET_PATH = re.compile(r"/(?:wp-content|uploads)/|"
                         r"\.(?:pdf|jpe?g|png|gif|webp|svg|avif|mp4|mov|webm|m4v|mp3|wav|zip|docx?|pptx?|"
                         r"xlsx?|csv|txt|json|xml)$", re.I)


def url_date(url: str) -> tuple[date | None, Literal["url", "url_month", "none"]]:
    """A date in a page URL's path (never the query): /YYYY/MM/DD/ or YYYY-MM-DD -> (date, "url");
    /YYYY/MM/ -> (first of that month, "url_month"). Asset paths (uploads, media files) carry the upload
    date, not a publication date: (None, "none")."""
    try:
        path = urlsplit(url).path
    except ValueError:
        return None, "none"
    if _ASSET_PATH.search(path):
        return None, "none"
    for pat, basis in ((_URL_DMY, "url"), (_URL_ISO, "url"), (_URL_YM, "url_month")):
        m = pat.search(path)
        if m:
            try:
                return date(int(m[1]), int(m[2]), int(m[3]) if basis == "url" else 1), basis
            except ValueError:
                return None, "none"
    return None, "none"


def fetch_archive(url: str, cache: PageCache, client: httpx.Client | None = None,
                  offline: bool = False) -> CachedPage | None:
    key = f"archive:{url}"
    lookup = cache.get(key)
    if lookup is None:
        if offline:
            return None
        resp = _get(WAYBACK, client, params={"url": url})
        if resp is None:
            return None
        if resp.status_code != 200:
            return None  # transient lookup failure: do not cache
        try:
            closest = resp.json().get("archived_snapshots", {}).get("closest") or {}
        except ValueError:
            return None
        snapshot = closest.get("url", "") if closest.get("available") else ""
        lookup = cache.put(key, 200, snapshot, _now())
    if not lookup.text:
        return None
    return fetch_page(lookup.text, cache, client, offline)
