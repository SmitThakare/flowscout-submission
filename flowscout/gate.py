"""Shipping gate: only claims that pass all four checks are shown in the plan and count in scoring.

A claim (one cited sentence of "What's happening") ships when at least one of its cited sources has:
1. the quote found on the page or its archive copy (verified at research time: verified_via fetched or archive);
2. a date within 12 months of today, or, for an undated page on the company's own domain, a fetch within the last
   30 days ("live page, undated": a product or campaign page that is up now); an undated third-party page fails;
3. a judge verdict "supported" for this claim and source (stored as "sonnet-support" in judge_verdicts);
4. no judge verdict "overstated" for it ("sonnet-overstated").

Other claims move to the idea's `unverified_cited` (shown folded as "Unverified (not counted)"); the idea's sources and
signal ids keep only shipped evidence, so rank scores it on that alone. An idea left with no shipped claim is flagged
`no_support` and shown under "Discovery (needs confirmation)". Runs saved before per-sentence citations treat the
whole "What's happening" as one claim.
"""
from datetime import date, datetime
from urllib.parse import urlsplit

from flowscout.config import MAX_SOURCE_AGE_DAYS
from flowscout.evals.labels import claim_key
from flowscout.models import CitedSentence, CompanyRun, Source

LIVE_PAGE_DAYS = 30


def _own_domain(url: str, domain: str | None) -> bool:
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    root = (domain or "").lower().removeprefix("www.")
    return bool(root) and (host == root or host.endswith("." + root))


def live_page_date(s: Source, domain: str | None, fetched: dict[str, datetime], fallback: datetime | None,
                   today: date) -> date | None:
    """The fetch date of an undated, page-verified source on the company's own domain, when it was fetched within the
    last 30 days; else None."""
    if s.date is not None or s.unverified or s.verified_via not in ("fetched", "archive") or \
            not _own_domain(s.url, domain):
        return None
    when = fetched.get(s.url) or fallback
    if when is None:
        return None
    d = when.date() if isinstance(when, datetime) else when
    return d if 0 <= (today - d).days <= LIVE_PAGE_DAYS else None


def _passes(key, sources: list[Source], supported: dict, overstated: dict, today: date,
            fresh_official: set[str] = frozenset()) -> bool:
    for s in sources:
        on_page = s.verified_via in ("fetched", "archive") and not s.unverified
        recent = (s.date is not None and (today - s.date).days <= MAX_SOURCE_AGE_DAYS) or \
            (s.date_basis == "official" and s.url in fresh_official)
        k = key(s.url)
        if on_page and recent and supported.get(k) is True and overstated.get(k) is not True:
            return True
    return False


def gate_run(run: CompanyRun, supported: dict[str, bool], today: date, overstated: dict[str, bool] | None = None,
             fetched: dict[str, datetime] | None = None) -> tuple[CompanyRun, dict]:
    """`fetched`: url -> fetch time from the page cache; a page missing there falls back to the run's own time."""
    overstated = overstated or {}
    domain = run.company.domain
    signals = []
    for sg in run.signals:
        d = live_page_date(sg.source, domain, fetched or {}, run.meta.run_at, today)
        signals.append(sg if d is None else
                       sg.model_copy(update={"source": sg.source.model_copy(update={"date": d,
                                                                                    "date_basis": "live_page"})}))
    by_id = {s.id: s for s in signals}
    # an official rule or event page (segment trigger) stays current while it is checked: fetched in the last 30 days
    fresh_official = {s.source.url for s in signals if s.source.date_basis == "official"
                      and (w := (fetched or {}).get(s.source.url)) is not None
                      and -1 <= (today - (w.date() if isinstance(w, datetime) else w)).days <= LIVE_PAGE_DAYS}  # -1: UTC
    rid = run.meta.run_id
    stats = {"claims": 0, "moved": 0, "no_support": []}
    opps = []
    for o in run.opportunities:
        cited = o.whats_happening_cited or [CitedSentence(sentence=o.whats_happening, signal_ids=list(o.signal_ids))]
        shipped, moved = [], []
        for c in cited:
            stats["claims"] += 1
            srcs = [by_id[i].source for i in c.signal_ids if i in by_id] or \
                ([] if o.whats_happening_cited else list(o.sources))
            key = lambda url, c=c: claim_key(rid, o.id, c.sentence, url)  # noqa: E731
            (shipped if _passes(key, srcs, supported, overstated, today, fresh_official) else moved).append(c)
        stats["moved"] += len(moved)
        ids = list(dict.fromkeys(i for c in shipped for i in c.signal_ids))
        sources = [by_id[i].source for i in ids if i in by_id] if o.whats_happening_cited else \
            (list(o.sources) if shipped else [])
        if not shipped:
            stats["no_support"].append(o.id)
        update = {"whats_happening_cited": shipped if o.whats_happening_cited else [],
                  "whats_happening": " ".join(c.sentence for c in shipped),
                  "unverified_cited": list(o.unverified_cited) + moved, "no_support": not shipped,
                  "signal_ids": ids if o.whats_happening_cited else (list(o.signal_ids) if shipped else []),
                  "sources": sources}
        if not sources and o.sources:
            # an Opportunity must keep one dated source to stay valid; it still scores nothing: no shipped claim
            update["sources"] = [next((s for s in o.sources if s.date), o.sources[0])]
        opps.append(o.model_copy(update=update))
    return run.model_copy(update={"opportunities": opps, "signals": signals}), stats
