"""Offline evals ($0, cached pages, no model calls): claim checks, ranking from grades, estimate consistency, cost and
latency, and a side-by-side with the old per-opportunity sourcing evaluator on the same runs and pages."""
from datetime import date
from types import SimpleNamespace

from flowscout.evals.claims import claim_checks, claims, source_status
from flowscout.evals.estimates import estimate_checks
from flowscout.evals.sourcing import sourcing_eval
from flowscout.evals.stats import ndcg_at_k, p50_p95, precision_at_k
from flowscout.models import CompanyRun, RunMeta

K = 5
EXAMPLES = 5


def _missed_by_old(run: CompanyRun, cache) -> list[dict]:
    """Claims the old evaluator lets through: their opportunity has at least one source verified on its page (the
    old check's unit), yet the claim itself has no source verified on its page.

    severity "fail": the claim cites nothing, or a cited page loaded and the quote is not on it.
    severity "check": the quote's words are on the page but not the exact quote, or the page could not be checked."""
    pages: dict = {}
    opp_ok = {o.id: any(source_status(s, cache, pages) == "found" for s in o.sources) for o in run.opportunities}
    out = []
    for c in claims(run):
        if not c.per_sentence or not opp_ok.get(c.opp_id):
            continue
        statuses = [source_status(s, cache, pages) for s in c.sources]
        if "found" in statuses:
            continue
        if not c.sources:
            severity, why = "fail", "cites no source"
        elif "missing" in statuses:
            severity, why = "fail", "its cited quote is not on its page"
        elif "reworded" in statuses:
            severity, why = "check", "the quote's words are on its page, but not the exact quote"
        else:
            severity, why = "check", "its cited page could not be checked"
        out.append({"rank": c.opp_rank, "sentence": c.sentence, "severity": severity, "why": why,
                    "urls": list(dict.fromkeys(s.url for s in c.sources))})
    return out


def _grades(run: CompanyRun, reviews: list[dict]) -> list[int]:
    """The latest 0-3 grade per opportunity, in rank order; ungraded opportunities are skipped."""
    latest: dict[str, int] = {}
    for r in sorted((r for r in reviews if r.get("run_id") == run.meta.run_id), key=lambda r: r.get("id", 0)):
        if r.get("grade") is not None:
            latest[r["opportunity_id"]] = r["grade"]
    return [latest[o.id] for o in sorted(run.opportunities, key=lambda o: o.rank) if o.id in latest]


def offline_evals(runs: list[CompanyRun], cache, reviews: list[dict], today: date | None = None,
                  holdout: list[str] = (), metas: list[RunMeta] | None = None) -> dict:
    today = today or date.today()
    hold = {h.lower() for h in holdout}
    companies = []
    for run in runs:
        old = sourcing_eval(run, SimpleNamespace(cache=cache), today=today)
        new = claim_checks(run, cache, today=today)
        est = estimate_checks(run)
        from flowscout.evals.full import _grades as _slots, ranking_metrics
        slots = _slots(run, reviews)  # original rank slots (Stage C), not compressed
        companies.append({
            "company": run.company.name, "run_id": run.meta.run_id, "run_at": run.meta.run_at,
            "holdout": run.company.name.lower() in hold,
            "old": {"total": old.total, "verified_on_page": old.verified_on_page,
                    "page_unavailable": old.page_unavailable, "cached_quote_missing": old.cached_quote_missing,
                    "undated": old.undated, "stale": old.stale},
            "new": {"claims": new.claims, "claims_with_citation": new.claims_with_citation,
                    "claims_supported_on_page": new.claims_supported_on_page, "pairs": new.pairs,
                    "quote_found": new.quote_found, "quote_missing": new.quote_missing,
                    "page_unavailable": new.page_unavailable, "url_loaded": new.url_loaded,
                    "undated": new.undated, "stale": new.stale, "per_sentence": new.per_sentence},
            "failures": new.failures,
            "missed_by_old": _missed_by_old(run, cache),
            "estimates": est,
            "grades": [g for g in slots if g is not None], **ranking_metrics(slots, K),
        })
    metas = metas if metas is not None else [r.meta for r in runs]
    return {"today": today, "holdout": list(holdout), "companies": companies,
            "cost": p50_p95([m.cost_usd for m in metas if m.cost_usd]),
            "duration": p50_p95([m.duration_s for m in metas if m.duration_s]),
            "searches": p50_p95([m.searches for m in metas if m.searches]), "runs_for_cost": len(metas)}


def _one_line(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "n/a"


def _num(x, fmt="{:.2f}") -> str:
    return fmt.format(x) if x is not None else "n/a"


def render_offline_report(res: dict) -> str:
    cs = res["companies"]
    hold = ", ".join(res["holdout"]) if res["holdout"] else "none set yet (add a `Holdout:` line to docs/evals/golden.md)"
    out = [f"# Offline eval report ({res['today']})", "",
           "Code checks on saved plans and their cached pages: no network, no model calls, $0, reproducible.", "",
           f"Holdout: {hold}", "", "| Company | Plan | Run id | Holdout |", "|---|---|---|---|"]
    out += [f"| {c['company']} | {c['run_at']:%Y-%m-%d} | `{c['run_id']}` | {'yes' if c['holdout'] else 'no'} |"
            for c in cs]

    out += ["", "## Old vs new evaluator", "",
            "Same plans, same cached pages. The old evaluator checks each opportunity's source list; the new one checks "
            "each sentence against the sources it cites.", "",
            "| Company | Old: sources with quote on page | Old: page unavailable | New: claims supported on page "
            "| New: claims with a citation | Claims the old check lets through |", "|---|---|---|---|---|---|"]
    for c in cs:
        o, n = c["old"], c["new"]
        older = not n["per_sentence"]
        out.append(f"| {c['company']}{' (older run)' if older else ''} | {_pct(o['verified_on_page'], o['total'])} | "
                   f"{o['page_unavailable']} | "
                   + ("n/a: one claim per idea |" if older else f"{_pct(n['claims_supported_on_page'], n['claims'])} |")
                   + f" {_pct(n['claims_with_citation'], n['claims'])} | "
                   + ("n/a |" if older else f"{len(c['missed_by_old'])} |"))
    out += ["", "Older runs (before per-sentence citations) count each idea as one claim, so their claim numbers are "
                "not comparable and are left out of the comparison."]
    missed = [(c["company"], m) for c in cs for m in c["missed_by_old"]]
    for sev, title in (("fail", "Real failures"), ("check", "Needs a look")):
        group = [(co, m) for co, m in missed if m["severity"] == sev]
        out += ["", f"**Claims the old evaluator passes, the new one flags. {title}: {len(group)}.**", ""]
        out += [f"- {co}, idea #{m['rank']}: \"{m['sentence']}\" ({m['why']}"
                + (f"; {', '.join(m['urls'][:2])}" if m["urls"] else "") + ")" for co, m in group[:EXAMPLES]] or [
            "- None."]
    est_fail = sum(len(c["estimates"].failures) for c in cs)
    out += ["", f"The old evaluator has no estimate check; the new one flags {est_fail} estimate problems (section 6)."]

    out += ["", "## 1. Claim checks", "",
            "| Company | Claims | ≥1 citation | Supported on page | Quote found (pairs) | Page loaded (cached) "
            "| Undated | Stale |", "|---|---|---|---|---|---|---|---|"]
    for c in cs:
        n = c["new"]
        out.append(f"| {c['company']}{'' if n['per_sentence'] else ' (older run: one claim per idea)'} | {n['claims']} "
                   f"| {_pct(n['claims_with_citation'], n['claims'])} | {_pct(n['claims_supported_on_page'], n['claims'])}"
                   f" | {_pct(n['quote_found'], n['pairs'])} | {_pct(n['url_loaded'], n['pairs'])} | {n['undated']} "
                   f"| {n['stale']} |")
    labels = {"quote_missing": "Quote not on its page (page loaded)",
              "quote_reworded": "Quote's words on the page, not the exact quote (needs a look)",
              "no_source_on_page": "Claim with no source verified on its page",
              "no_citation": "Claim with no citation", "page_unavailable": "Page unavailable (not cached or error)",
              "stale": "Source older than 12 months", "undated": "Undated source"}
    for kind, label in labels.items():
        ex = [(c["company"], f) for c in cs for f in c["failures"] if f.kind == kind]
        if not ex:
            continue
        seen, shown = set(), []
        for co, f in ex:  # one example per sentence and page
            if (f.sentence, f.url) not in seen:
                seen.add((f.sentence, f.url))
                shown.append((co, f))
        out += ["", f"**{label}: {len(ex)}.** Examples:", ""]
        out += [f"- {co}, idea #{f.opp_rank}: \"{_one_line(f.sentence, 160)}\"" + (f" · {f.url}" if f.url else "")
                + (f" · quote: \"{_one_line(f.quote, 120)}\"" if kind in ("quote_missing", "quote_reworded") else "")
                for co, f in shown[:EXAMPLES]]

    out += ["", "## 4. Ranking", "",
            "nDCG@5 and precision@5 (grade ≥ 2) from the 0–3 grades given on the plan page.", "",
            "| Company | Graded ideas | nDCG@5 | Precision@5 |", "|---|---|---|---|"]
    out += [f"| {c['company']}{' (holdout)' if c['holdout'] else ''} | {len(c['grades'])} | {_num(c['ndcg5'])} | "
            f"{_num(c['p5'])} |" for c in cs]
    if not any(c["grades"] for c in cs):
        out += ["", "No grades yet: grade ideas on the plan page (Approve/Reject › Add a grade) to fill this in."]

    out += ["", "## 6. Volume estimates", "",
            "Each FlowID range recomputed from its stated inputs (units/yr × reach × identify rate ÷ 12; 50–150%).", ""]
    out += [f"- {c['company']}: {_pct(c['estimates'].consistent, c['estimates'].opportunities)} consistent" for c in cs]
    ef = [(c["company"], f) for c in cs for f in c["estimates"].failures]
    if ef:
        out += ["", "Examples:", ""]
        out += [f"- {co}, idea #{f.rank} ({f.kind.replace('_', ' ')}): {f.detail}" for co, f in ef[:EXAMPLES * 2]]

    out += ["", "## 7. Cost and latency", "", f"Across {res['runs_for_cost']} saved runs.", "",
            "| Measure | p50 | p95 |", "|---|---|---|",
            f"| Cost (USD) | {_num(res['cost'][0])} | {_num(res['cost'][1])} |",
            f"| Duration (minutes) | {_num(res['duration'][0] and res['duration'][0] / 60, '{:.1f}')} | "
            f"{_num(res['duration'][1] and res['duration'][1] / 60, '{:.1f}')} |",
            f"| Searches | {_num(res['searches'][0], '{:.0f}')} | {_num(res['searches'][1], '{:.0f}')} |"]

    out += ["", "## Not measured yet", "",
            "- 2. LLM support judge (Sonnet, reads the page): paid, runs only after approval.",
            "- 3. Judge calibration (TPR, TNR, Cohen's kappa): needs ~60 hand labels.",
            "- 5. Campaign recall: needs golden campaign lists per company.",
            "- 6. Range hit rate: needs real FlowID counts.",
            "- Live URL loads: this report uses the cached page status from the research run."]
    return "\n".join(out) + "\n"
