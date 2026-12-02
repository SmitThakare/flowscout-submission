"""`make eval`: all nine items measured on the same saved runs and cached pages, before vs after.

Code checks are free and always run. Judge parts (Sonnet claim verification, binary rubric, recommendation rubric)
and MiniCheck run when a judge/verifier is given. Every metric is reported per group as N, mean and range over runs.
"""
from datetime import date

from flowscout.committee import committee_eval
from flowscout.evals import labels as lb
from flowscout.evals.claims import claim_checks
from flowscout.evals.emails import EMAIL_DIMENSIONS, email_eval
from flowscout.evals.estimates import estimate_checks
from flowscout.evals.leaks import leak_check
from flowscout.evals.minicheck import cascade_report
from flowscout.evals.node_faith import node_faithfulness
from flowscout.evals.products import products_eval
from flowscout.evals.ranking import DIMENSIONS, judge_eval, recommendation_means
from flowscout.evals.rubric import rubric_eval
from flowscout.evals.stats import _dcg, p50_p95, precision_at_k
from flowscout.evals.verify import verify_claims

PARTS = {"verify", "minicheck", "rubric", "recommend", "emails"}
NODES = ["touchpoints", "ideate_touchpoints", "account_intel", "journeys_and_match", "rep_kit"]
JUDGE_KEYS = ["link_works", "date_in_window", "relevant_rate", "fact_check_rate", "overstated_rate",
              "all_checks_rate", "minicheck_agreement", "minicheck_escalated", "minicheck_final_agreement",
              "minicheck_cost_saved", "rubric_recall", "rubric_analysis", "rubric_presentation", "rubric_total",
              *[f"rec_{d}" for d in DIMENSIONS], "generated_fact_check_rate", "generated_overstated_rate",
              "ideas_dropped_share", "sentences_dropped_share", "generated_minicheck_support_rate",
              *[f"email_{d}" for d in EMAIL_DIMENSIONS]]
JUDGE_COST_PER_CLAIM = 0.006  # estimate for one Sonnet claim check (~1.5k in, ~300 out at $2/$10 per MTok)


def aggregate(values: list) -> dict:
    xs = [v for v in values if v is not None]
    if not xs:
        return {"n": 0, "mean": None, "min": None, "max": None}
    return {"n": len(xs), "mean": round(sum(xs) / len(xs), 4), "min": min(xs), "max": max(xs)}


def _rate(n, d):
    return n / d if d else None


def _grades(run, reviews) -> list[int | None]:
    """Your 0-3 grade per rank slot, in rank order; None for an idea you haven't graded (slots are never compressed)."""
    latest = {}
    for r in sorted((r for r in reviews if r.get("run_id") == run.meta.run_id and r.get("grade") is not None),
                    key=lambda r: r.get("id", 0)):
        latest[r["opportunity_id"]] = r["grade"]
    return [latest.get(o.id) for o in sorted(run.opportunities, key=lambda o: o.rank)]


def ranking_metrics(slots: list[int | None], k: int = 5) -> dict:
    """nDCG@k and P@k over the original rank slots, withheld (None) unless every top-k slot is labelled; coverage =
    labelled share of the top k."""
    top = slots[:k]
    if not top:
        return {"ndcg5": None, "p5": None, "coverage5": None}
    coverage = sum(g is not None for g in top) / len(top)
    if coverage < 1:
        return {"ndcg5": None, "p5": None, "coverage5": coverage}
    graded = [g for g in slots if g is not None]
    ideal = _dcg(sorted(graded, reverse=True)[:k])
    return {"ndcg5": _dcg(top) / ideal if ideal else None, "p5": precision_at_k(top, k), "coverage5": coverage}


def _minicheck_rate(run, cache, verifier, conn, ex) -> float | None:
    """Share of claims MiniCheck finds supported, over claims whose cited page loaded; verdicts saved when conn."""
    from flowscout.evals.claims import _page_text, claims
    from flowscout.evals.verify import page_window

    scored = supported = 0
    for c in claims(run):
        loaded = [(s, t) for s in c.sources for ok, t in [_page_text(s.url, cache)] if ok]
        if not loaded:
            continue
        src, texts = loaded[0]
        p = verifier.score(page_window(src.quote, c.sentence, texts, size=1500), c.sentence)
        scored += 1
        supported += p >= 0.5
        if p < 0.5:
            ex.setdefault("minicheck_unsupported", []).append({"claim": c.sentence, "url": src.url, "p": round(p, 2)})
        if conn is not None:
            lb.save_verdict(conn, "minicheck", run.meta.run_id,
                            lb.claim_key(run.meta.run_id, c.opp_id, c.sentence, src.url), p >= 0.5)
    return _rate(supported, scored)


def run_metrics(run, cache, llm, verifier, conn, today, parts, reviews) -> tuple[dict, dict]:
    m, ex = {}, {}
    meta = run.meta
    m.update(cost_usd=meta.cost_usd, duration_min=meta.duration_s / 60 if meta.duration_s else None,
             searches=meta.searches or None, input_tokens=meta.input_tokens or None,
             output_tokens=meta.output_tokens or None, opportunities=len(run.opportunities))
    page_verified = [s for s in run.signals if s.source.verified_via in ("fetched", "archive")]
    m["excerpt_share"] = _rate(sum(1 for s in page_verified if s.source.excerpt), len(page_verified))
    cc = claim_checks(run, cache, today=today)
    m["claims_supported_on_page"] = _rate(cc.claims_supported_on_page, cc.claims)
    m["quote_found_rate"] = _rate(cc.quote_found, cc.pairs)
    ex["quote_missing"] = [{"claim": f.sentence, "url": f.url} for f in cc.examples("quote_missing", 3)]
    for row in node_faithfulness(run):
        m[f"node_{row['node']}_error_rate"] = row["rate"]
        ex.setdefault("node_errors", []).extend({"node": row["node"], **e} for e in row["examples"])
    est = estimate_checks(run)
    m["estimates_consistent"] = _rate(est.consistent, est.opportunities)
    pe = products_eval(run)
    m["products_correct"] = pe["rate"]
    ex["products"] = pe["failures"][:3]
    lk = leak_check(run)
    m["leaks"] = lk["leaks"]
    ex["leaks"] = lk["findings"][:3]
    ce = committee_eval(run)
    m["committee_verified"] = ce["rate"]
    m["committee_likely"] = ce["likely_rate"]
    m["people_quote_on_page"] = ce["people_quote_on_page"]
    ex["committee"] = ce["verified_examples"]
    m["unverified_share"] = _rate(sum(1 for s in run.signals if s.source.unverified), len(run.signals))
    generated = (run.model_copy(update={"opportunities": run.generated_opportunities})
                 if run.generated_opportunities else None)
    if generated is not None:  # what the skeptic and the ground filter removed or rewrote
        shipped = {(o.id, c.sentence) for o in run.opportunities for c in o.whats_happening_cited}
        gen = [(o.id, c.sentence) for o in run.generated_opportunities for c in o.whats_happening_cited]
        m["ideas_dropped_share"] = _rate(len({o.id for o in run.generated_opportunities}
                                             - {o.id for o in run.opportunities}), len(run.generated_opportunities))
        m["sentences_dropped_share"] = _rate(sum(1 for g in gen if g not in shipped), len(gen))
    if verifier is not None:  # free faithfulness measure: MiniCheck on every claim whose cited page loaded
        m["minicheck_support_rate"] = _minicheck_rate(run, cache, verifier, conn, ex)
        m["minicheck_verifier"] = verifier.name
        if generated is not None:
            m["generated_minicheck_support_rate"] = _minicheck_rate(generated, cache, verifier, None, {})
    from flowscout.evals.search import campaign_recall, load_golden, search_efficiency
    golden = next((g for w in run.company.name.lower().split() if (g := load_golden(w))), [])
    if golden:
        rec = campaign_recall(run, golden)
        m["campaign_recall"] = rec["recall"]
        m["campaign_recall_evidence"] = rec["in_evidence"] / rec["total"]
        ex.setdefault("campaigns_missed", []).extend({"name": n} for n in rec["missed"])
    eff = search_efficiency(run)
    m["searches_per_verified_signal"] = eff["searches_per_verified_signal"]
    m["queries_with_verified_signal"] = eff["share_of_queries_with_a_verified_signal"]
    grades = _grades(run, reviews)
    m.update(ranking_metrics(grades))  # original rank slots; withheld unless the top 5 is fully labelled
    if llm is not None and "verify" in parts:
        v = verify_claims(run, cache, llm, today=today)
        j = v.judged
        m.update(link_works=_rate(v.link_works, v.claims), date_in_window=_rate(v.date_in_window, v.claims),
                 relevant_rate=_rate(v.relevant, j), fact_check_rate=_rate(v.fact_check, j),
                 overstated_rate=_rate(v.overstated, j), all_checks_rate=_rate(v.all_checks, v.claims))
        ex["verify"] = [{"check": f.check, "claim": f.claim, "url": f.url, "why": f.reasoning[:200]}
                        for f in v.failures if f.check in ("fact_check", "overstated", "relevant")][:3]
        if generated is not None:
            g = verify_claims(generated, cache, llm, today=today)
            m.update(generated_fact_check_rate=_rate(g.fact_check, g.judged),
                     generated_overstated_rate=_rate(g.overstated, g.judged))
        if conn is not None:
            for d in v.verdicts:
                key = lb.claim_key(run.meta.run_id, d["opp_id"], d["claim"], d["url"])
                lb.save_verdict(conn, "sonnet-support", run.meta.run_id, key, d["supported"])
                lb.save_verdict(conn, "sonnet-overstated", run.meta.run_id, key, d["overstated"])
                lb.save_verdict(conn, "sonnet-relevant", run.meta.run_id, key, d["relevant"])
        if verifier is not None and "minicheck" in parts and v.verdicts:
            mc = cascade_report(v.verdicts, {d["claim"]: d["doc"] for d in v.verdicts}, verifier,
                                JUDGE_COST_PER_CLAIM)
            m.update(minicheck_agreement=mc["agreement"], minicheck_escalated=mc["escalated_share"],
                     minicheck_final_agreement=mc["final_agreement"], minicheck_cost_saved=mc["cost_saved_usd"])
            m["minicheck_verifier"] = mc["verifier"]
            ex["minicheck"] = mc["disagreements"]
            if conn is not None:
                for d in v.verdicts:
                    p = verifier.score(d["doc"], d["claim"])
                    lb.save_verdict(conn, "minicheck", run.meta.run_id,
                                    lb.claim_key(run.meta.run_id, d["opp_id"], d["claim"], d["url"]), p >= 0.5)
    em = email_eval(run, llm if "emails" in parts else None, conn=conn)
    m["email_over_120_words"] = em["over_120_words"]
    m["email_template_share"] = em["template_share"]
    for r in ("generic_ask", "contradictory_date", "no_question"):
        m[f"email_{r}"] = em.get(f"{r}_share")
    for d in EMAIL_DIMENSIONS:
        if em["means"][d] is not None:
            m[f"email_{d}"] = em["means"][d]
    ex["emails_low"] = em["low"]
    if llm is not None and "rubric" in parts:
        rb = rubric_eval(run, llm, today=today)
        for g, v in rb["by_group"].items():
            m[f"rubric_{g}"] = v["rate"]
        m["rubric_total"] = rb["rate"]
        ex["rubric"] = rb["failures"][:3]
    if llm is not None and "recommend" in parts:
        from types import SimpleNamespace
        rec = recommendation_means(judge_eval(run, SimpleNamespace(llm=llm)))
        for d in DIMENSIONS:
            m[f"rec_{d}"] = rec[d]
    return m, ex


def full_eval(groups: dict, cache, llm, verifier, conn, today: date | None = None, parts=PARTS,
              reviews: list | None = None) -> dict:
    today = today or date.today()
    reviews = reviews or []
    out = {"today": today, "groups": {}, "calibration": {}}
    for name, runs in groups.items():
        per_run, examples = [], {}
        for run in runs:
            m, ex = run_metrics(run, cache, llm, verifier, conn, today, parts, reviews)
            print(f"evaluated {name}: {run.meta.run_id}", flush=True)
            per_run.append({"run_id": run.meta.run_id, **m})
            for k, v in ex.items():
                examples.setdefault(k, []).extend(v)
        keys = sorted({k for r in per_run for k, v in r.items() if k != "run_id" and not isinstance(v, str)}
                      | set(JUDGE_KEYS))  # judge metrics are listed even when not run, as "not measured"
        out["groups"][name] = {"runs": per_run, "examples": examples,
                               "metrics": {k: aggregate([r.get(k) for r in per_run]) for k in keys}}
        costs = [r["cost_usd"] for r in per_run if r.get("cost_usd")]
        mins = [r["duration_min"] for r in per_run if r.get("duration_min")]
        out["groups"][name]["cost_p50_p95"] = p50_p95(costs)
        out["groups"][name]["duration_p50_p95"] = p50_p95(mins)
    if conn is not None:
        out["calibration"] = {j: lb.calibration(conn, j) for j in ("sonnet-support", "minicheck")}
        out["role_fit_labels"] = lb.labels(conn, "role_fit")
        out["email_grades"] = lb.email_agreement(conn)
    return out


# ---------- report ----------

def _f(a: dict, pct: bool) -> str:
    if not a or a["n"] == 0:
        return "not measured"
    fmt = (lambda x: f"{100 * x:.0f}%") if pct else (lambda x: f"{x:,.2f}")
    rng = f" ({fmt(a['min'])}–{fmt(a['max'])})" if a["n"] > 1 else ""
    return f"{fmt(a['mean'])}{rng}, N={a['n']}" + (", early" if a["n"] < 3 else "")


def _change(b: dict, a: dict, pct: bool) -> str:
    if not b or not a or b.get("mean") is None or a.get("mean") is None:
        return "—"
    d = a["mean"] - b["mean"]
    return f"{d * 100:+.0f} pts" if pct else f"{d:+,.2f}"


def _table(res, rows) -> list[str]:
    g = res["groups"]
    b, a = g.get("before", {}).get("metrics", {}), g.get("after", {}).get("metrics", {})
    out = ["| Metric | Before | After | Change |", "|---|---|---|---|"]
    for key, label, pct in rows:
        out.append(f"| {label} | {_f(b.get(key), pct)} | {_f(a.get(key), pct)} | {_change(b.get(key), a.get(key), pct)} |")
    return out


def _groups_table(res, names, rows) -> list[str]:
    """One column per group (e.g. full vs cheap profile, or another company)."""
    g = res["groups"]
    names = [n for n in names if n in g]
    out = ["| Metric | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for key, label, pct in rows:
        out.append(f"| {label} | " + " | ".join(_f(g[n]["metrics"].get(key), pct) for n in names) + " |")
    return out


GENERATED_ROWS = [("generated_fact_check_rate", "Judge faithfulness: generated (before skeptic and ground)", True),
                  ("fact_check_rate", "Judge faithfulness: shipped", True),
                  ("generated_overstated_rate", "Overstated: generated", True),
                  ("overstated_rate", "Overstated: shipped", True),
                  ("generated_minicheck_support_rate", "MiniCheck support: generated", True),
                  ("minicheck_support_rate", "MiniCheck support: shipped", True),
                  ("ideas_dropped_share", "Ideas dropped by the skeptic or ground filter", True),
                  ("sentences_dropped_share", "Cited sentences dropped or rewritten", True),
                  ("unverified_share", "Signals whose quote is unverified (scored 0)", True)]


def _examples(res, key, fmt) -> list[str]:
    ex = res["groups"].get("after", {}).get("examples", {}).get(key) or \
        res["groups"].get("before", {}).get("examples", {}).get(key) or []
    return [f"- {fmt(e)}" for e in ex[:3]] or ["- None found."]


def render_report(res: dict) -> str:
    g = res["groups"]
    out = [f"# Flowscout eval report ({res['today']})", "",
           "Same evaluator on every run; pages from the cache only (reproducible). Before = today's pipeline; "
           "after = with items 1–9. Each cell: mean (range), N = number of runs.", "", "## Summary", ""]
    out += _table(res, [("claims_supported_on_page", "Claims with a source verified on its page", True),
                        ("minicheck_support_rate", "Claims MiniCheck finds supported by the page (local, $0)", True),
                        ("fact_check_rate", "Claims the judge finds supported by the page (faithfulness)", True),
                        ("overstated_rate", "Overstated claims", True),
                        ("rubric_total", "Binary rubric pass rate (20 checks)", True),
                        ("cost_usd", "Cost per company (USD)", False),
                        ("duration_min", "Minutes per company", False)])
    out += ["", "## Generated vs shipped", "",
            "Generated = the ideas as journeys_and_match wrote them; shipped = after the skeptic and the ground "
            "filter. Runs saved before this was recorded show \"not measured\".", ""]
    out += _groups_table(res, ["before", "after", "cheap"], GENERATED_ROWS)
    others = [n for n in g if n not in ("before", "after")]
    if others:
        out += ["", "## Full vs cheap profile, other companies", "",
                "after = full profile (Navimow); cheap = FLOWSCOUT_PROFILE=cheap; other columns are other companies.", ""]
        out += _groups_table(res, ["after", *others],
                             [("fact_check_rate", "Judge faithfulness (shipped)", True),
                              ("minicheck_support_rate", "MiniCheck support (shipped)", True),
                              ("claims_supported_on_page", "Claims with a source verified on its page", True),
                              ("opportunities", "Ideas shipped", False),
                              ("campaign_recall", "Golden campaign mentions found", True),
                              ("searches_per_verified_signal", "Searches per page-verified signal", False),
                              ("cost_usd", "Cost per company (USD)", False),
                              ("duration_min", "Minutes per company", False)])
    out += ["", "## Campaign recall and search efficiency", "",
            "Golden list: docs/evals/golden_navimow.md (8 known campaigns, each sourced). Search efficiency is by "
            "channel: a planned query counts as yielding when its channel produced a page-verified signal "
            "(per-query results aren't stored).", ""]
    out += _table(res, [("campaign_recall", "Golden campaign mentions found (evidence or plan)", True),
                        ("campaign_recall_evidence", "Golden campaign mentions in the evidence", True),
                        ("searches_per_verified_signal", "Searches per page-verified signal", False),
                        ("queries_with_verified_signal", "Planned queries whose channel yielded a verified signal", True)])
    out += ["", "Missed campaigns:", ""]
    out += _examples(res, "campaigns_missed", lambda e: e["name"])
    out += ["", "## 1. Page excerpts (arXiv 2607.12257)", ""]
    out += _table(res, [("excerpt_share", "Page-verified signals carrying a ~1,500-char excerpt", True),
                        ("minicheck_support_rate", "Cited-claim faithfulness (MiniCheck, local)", True),
                        ("fact_check_rate", "Cited-claim faithfulness (judge)", True),
                        ("quote_found_rate", "Claim–source pairs whose quote is on the page", True),
                        ("input_tokens", "Input tokens per run", False)])
    out += ["", "Failure examples (quote not on its page):", ""]
    out += _examples(res, "quote_missing", lambda e: f"\"{e['claim'][:140]}\" · {e['url']}")
    out += ["", "## 2. Claim verification (arXiv 2605.06635; date check is our addition)", ""]
    out += _table(res, [("all_checks_rate", "Claims passing all checks", True), ("link_works", "Link works", True),
                        ("relevant_rate", "Relevant content (judge)", True), ("fact_check_rate", "Fact check (judge)", True),
                        ("date_in_window", "Dated within 12 months (our addition)", True)])
    out += ["", "Failure examples:", ""]
    out += _examples(res, "verify", lambda e: f"{e['check']}: \"{e['claim'][:120]}\" · {e['url']} · {e['why']}")
    out += ["", "## 3. MiniCheck cascade (arXiv 2404.10774)", ""]
    out += _table(res, [("minicheck_support_rate", "Claims MiniCheck finds supported (every claim with a page)", True),
                        ("minicheck_agreement", "MiniCheck agrees with the Claude judge", True),
                        ("minicheck_escalated", "Claims escalated to the judge", True),
                        ("minicheck_final_agreement", "Cascade agrees with judging everything", True),
                        ("minicheck_cost_saved", "Judge cost saved per run (USD)", False)])
    verifier_names = {r.get("minicheck_verifier") for grp in g.values() for r in grp["runs"]} - {None}
    out += ["", f"Verifier used: {', '.join(sorted(verifier_names)) or 'not run'}.", "",
            "Claims MiniCheck finds unsupported:", ""]
    out += _examples(res, "minicheck_unsupported", lambda e: f"\"{e['claim'][:140]}\" · {e['url']} · p={e['p']}")
    out += ["", "Disagreements with the Claude judge:", ""]
    out += _examples(res, "minicheck", lambda e: f"\"{e['claim'][:120]}\" MiniCheck {e['minicheck']}, judge "
                                                 f"{'supported' if e['judge'] else 'not supported'} · {e['url']}")
    out += ["", "## 4. Skeptic (CoVe, arXiv 2309.11495) and calibration rules", ""]
    out += _table(res, [("overstated_rate", "Overstated claims (judge)", True)])
    out += ["", "## 5. Per-node faithfulness (arXiv 2608.24306)", ""]
    out += _table(res, [(f"node_{n}_error_rate", f"{n}: items with an error", True) for n in NODES])
    out += ["", "Examples:", ""]
    out += _examples(res, "node_errors", lambda e: f"{e['node']} · {e['type']}: {e['detail'][:160]}")
    out += ["", "## 6. Binary rubric (DeepResearch Bench II, arXiv 2601.08536)", ""]
    out += _table(res, [("rubric_recall", "Information recall", True), ("rubric_analysis", "Analysis", True),
                        ("rubric_presentation", "Presentation", True), ("rubric_total", "All 20 checks", True)])
    out += ["", "Failed checks:", ""]
    out += _examples(res, "rubric", lambda e: f"{e['id']}: {e['check']} · {e['reasoning'][:140]}")
    out += ["", "## 7. Recommendation rubric (arXiv 2601.12338; realism over novelty, ICLR 2026)", ""]
    out += _table(res, [(f"rec_{d}", d.replace("_", " ").capitalize() + " (1–5)", False) for d in DIMENSIONS])
    canary = res.get("canary")
    out += ["", f"Generic-idea canary: {'specificity ' + str(canary['specificity']) + (' (pass: ≤ 2)' if canary['passes'] else ' (FAIL: should be ≤ 2)') if canary else 'not run'}."]
    out += ["", "## 8. Products, clarify, leaks (CRMArena-Pro, arXiv 2505.18878)", ""]
    out += _table(res, [("products_correct", "Ideas with correct Flowcode products", True),
                        ("leaks", "Leaks in customer-facing text", False)])
    cl = res.get("clarify")
    if cl:
        out += ["", f"Clarify step: {cl['correct']}/{cl['n']} names handled correctly (ambiguous names asked, clear "
                    "names resolved).", ""]
        out += [f"- {c['query']}: expected {'question' if c['ambiguous'] else 'resolved'}, got {c['got']}"
                + (f" · \"{c['clarify']}\"" if c.get("clarify") else "") for c in cl["cases"]]
    out += ["", "## 9. Buying committee (practitioner practice, not research)", ""]
    out += _table(res, [("committee_verified", "Roles with a verified person", True),
                        ("committee_likely", "Roles with a likely person", True),
                        ("people_quote_on_page", "People whose quote is on the page", True)])
    rf = res.get("role_fit_labels") or {}
    out += ["", f"Role fit (your labels): {100 * sum(rf.values()) / len(rf):.0f}% fit, N={len(rf)}." if rf else
            "Role fit: awaiting your labels on /evals/label."]
    out += ["", "## 10. Emails (practitioner practice; Sonnet judge 1–5)", ""]
    out += _table(res, [*[(f"email_{d}", d.replace("_", " ").capitalize() + " (1–5)", False) for d in EMAIL_DIMENSIONS],
                        ("email_over_120_words", "Emails over 110 words", True),
                        ("email_template_share", "Top-3 drafts from the grounded template", True),
                        ("email_generic_ask", "Emails with a generic meeting ask (code)", True),
                        ("email_contradictory_date", "Emails with a self-contradicting date (code)", True),
                        ("email_no_question", "Emails asking no question (code)", True)])
    ec = res.get("email_canary")
    out += ["", "Generic-email canary: " + (f"personalization {ec['personalization']}, specificity "
            f"{ec['specificity']}" + (" (pass: ≤ 2)" if ec["passes"] else " (FAIL: should be ≤ 2)") if ec
            else "not run") + "."]
    eg = res.get("email_grades") or {}
    out += ["", (f"Email grades (your labels): N={eg['n']}, your mean {eg['human_mean']:.2f}, judge mean "
                 f"{eg['judge_mean']:.2f}, mean difference {eg['mean_abs_diff']:.2f}, within 1 point "
                 f"{100 * eg['within_1']:.0f}%.") if eg.get("n") else
            "Email grades (your labels): no grades yet (grade emails 1–5 on /evals/label)."]
    out += ["", "## Ranking (your 0–3 grades)", ""]
    out += ["Original rank slots; withheld unless all top-5 ideas of a run are labelled.", ""]
    out += _table(res, [("coverage5", "Top-5 label coverage", True), ("ndcg5", "nDCG@5", False),
                        ("p5", "Precision@5 (grade ≥ 2)", False)])
    out += ["", "## Judge calibration (your labels vs each judge)", ""]
    cal = res.get("calibration") or {}
    for judge, c in cal.items():
        out.append(f"- {judge}: " + (f"N={c['n']}, TPR {c['tpr']}, TNR {c['tnr']}, Cohen's kappa {c['kappa']}"
                                     if c["n"] else "no labels yet (label claim–URL pairs on /evals/label)"))
    out += ["", "## Cost and latency", ""]
    for name, grp in g.items():
        c50, c95 = grp["cost_p50_p95"]
        d50, d95 = grp["duration_p50_p95"]
        if c50 is None:
            continue
        time = (f"; time p50 {d50:.1f} min, p95 {d95:.1f} min" if d50 is not None else "; time not recorded")
        hours = (f" and {d50 * 1000 / 60 / 10:,.0f} hours with 10 workers in parallel" if d50 is not None else "")
        out += [f"- {name}: cost p50 ${c50:.2f}, p95 ${c95:.2f}{time} (N={len(grp['runs'])}). "
                f"Per 1,000 companies: about ${c50 * 1000:,.0f}{hours}."]
    return "\n".join(out) + "\n"
