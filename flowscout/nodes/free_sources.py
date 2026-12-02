"""free_sources: dated evidence from free, no-key sources, added after source_check and before account_intel.

- The brand's YouTube channel feed: launch and campaign videos with exact publish dates.
- The brand's newsroom feed (RSS/Atom), found from its homepage.
- The brand's leadership/about page: lines naming people with their titles, for account_intel's contacts.
- Google News for the last 12 months: dated headlines. The article itself is not opened, so these are tier
  `search_citation`, the same weight as a web-search citation.

No API keys, no model calls, no search budget. Any source that fails is skipped with a note; the run goes on.
Switch off with FLOWSCOUT_FREE_SOURCES=0. Offline runs skip it (nothing is fetched).
"""
import os
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus, urljoin, urlsplit

from flowscout.deps import Deps
from flowscout.fetch import _get, page_published
from flowscout.graph.state import RunState
from flowscout.models import BrandAssets, Company, Signal, Source, Video

MAX_AGE_DAYS = 365
CAPS = {"youtube": 12, "newsroom": 10, "news": 12}
_ATOM = "{http://www.w3.org/2005/Atom}"
_MEDIA = "{http://search.yahoo.com/mrss/}"
_TITLE_WORDS = re.compile(r"\b(CEO|CTO|CFO|COO|CMO|CRO|President|Founder|Co-founder|Vice President|VP|Head of|"
                          r"Director|General Manager|Chief|Managing Director)\b")


def _fetch_raw(url: str) -> str | None:
    """The raw body of a 200 response, else None (feeds and HTML need the markup, not extracted text)."""
    resp = _get(url, None)
    return resp.text if resp is not None and resp.status_code == 200 else None


def _recent(d: date | None, today: date) -> bool:
    return d is not None and 0 <= (today - d).days < MAX_AGE_DAYS


def _iso(value: str | None) -> date | None:
    try:
        return datetime.fromisoformat((value or "").strip().replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _homepage_links(html: str, base: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"youtube": [], "feeds": [], "about": []}
    for m in re.finditer(r'https?://(?:www\.)?youtube\.com/(@[\w.-]+|channel/UC[\w-]{22})', html):
        out["youtube"].append(f"https://www.youtube.com/{m.group(1)}")
    for tag in re.findall(r"<link\b[^>]*>", html, re.I):
        if re.search(r'type=["\']application/(atom|rss)\+xml', tag, re.I):
            href = re.search(r'href=["\']([^"\']+)', tag)
            if href:
                out["feeds"].append(urljoin(base, href.group(1)))
    host = urlsplit(base).hostname
    for href in re.findall(r'href=["\']([^"\'#]+)', html):
        url = urljoin(base, href)
        if urlsplit(url).hostname == host and re.search(r"(about|leadership|team|who-we-are|our-company)", url, re.I):
            out["about"].append(url)
        if urlsplit(url).hostname == host and re.search(r"/blogs/(news|newsroom|press)[^/]*/?$", url):
            out["feeds"].append(url.rstrip("/") + ".atom")  # Shopify blogs publish an Atom feed at <blog>.atom
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def _channel_feed(youtube_url: str) -> str | None:
    m = re.search(r"channel/(UC[\w-]{22})", youtube_url)
    if not m:
        page = _fetch_raw(youtube_url) or ""
        m = re.search(r'"(?:externalId|channelId)":"(UC[\w-]{22})"', page)
    return f"https://www.youtube.com/feeds/videos.xml?channel_id={m.group(1)}" if m else None


def _atom_entries(xml: str) -> list[dict]:
    root = ET.fromstring(xml)
    items = []
    for e in root.iter(f"{_ATOM}entry"):
        link = next((ln.get("href") for ln in e.findall(f"{_ATOM}link") if ln.get("rel", "alternate") == "alternate"),
                    None)
        summary = (e.findtext(f"{_ATOM}summary") or e.findtext(f"{_MEDIA}group/{_MEDIA}description") or "").strip()
        items.append({"title": (e.findtext(f"{_ATOM}title") or "").strip(), "url": link,
                      "date": _iso(e.findtext(f"{_ATOM}published") or e.findtext(f"{_ATOM}updated")),
                      "summary": re.sub(r"<[^>]+>", " ", summary)})
    for it in root.iter("item"):  # RSS 2.0
        pub = it.findtext("pubDate")
        items.append({"title": (it.findtext("title") or "").strip(), "url": (it.findtext("link") or "").strip(),
                      "date": parsedate_to_datetime(pub).date() if pub else None,
                      "summary": re.sub(r"<[^>]+>", " ", it.findtext("description") or "").strip(),
                      "source": it.find("source")})
    return items


MAX_POSTS_FOR_PEOPLE = 6
_SAID = re.compile(r"\b(said|says|added|noted|explained)\b")


def _spokespeople(raw: str) -> list[str]:
    """Sentences in a press release that quote a named person with a title."""
    text = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw))
    text = re.sub(r"\s+", " ", text)
    sentences = re.split(r"(?<=[.!?\"\u201d])\s+(?=[A-Z\"\u201c])", text)
    keep = [x.strip() for x in sentences if _SAID.search(x) and _TITLE_WORDS.search(x) and len(x) < 400]
    return list(dict.fromkeys(keep))


def _quote(title: str, summary: str) -> str:
    first = re.split(r"(?<=[.!?])\s", re.sub(r"\s+", " ", summary).strip(), maxsplit=1)[0] if summary else ""
    return f"{title}. {first}".strip() if first else title


def _signal(kind: str, item: dict, **kw) -> dict:
    return {"kind": kind, "item": item, **kw}


def _absolute(url: str | None, base: str) -> str | None:
    if not url:
        return None
    url = url.strip().replace("&amp;", "&")
    if url.startswith("//"):
        url = "https:" + url
    url = urljoin(base, url)
    return "https://" + url[len("http://"):] if url.startswith("http://") else url


def _brand_images(html: str, base: str) -> dict:
    """The image the site sets for link previews, and the image it marks as its logo (or its app icon)."""
    og = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]*content=["\']([^"\']+)', html, re.I) or \
        re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*property=["\']og:image', html, re.I)
    logo = None
    for tag in re.findall(r"<img\b[^>]*>", html, re.I):
        if re.search(r'itemprop=["\']logo|class=["\'][^"\']*\blogo\b', tag, re.I):
            src = re.search(r'\ssrc=["\']([^"\']+)', tag)
            if src:
                logo = src.group(1)
                break
    if logo is None:
        icon = re.search(r'<link[^>]+rel=["\']apple-touch-icon[^"\']*["\'][^>]*href=["\']([^"\']+)', html, re.I)
        logo = icon.group(1) if icon else None
    return {"image_url": _absolute(og.group(1) if og else None, base), "logo_url": _absolute(logo, base)}


def _collect(company: Company, today: date, errors: list[str], brand: dict | None = None) -> list[dict]:
    found: list[dict] = []
    brand = brand if brand is not None else {}
    base = f"https://{company.domain}" if company.domain else None
    links = {"youtube": [], "feeds": [], "about": []}
    if base:
        try:
            html = _fetch_raw(base) or ""
            links = _homepage_links(html, base)
            brand.update(_brand_images(html, base))
        except Exception as e:  # noqa: BLE001
            errors.append(f"free_sources:homepage: {e}")

    def guarded(name, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - one source failing never stops the others
            errors.append(f"free_sources:{name}: {e}")

    def youtube():
        for yt in links["youtube"][:1]:
            feed = _channel_feed(yt)
            items = [i for i in (_atom_entries(_fetch_raw(feed) or "<feed/>") if feed else [])
                     if _recent(i["date"], today)]
            found.extend(_signal("youtube", i) for i in items)
            brand["videos"] = [{"id": m.group(1), "title": i["title"], "url": i["url"], "date": i["date"]}
                               for i in items[:CAPS["youtube"]]
                               if (m := re.search(r"[?&]v=([\w-]+)", i["url"] or ""))]

    def newsroom():
        for feed in links["feeds"][:2]:
            items = [i for i in _atom_entries(_fetch_raw(feed) or "<feed/>") if _recent(i["date"], today)]
            found.extend(_signal("newsroom", i) for i in items)
            # Press releases name their spokespeople with a title ("said George Ren, CEO of Navimow"): the best
            # free source of who runs what. account_intel still applies its org, title and date rules.
            for i in items[:MAX_POSTS_FOR_PEOPLE]:
                lines = _spokespeople(_fetch_raw(i["url"]) or "")
                if lines:
                    found.append(_signal("people", {**i, "summary": "\n".join(lines)[:1500]}))

    def news():
        q = quote_plus(f'"{company.name}" when:{MAX_AGE_DAYS}d')
        xml = _fetch_raw(f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en") or "<rss/>"
        found.extend(_signal("news", i) for i in _atom_entries(xml) if _recent(i["date"], today))

    def about():
        for url in links["about"][:2]:
            raw = _fetch_raw(url) or ""
            text = re.sub(r"(?i)<(br|/p|/div|/li|/h\d|/tr|/span)[^>]*>", "\n", raw)
            text = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text))
            lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
            people = [ln for ln in lines if _TITLE_WORDS.search(ln) and 5 < len(ln) < 160]
            if people:
                found.append(_signal("people", {"title": f"{company.name} leadership", "url": url,
                                                 "date": page_published(raw) if "<" in raw else None,
                                                 "summary": "\n".join(dict.fromkeys(people))[:1500]}))

    for name, fn in (("youtube", youtube), ("newsroom", newsroom), ("news", news), ("about", about)):
        guarded(name, fn)
    return found


_KIND = {  # channel, touchpoint, controlled_by, confidence, tier
    "youtube": ("ads_social", "YouTube channel", "brand", "high", "fetched"),
    "newsroom": ("newsroom", "Brand newsroom", "brand", "high", "fetched"),
    "news": ("press", "Press coverage", "media", "medium", "search_citation"),
    "people": ("people", "Leadership page", "brand", "high", "fetched"),
}


def free_sources(state: RunState, deps: Deps, today: date | None = None) -> dict:
    if os.environ.get("FLOWSCOUT_FREE_SOURCES", "1") == "0" or getattr(deps, "offline", False):
        return {}
    company = state.get("company")
    if company is None:
        return {}
    today = today or date.today()
    errors = list(state.get("errors") or [])
    existing = list(state.get("signals") or [])
    seen = {(s.channel == "people", s.source.url) for s in existing}
    taken = {s.id for s in existing}
    counts: dict[str, int] = {}
    added: list[Signal] = []
    brand: dict = {}
    for f in _collect(company, today, errors, brand):
        kind, item = f["kind"], f["item"]
        key = (kind == "people", item.get("url"))  # a post can give a campaign signal and a people signal
        if not item.get("url") or key in seen or counts.get(kind, 0) >= CAPS.get(kind, 8):
            continue
        channel, touchpoint, controlled_by, confidence, tier = _KIND[kind]
        if kind == "people":
            quote = item["summary"]
        else:
            quote = _quote(item["title"], item.get("summary", ""))
        src = item.get("source")
        title = (src.text or "").strip() if src is not None else item["title"]
        n = len(added) + 1
        while f"free-{n}" in taken:
            n += 1
        sid = f"free-{n}"
        taken.add(sid)
        seen.add(key)
        counts[kind] = counts.get(kind, 0) + 1
        added.append(Signal(id=sid, claim=item["title"][:300], channel=channel, touchpoint=touchpoint,
                            controlled_by=controlled_by, confidence=confidence,
                            source=Source(url=item["url"], date=item.get("date"), quote=quote[:1500],
                                          verified_via=tier, title=title,
                                          date_basis="stated" if item.get("date") else "none")))
    out: dict = {"signals": existing + added}
    if brand.get("image_url") or brand.get("logo_url") or brand.get("videos"):
        out["brand"] = BrandAssets(logo_url=brand.get("logo_url"), image_url=brand.get("image_url"),
                                   videos=[Video(**v) for v in brand.get("videos", [])])
    if errors != list(state.get("errors") or []) or added:
        out["errors"] = errors
    return out
