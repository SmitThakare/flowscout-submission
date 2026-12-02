"""Claim-level sourcing checks (code only, cached pages, $0, reproducible).

A claim is one "What's happening" sentence with the sources it cites (`whats_happening_cited`). Runs saved before
per-sentence citations fall back to one claim per opportunity: its whole text and all its sources. Each claim-source
pair is checked against the cached page: does the page load, is the quote on it, is the source dated and recent.
A page missing from the cache, or cached as an error, is "page unavailable", never "quote missing".
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from flowscout.config import MAX_SOURCE_AGE_DAYS
from flowscout.fetch import fetch_page
from flowscout.models import CompanyRun, Source
from flowscout.text import normalize, quote_in_text

MAX_EXAMPLES = 5
THIN_PAGE_CHARS = 500  # less text than this is a shell (a consent page, a script-only video page), not the content
REWORDED_SHARE = 0.8  # this share of the quote's key words on the page: the quote is there, laid out differently
MIN_KEY_WORDS = 4


def key_word_share(quote: str, text: str) -> float:
    """Share of the quote's key words (5+ letters, first 10) that appear anywhere on the page."""
    words = re.findall(r"[a-z0-9€$£]{5,}", normalize(quote))[:10]
    if len(words) < MIN_KEY_WORDS:  # too few words to tell layout drift from chance
        return 0.0
    hay = normalize(text)
    return sum(w in hay for w in words) / len(words)


@dataclass
class Claim:
    opp_id: str
    opp_rank: int
    sentence: str
    sources: list[Source]
    per_sentence: bool  # False: an older run, the whole "What's happening" is one claim


@dataclass
class Failure:
    kind: str  # no_citation | no_source_on_page | quote_missing | page_unavailable | undated | stale
    opp_rank: int
    sentence: str
    url: str = ""
    quote: str = ""


@dataclass
class ClaimReport:
    claims: int = 0
    claims_with_citation: int = 0
    claims_supported_on_page: int = 0
    pairs: int = 0
    quote_found: int = 0
    quote_missing: int = 0
    quote_reworded: int = 0  # key words on the page, exact quote not: probably layout, needs a look
    page_unavailable: int = 0
    url_loaded: int = 0
    undated: int = 0
    stale: int = 0
    per_sentence: bool = True
    failures: list[Failure] = field(default_factory=list)

    def examples(self, kind: str, n: int = MAX_EXAMPLES) -> list[Failure]:
        return [f for f in self.failures if f.kind == kind][:n]


def claims(run: CompanyRun) -> list[Claim]:
    by_id = {s.id: s.source for s in run.signals}
    out: list[Claim] = []
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        if o.whats_happening_cited:
            out += [Claim(o.id, o.rank, c.sentence, [by_id[i] for i in c.signal_ids if i in by_id], True)
                    for c in o.whats_happening_cited]
        else:
            out.append(Claim(o.id, o.rank, o.whats_happening, list(o.sources), False))
    return out


def _page_text(url: str, cache) -> tuple[bool, list[str]]:
    """(loaded, texts): loaded = cached with status 200 and some text."""
    try:
        page = fetch_page(url, cache, offline=True)  # cache only, never the network
    except Exception:  # noqa: BLE001 - an unreadable cache entry is an unavailable page
        return False, []
    texts = [t for t in (page.text, page.full_text) if t] if page is not None else []
    if page is None or page.status != 200 or max((len(t) for t in texts), default=0) < THIN_PAGE_CHARS:
        return False, []
    return True, texts


def source_status(src: Source, cache, pages: dict) -> str:
    """found | reworded | missing | unavailable, for one cited source against its cached page."""
    loaded, texts = pages.setdefault(src.url, _page_text(src.url, cache))
    if not loaded:
        return "unavailable"
    if any(quote_in_text(src.quote, t) for t in texts):
        return "found"
    return "reworded" if max(key_word_share(src.quote, t) for t in texts) >= REWORDED_SHARE else "missing"


def claim_checks(run: CompanyRun, cache, today: date | None = None) -> ClaimReport:
    today = today or date.today()
    cutoff = today - timedelta(days=MAX_SOURCE_AGE_DAYS)
    background = {s.source.url for s in run.signals if s.background}
    rep = ClaimReport()
    pages: dict[str, tuple[bool, list[str]]] = {}
    for c in claims(run):
        rep.claims += 1
        rep.per_sentence = rep.per_sentence and c.per_sentence
        if not c.sources:
            rep.failures.append(Failure("no_citation", c.opp_rank, c.sentence))
            continue
        rep.claims_with_citation += 1
        found_any = False
        for s in c.sources:
            rep.pairs += 1
            status = source_status(s, cache, pages)
            if status == "unavailable":
                rep.page_unavailable += 1
                rep.failures.append(Failure("page_unavailable", c.opp_rank, c.sentence, s.url, s.quote))
            else:
                rep.url_loaded += 1
                if status == "found":
                    rep.quote_found += 1
                    found_any = True
                elif status == "reworded":
                    rep.quote_reworded += 1
                    rep.failures.append(Failure("quote_reworded", c.opp_rank, c.sentence, s.url, s.quote))
                else:
                    rep.quote_missing += 1
                    rep.failures.append(Failure("quote_missing", c.opp_rank, c.sentence, s.url, s.quote))
            if s.date is None:
                rep.undated += 1
                rep.failures.append(Failure("undated", c.opp_rank, c.sentence, s.url, s.quote))
            elif s.date < cutoff and s.url not in background:
                rep.stale += 1
                rep.failures.append(Failure("stale", c.opp_rank, c.sentence, s.url, s.quote))
        if found_any:
            rep.claims_supported_on_page += 1
        else:
            rep.failures.append(Failure("no_source_on_page", c.opp_rank, c.sentence))
    return rep
