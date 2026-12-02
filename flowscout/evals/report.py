from flowscout.evals.ranking import JudgeReport, RankingReport
from flowscout.evals.sourcing import CitationReport, SourcingReport
from flowscout.models import RunMeta

CONCURRENCY = 10


def _p(x: float | None, pct: bool = True) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:.1f}%" if pct else f"{x:.1f}"


def _pc(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.1f}%"


def _wrap(txt: str, d: int) -> str:
    return f"({txt})" if d else txt


def _n(k: int) -> str:
    return f" (n={k}, too few to read)" if k < 5 else ""


def render_eval_report(sourcing: SourcingReport, citation: CitationReport | None,
                       ranking: RankingReport, judge: JudgeReport | None, meta: RunMeta) -> str:
    s = sourcing
    tiers = ", ".join(f"{k}: {v}" for k, v in sorted(s.by_tier.items())) or "none"
    cite_only = s.verified - s.verified_on_page
    L = [f"# Eval: {meta.company} ({meta.run_id})", "",
         "## Sourcing", "",
         f"- Opportunity source quotes verified on page (re-found in the cache): "
         f"**{s.verified_on_page}/{s.total} ({_pc(s.verified_on_page_pct)})**",
         f"- +{cite_only} verified by search citation only (no usable cached page); including these: "
         f"{s.verified}/{s.total} ({_pc(s.verified_pct)}), the more generous number",
         f"- Cached page available but quote not found: {s.cached_quote_missing}",
         f"- No usable cached page: {s.page_unavailable}",
         f"- Verified by tier: {tiers}",
         f"- Undated sources: {s.undated}",
         f"- Stale (older than 12 months): {s.stale}; plus {s.stale_background} background sources, "
         "which are older on purpose and kept as context", "",
         "## Citations", ""]
    if citation is None:
        L.append("Skipped (--no-llm).")
    else:
        L += [f"- Citation recall (statements supported by a quote): {_p(citation.recall)}",
              f"- Citation precision (quotes that support a statement): {_p(citation.precision)}",
              f"- Opportunities scored: {len(citation.per_opportunity) - citation.failed}; "
              f"failed and excluded: {citation.failed}"]
    r = ranking
    L += ["", "## Ranking (user labels)", "",
          f"- Labeled opportunities: {r.labeled}; unlabeled opportunities are excluded"]
    if r.labeled == 0:
        L.append("- No reviews yet, so ranking quality is n/a (rate opportunities in the web brief or Slack).")
    L += [f"- Approve rate: {f'{r.approved}/{r.labeled} ' if r.labeled else ''}{_wrap(_p(r.approve_rate), r.labeled)}"
          f"{_n(r.labeled) if r.labeled else ''}",
          f"- Precision@5: {f'{r.top5_hits}/{r.top5_n} ' if r.top5_n else ''}{_wrap(_p(r.precision_at_5), r.top5_n)}"
          + (f" (top-5 by rank among {r.labeled} labeled){_n(r.top5_n)}" if r.top5_n else ""),
          f"- Mean score, approved: {_p(r.mean_score_good, False)} (n={r.n_good}); "
          f"rejected: {_p(r.mean_score_bad, False)} (n={r.n_bad})",
          "", "## Judge rubric", ""]
    if judge is None:
        L.append("Skipped (--no-llm).")
    elif not judge.per_opportunity:
        L.append(f"No opportunities scored (failed: {judge.failed}).")
    else:
        n = len(judge.per_opportunity)
        for label, attr in (("Specific to company", "specific_to_company"), ("Sourced", "sourced"),
                            ("Correct Flowcode product", "correct_flowcode_product"),
                            ("Innovative", "innovative")):
            v = [getattr(x, attr) for x in judge.per_opportunity]
            L.append(f"- {label}: mean {sum(v) / n:.2f} / 5, min {min(v)}, scores <= 2: {sum(x <= 2 for x in v)}")
        L.append(f"- Opportunities judged: {n}; failed: {judge.failed}")
    secs = meta.duration_s * 1000 / CONCURRENCY
    L += ["", "## Cost & speed", "",
          f"- Cost per company: ${meta.cost_usd:,.2f} ({meta.searches} searches, {meta.duration_s:.0f} s)",
          f"- Cost per 1,000 companies: ${meta.cost_usd * 1000:,.2f} (extrapolated from this one run)",
          f"- Time for 1,000 companies: {secs:,.0f} s ({secs / 3600:.1f} h), "
          f"assumes {CONCURRENCY} companies in parallel (extrapolated from this one run)", ""]
    return "\n".join(L)
