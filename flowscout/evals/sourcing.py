"""Sourcing and citation evals (cache-only, reproducible)."""
from collections import Counter
from datetime import date, timedelta

from pydantic import BaseModel

from flowscout.config import CHEAP_MODEL, MAX_SOURCE_AGE_DAYS
from flowscout.fetch import fetch_page
from flowscout.models import CompanyRun
from flowscout.text import quote_in_text


class SourcingReport(BaseModel):
    total: int
    verified: int  # on-page match OR uncached search_citation source
    verified_pct: float | None
    by_tier: dict[str, int]  # verified sources by tier
    undated: int
    stale: int  # older than MAX_SOURCE_AGE_DAYS, non-background
    stale_background: int = 0  # background sources, kept on purpose as context
    verified_on_page: int = 0  # quote re-found in cached page text (stricter)
    verified_on_page_pct: float | None = None
    cached_quote_missing: int = 0
    page_unavailable: int = 0


class Statements(BaseModel):
    items: list[str]


class Entailment(BaseModel):
    statement: str
    supported_by: list[int]


class CitationReport(BaseModel):
    recall: float | None
    precision: float | None
    per_opportunity: list[dict]
    failed: int = 0


def _pct(n: int, d: int) -> float | None:
    return round(100 * n / d, 1) if d else None


def sourcing_eval(run: CompanyRun, deps, today: date | None = None) -> SourcingReport:
    today = today or date.today()
    cutoff = today - timedelta(days=MAX_SOURCE_AGE_DAYS)
    total = on_page = verified = undated = stale = stale_bg = 0
    cached_quote_missing = page_unavailable = 0
    background_urls = {sig.source.url for sig in run.signals if sig.background}
    tiers: Counter[str] = Counter()
    for opp in run.opportunities:
        for s in opp.sources:
            total += 1
            if s.date is None:
                undated += 1
            elif s.date < cutoff:
                if s.url in background_urls:
                    stale_bg += 1
                else:
                    stale += 1
            page = fetch_page(s.url, deps.cache, offline=True)  # cache only, never network
            # a cached error or empty page is no better than no page: both fall back to search-citation credit
            usable = page is not None and page.status == 200 and bool(page.text or page.full_text)
            if usable and (quote_in_text(s.quote, page.text)
                           or (page.full_text and quote_in_text(s.quote, page.full_text))):
                on_page += 1
                verified += 1
                tiers[s.verified_via or "fetched"] += 1
            elif usable:
                cached_quote_missing += 1
            else:
                page_unavailable += 1
                if s.verified_via == "search_citation":
                    verified += 1
                    tiers["search_citation"] += 1
    return SourcingReport(total=total, verified=verified, verified_pct=_pct(verified, total),
                          by_tier=dict(tiers), undated=undated, stale=stale,
                          stale_background=stale_bg,
                          verified_on_page=on_page, verified_on_page_pct=_pct(on_page, total),
                          cached_quote_missing=cached_quote_missing, page_unavailable=page_unavailable)


STATEMENTS_SYSTEM = ("Split the text into its distinct factual statements about the company (launches, "
                     "dates, products, numbers). Skip opinions and recommendations. Return each as a "
                     "short self-contained sentence.")
ENTAIL_SYSTEM = ("Given a statement and numbered source quotes, list the indexes of the quotes that "
                 "directly support the statement. A quote that does not support it must not be listed. "
                 "Return an empty list if none support it. Return the statement unchanged.")


def citation_eval(run: CompanyRun, deps) -> CitationReport:
    per: list[dict] = []
    stmts_total = supported_total = cites_total = cites_useful = failed = 0
    for opp in run.opportunities:
        try:
            statements = deps.llm.parse(model=CHEAP_MODEL, system=STATEMENTS_SYSTEM,
                                        user=opp.whats_happening, schema=Statements).items
            if not statements:
                raise ValueError("no statements extracted")
            quotes = "\n".join(f"[{i}] {s.quote}" for i, s in enumerate(opp.sources))
            useful: set[int] = set()
            supported = 0
            for st in statements:
                ent = deps.llm.parse(model=CHEAP_MODEL, system=ENTAIL_SYSTEM,
                                     user=f"Statement: {st}\n\nQuotes:\n{quotes}", schema=Entailment)
                idx = {i for i in ent.supported_by if 0 <= i < len(opp.sources)}
                supported += bool(idx)
                useful |= idx
        except Exception as e:  # noqa: BLE001 - one bad opportunity must not sink the eval
            failed += 1
            per.append({"opportunity_id": opp.id, "error": f"{type(e).__name__}: {e}"})
            continue
        stmts_total += len(statements)
        supported_total += supported
        cites_total += len(opp.sources)
        cites_useful += len(useful)
        per.append({"opportunity_id": opp.id, "statements": len(statements), "supported": supported,
                    "citations": len(opp.sources), "useful_citations": len(useful)})
    return CitationReport(
        recall=supported_total / stmts_total if stmts_total else None,
        precision=cites_useful / cites_total if cites_total else None,
        per_opportunity=per, failed=failed)
