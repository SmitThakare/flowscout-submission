"""source_check: deterministic quote verification first, cheap-model judge second."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel

from flowscout.config import CHEAP_MODEL, MAX_SOURCE_AGE_DAYS
from flowscout.deps import Deps
from flowscout.fetch import fetch_archive, fetch_page, url_date
from flowscout.graph.state import RunState
from flowscout.excerpts import excerpt_around
from flowscout.models import Company, DateBasis, Signal
from flowscout.scoring import is_weak_source
from flowscout.text import normalize, quote_in_text

MAX_RETRIES = 2
MIN_EVIDENCE = 2

JUDGE_SYSTEM = (
    "You verify one claim about a company against a quote from a web source. Answer supports=true "
    "only if the quote directly supports the claim AND the source is about the current brand or "
    "owner the claim is about. The brand may be identified by the quote itself or by the page title "
    "or site (e.g. a quote on the brand's own domain, or under a page title naming the brand, need "
    "not repeat the brand name). If the quote does not support the claim, answer supports=false "
    "whatever the title or site say. Give a one-sentence reason."
)
JUDGE_USER = (
    "Company: {company} (parent: {parent})\nClaim: {claim}\nSource URL: {url}\nSite: {host}\n"
    "Page title: {title}\nQuote: {quote}"
)

CONFLICT_SYSTEM = (
    "You find contradictions between claims about one company. Return pairs of signal ids whose "
    "claims cannot both be true (different dates, prices, owners, counts). Return no pair for "
    "claims that merely differ in topic or detail."
)

_LOWER = {"high": "medium", "medium": "low", "low": "low"}


class SupportVerdict(BaseModel):
    supports: bool
    reason: str


class ConflictPair(BaseModel):
    a: str
    b: str


class Conflicts(BaseModel):
    pairs: list[ConflictPair]


def _quote_on(page, quote: str) -> bool:
    return page is not None and (quote_in_text(quote, page.text) or quote_in_text(quote, page.full_text))


def _safe_fetch(fn, sig: Signal, deps: Deps, errors: list[str] | None):
    """A cache or fetch failure is treated as "no page", never a crash."""
    try:
        return fn(sig.source.url, deps.cache, offline=deps.offline)
    except Exception as exc:  # noqa: BLE001
        if errors is not None:
            errors.append(f"source_check:fetch:{sig.id}: {exc}")
        return None


def _tier(sig: Signal, deps: Deps, errors: list[str] | None = None
          ) -> tuple[str | None, bool, list[str], list[date]]:
    """Returns (tier, quote_absent, texts, published): quote_absent when the page loaded with text but
    lacked the quote; texts are the quote plus any loaded page text, for date verification; published
    are the loaded pages' metadata publication dates (live page first, then archive)."""
    quote = sig.source.quote
    page = _safe_fetch(fetch_page, sig, deps, errors)
    texts = [quote] + ([page.text, page.full_text] if page is not None else [])
    published = [page.published] if page is not None and page.published else []
    if _quote_on(page, quote):
        return "fetched", False, texts, published
    archive = _safe_fetch(fetch_archive, sig, deps, errors)
    if archive is not None:
        texts += [archive.text, archive.full_text]
        published += [archive.published] if archive.published else []
    if _quote_on(archive, quote):
        return "archive", False, texts, published
    absent = page is not None and bool(page.text or page.full_text)
    # Research signals always carry a quote taken from a web-search citation.
    return ("search_citation" if normalize(quote) else None), absent, texts, published


_YEAR = re.compile(r"(?<![\w$£€])((?:19|20)\d{2})(?![\w%])")


def latest_stated_year(texts: list[str], today: date) -> int | None:
    """The latest year (up to next year) the quote or claim states, e.g. 2026 in "Black Friday 2026"."""
    years = [int(y) for t in texts if t for y in _YEAR.findall(t) if int(y) <= today.year + 1]
    return max(years, default=None)


def fallback_date(url: str, published: list[date], today: date,
                  stated_year: int | None = None) -> tuple[date | None, DateBasis]:
    """The page's own publication date, else a date in the URL. A date after today is no date, and so is
    one from a year before the latest year the text states (a CMS page-creation date on a page that
    talks about Black Friday 2026 is not the date of that text)."""
    for d, basis in [(p, "page_published") for p in published] + [url_date(url)]:
        if d is not None and d <= today and (stated_year is None or d.year >= stated_year):
            return d, basis
    return None, "none"


def _date_patterns(d: date) -> list[str]:
    month, mon = d.strftime("%B").lower(), d.strftime("%b").lower()
    day = rf"0?{d.day}"
    months = rf"(?:{month}|{mon}\.?)"
    return [
        rf"{d.year}-{d.month:02d}-{d.day:02d}",
        rf"{months} {day}(?:st|nd|rd|th)?,? {d.year}",  # "November 4th 2026", "Nov. 4th, 2026"
        rf"(?<!\d){day}(?:st|nd|rd|th)? (?:of )?{months},? {d.year}",  # "4th November 2026", "4th of ..."
        # month precision (same month and year), but not the tail of "11 October 2026" / "4th of October 2026"
        rf"(?<!\d )(?<!\d\w\w )(?<!\d of )(?<!\d\w\w of ){month},? {d.year}",
    ]


def date_in_texts(d: date, texts: list[str]) -> bool:
    """True when the date appears in any text in a common format (no digit glued on either side)."""
    pats = [re.compile(rf"(?<![\w-]){p}(?![\w-])") for p in _date_patterns(d)]
    return any(p.search(normalize(t)) for t in texts if t for p in pats)


def check_signal(sig: Signal, deps: Deps, today: date, errors: list[str] | None = None,
                 company: Company | None = None) -> Signal | None:
    tier, absent, texts, published = _tier(sig, deps, errors)
    if tier is None:
        return None
    out = sig.model_copy(deep=True)
    out.source.verified_via = tier
    if tier in ("fetched", "archive"):  # writers get the page around the quote (arXiv 2607.12257)
        out.source.excerpt = next((ex for t in texts[1:] if (ex := excerpt_around(sig.source.quote, t or ""))), "")
    weak = is_weak_source(out.source.url)
    if weak:
        out.confidence = _LOWER[out.confidence]
        if errors is not None:
            errors.append(f"source_check:weak_source:{out.id}")
    if tier == "search_citation" and absent:
        out.confidence = "low"
        out.source.unverified = True  # the page loaded and the quote isn't on it: never a claim's only support
        if errors is not None:
            errors.append(f"source_check:quote_absent:{out.id}")
    out.source.date_basis = "none"
    model_date_failed = False
    if out.source.date is not None:
        if date_in_texts(out.source.date, texts):
            out.source.date_basis = "stated"
        else:
            out.source.date = None  # never keep a date the source does not show
            model_date_failed = True
            if errors is not None:
                errors.append(f"source_check:date_unverified:{out.id}")
    old_text = False
    if out.source.date is None:  # the page's own date, recorded with where it came from; never today
        year = latest_stated_year([out.source.quote, out.claim], today)
        out.source.date, out.source.date_basis = fallback_date(out.source.url, published, today, year)
        # a newer page date never makes an old event current: a 2026 recap of Equip Expo 2024 is background
        old_text = year is not None and (today - date(year, 12, 31)).days > MAX_SOURCE_AGE_DAYS
    if out.source.date is None:
        out.background = True
        out.confidence = "low"
    elif (model_date_failed or old_text or (today - out.source.date).days > MAX_SOURCE_AGE_DAYS):
        out.background = True
    if weak:  # a personal profile, social repost or aggregator is context only, never a claim's support
        out.background = True
    try:
        verdict = deps.llm.parse(
            model=CHEAP_MODEL, system=JUDGE_SYSTEM,
            user=JUDGE_USER.format(
                company=company.name if company else "unknown",
                parent=(company.parent if company and company.parent else "none"),
                claim=out.claim, url=out.source.url,
                host=(urlparse(out.source.url).hostname or "unknown").removeprefix("www."),
                title=out.source.title or "unknown", quote=out.source.quote),
            schema=SupportVerdict,
        )
    except Exception as exc:  # noqa: BLE001 - a judge failure must not crash the node
        out.confidence = "low"
        if errors is not None:
            errors.append(f"source_check:judge:{out.id}: {exc}")
        return out
    return out if verdict.supports else None


def detect_conflicts(signals: list[Signal], deps: Deps) -> list[Signal]:
    if len(signals) < 2:
        return signals
    claims = "\n".join(f"[{s.id}] {s.claim}" for s in signals)
    result = deps.llm.parse(model=CHEAP_MODEL, system=CONFLICT_SYSTEM, user=claims, schema=Conflicts)
    out = [s.model_copy(deep=True) for s in signals]
    by_id = {s.id: s for s in out}
    for pair in result.pairs:
        a, b = by_id.get(pair.a), by_id.get(pair.b)
        if a is None or b is None or a is b:
            continue
        for x, y in ((a, b), (b, a)):
            if y.id not in x.conflict_with:
                x.conflict_with.append(y.id)
            if not x.conflict:
                x.conflict = True
                x.confidence = _LOWER[x.confidence]
    return out


def _can_retry(retries: int) -> bool:
    """retries counts retries already launched; a thin channel gets MAX_RETRIES of them."""
    return retries < MAX_RETRIES


def _key(s: Signal) -> tuple[str, str]:
    return s.source.url, normalize(s.source.quote)


def source_check(state: RunState, deps: Deps, today: date | None = None) -> dict:
    today = today or date.today()
    errors: list[str] = []
    raw = state.get("raw_signals") or []
    merged = list(state.get("signals") or [])
    seen = {_key(s) for s in merged}
    todo: list[Signal] = []
    for s in raw:  # dedupe before the judge: a repeat of a kept signal costs no call
        if _key(s) not in seen:
            seen.add(_key(s))
            todo.append(s)
    with ThreadPoolExecutor(max_workers=4) as pool:
        checked = list(pool.map(lambda s: check_signal(s, deps, today, errors, state.get("company")), todo))
    merged += [s for s in checked if s is not None]

    retries = state.get("retries", 0)
    prev_retry = state.get("retry_channels") or []
    pass_channels = list(prev_retry) if prev_retry else sorted(
        {s.channel for s in raw} | set(state.get("query_plan") or {}))
    retry: list[str] = []
    low = [c for c in (state.get("low_evidence_channels") or []) if c not in pass_channels]
    for ch in pass_channels:
        strong = sum(1 for s in merged if s.channel == ch and not s.background)
        if strong >= MIN_EVIDENCE:
            continue
        (retry if _can_retry(retries) else low).append(ch)

    try:
        merged = detect_conflicts(merged, deps)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"source_check:conflicts: {exc}")

    out = {"signals": merged, "low_evidence_channels": low, "retry_channels": retry,
           "retries": retries + 1 if retry else retries}
    if errors:
        out["errors"] = list(state.get("errors") or []) + errors
    return out


def after_source_check(state: RunState) -> Literal["research", "touchpoints"]:
    # source_check only returns retry_channels while retries (incl. the one about to run) <= MAX_RETRIES.
    return "research" if state.get("retry_channels") and state.get("retries", 0) <= MAX_RETRIES else "touchpoints"
