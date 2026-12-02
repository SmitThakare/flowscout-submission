"""Claim verification (item 2).

Onweller et al., "Cited but Not Verified: Parsing and Evaluating Source Attribution in LLM Deep Research Agents"
(arXiv 2605.06635, May 2026) score each citation-claim pair on three checks: Link Works (URL accessibility), Relevant
Content (topical alignment) and Fact Check (factual accuracy against the source); frontier models reach only 39-77%
factual accuracy. We run the same three per claim, on cached pages, plus one check of our own (not from the paper):
the cited source is dated within the 12-month window.

The judge is Sonnet (JUDGE_MODEL), a different model from the Haiku and Opus that write the plan, and it gives its
reasoning before its verdicts (field order of ClaimVerdict).
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

from pydantic import BaseModel

from flowscout.config import JUDGE_MODEL, MAX_SOURCE_AGE_DAYS
from flowscout.evals.claims import _page_text, claims
from flowscout.excerpts import excerpt_around
from flowscout.models import CompanyRun

PAGE_CHARS = 3000

JUDGE_SYSTEM = """You check one claim from a sales research brief against the web page it cites.
Write your reasoning first, then three verdicts:
- relevant: the page is about this company and the topic of the claim.
- supported: everything the claim states (facts, names, numbers, dates) is stated by the page text you were given.
- overstated: the claim says more than the page does (e.g. "plans" written as "launched", an estimate written as a
  fact, a past event written as current or upcoming, a vague mention written as a firm commitment).
Judge only from the page text given. If the page text does not mention something, it is not supported."""

JUDGE_USER = """Company: {company}
Today: {today}
Claim: {claim}
Cited URL: {url}
Quote the research step took from this page: {quote}

Page text around the quote:
{page}"""


class ClaimVerdict(BaseModel):
    reasoning: str
    relevant: bool
    supported: bool
    overstated: bool


@dataclass
class VerifyFailure:
    check: str  # link_works | relevant | fact_check | date_in_window | overstated
    opp_rank: int
    claim: str
    url: str = ""
    reasoning: str = ""


@dataclass
class VerifyReport:
    claims: int = 0
    judged: int = 0
    link_works: int = 0
    date_in_window: int = 0
    relevant: int | None = None
    fact_check: int | None = None
    overstated: int | None = None
    all_checks: int | None = None
    failures: list[VerifyFailure] = field(default_factory=list)
    verdicts: list[dict] = field(default_factory=list)  # per judged claim, for calibration and MiniCheck agreement


def page_window(quote: str, claim: str, texts: list[str], size: int = PAGE_CHARS) -> str:
    """The page around the quote, else around the claim's words, else the start of the page."""
    for anchor in (quote, claim):
        for t in texts:
            ex = excerpt_around(anchor, t, size)
            if ex:
                return ex
    return " ".join((texts[0] if texts else "")[:size].split())


def verify_claims(run: CompanyRun, cache, llm, today: date | None = None, skip_errors: bool = False) -> VerifyReport:
    """`skip_errors`: a judge call that fails records no verdict for that claim (the live gate then holds the claim
    back: fail closed) instead of stopping the whole check."""
    today = today or date.today()
    cutoff = today - timedelta(days=MAX_SOURCE_AGE_DAYS)
    rep = VerifyReport()
    judging = llm is not None
    if judging:
        rep.relevant = rep.fact_check = rep.overstated = rep.all_checks = 0
    for c in claims(run):
        rep.claims += 1
        loaded = [(s, texts) for s in c.sources for ok, texts in [_page_text(s.url, cache)] if ok]
        link = bool(loaded)
        dated = any(s.date is not None and s.date >= cutoff for s in c.sources)
        rep.link_works += link
        rep.date_in_window += dated
        if not link:
            rep.failures.append(VerifyFailure("link_works", c.opp_rank, c.sentence,
                                              c.sources[0].url if c.sources else ""))
        if not dated:
            rep.failures.append(VerifyFailure("date_in_window", c.opp_rank, c.sentence,
                                              c.sources[0].url if c.sources else ""))
        if not (judging and link):
            continue
        src, texts = loaded[0]
        window = page_window(src.quote, c.sentence, texts)
        try:
            v = llm.parse(model=JUDGE_MODEL, system=JUDGE_SYSTEM, schema=ClaimVerdict,
                          user=JUDGE_USER.format(company=run.company.name, today=today, claim=c.sentence, url=src.url,
                                                 quote=src.quote, page=window))
        except Exception as exc:  # noqa: BLE001
            if not skip_errors:
                raise
            rep.failures.append(VerifyFailure("judge_error", c.opp_rank, c.sentence, src.url, str(exc)))
            continue
        rep.judged += 1
        rep.relevant += v.relevant
        rep.fact_check += v.supported
        rep.overstated += v.overstated
        rep.all_checks += v.relevant and v.supported and dated
        rep.verdicts.append({"opp_rank": c.opp_rank, "opp_id": c.opp_id, "claim": c.sentence, "url": src.url,
                             "relevant": v.relevant, "supported": v.supported, "overstated": v.overstated,
                             "reasoning": v.reasoning, "doc": window})
        for check, ok in (("relevant", v.relevant), ("fact_check", v.supported), ("overstated", not v.overstated)):
            if not ok:
                rep.failures.append(VerifyFailure(check, c.opp_rank, c.sentence, src.url, v.reasoning))
    return rep
