import argparse
import os
import sys
from pathlib import Path


def load_dotenv(path: Path | None = None) -> None:
    """Read KEY=VALUE lines from <repo root>/.env; never override variables already set; skip empty values."""
    if path is None:
        from flowscout.config import ROOT_DIR
        path = ROOT_DIR / ".env"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip().removeprefix("export ").strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        # An empty value (e.g. a copied .env.example) is skipped: it must not shadow credentials.
        if key and val and key not in os.environ:
            os.environ[key] = val


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="flowscout")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("company", help="research a company")
    c.add_argument("query")
    c.add_argument("--offline", action="store_true")
    sub.add_parser("replay", help="print a saved run").add_argument("run_id")
    sub.add_parser("brand", help="add the brand header and 'At a glance' card to a saved run (about 1 cent)"
                   ).add_argument("run_id")
    sub.add_parser("recheck", help="re-verify a saved run's search-snippet quotes against cached pages ($0)"
                   ).add_argument("run_id")
    sm = sub.add_parser("sample", help="write a saved run to samples/ as .json and .md, emails and phones removed ($0)")
    sm.add_argument("run_id")
    sm.add_argument("--name", default=None)
    sm.add_argument("--out", default="samples")
    sub.add_parser("load", help="load a saved run's JSON (e.g. samples/navimow.json) into the local database"
                   ).add_argument("path")
    cat = sub.add_parser("catalog", help="Flowcode catalog")
    cat.add_argument("action", choices=["build"])
    cat.add_argument("--dry-run", action="store_true",
                     help="discover pages and print the planned model calls, then stop")
    cat.add_argument("--max-cost", type=float, default=5.00,
                     help="stop issuing model calls once this many USD are spent (default 5.00)")
    ev = sub.add_parser("evals", help="offline eval report over the newest plan per company ($0, cached pages); "
                                      "--full: the before/after report of docs/evals/runs.json")
    ev.add_argument("--full", action="store_true")
    ev.add_argument("--no-judge", action="store_true", help="free code checks only")
    ev.add_argument("--no-minicheck", action="store_true", help="skip the local MiniCheck model")
    ev.add_argument("--label-set", action="store_true",
                    help="pick the 60-pair priority set and the top ideas to label (from docs/evals/runs.json)")
    e = sub.add_parser("eval", help="evaluate a run")
    e.add_argument("run_id")
    e.add_argument("--no-llm", action="store_true", help="skip citation and judge evals (no API cost)")
    x = sub.add_parser("export", help="export approved opportunities")
    x.add_argument("target", choices=["hubspot"])
    x.add_argument("run_ids", nargs="*", help="runs to export (default: all saved runs)")
    x.add_argument("--out", default=None, help="CSV path (default: outputs/hubspot_import.csv)")
    sub.add_parser("serve", help="run the web app").add_argument("--port", type=int, default=8000)
    sub.add_parser("slack", help="run the Slack bot (Socket Mode)")
    sg = sub.add_parser("segment", help="the active segment: plan ($0), leaderboard ($0), run missing companies (asks)")
    sgsub = sg.add_subparsers(dest="action", required=True)
    sgsub.add_parser("plan", help="which seed companies have a saved plan, and what the rest would cost ($0)")
    sgsub.add_parser("leaderboard", help="rank the saved plans and write outputs/segments/ ($0)")
    sr = sgsub.add_parser("run", help="research the seed companies without a plan (paid; asks first)")
    sr.add_argument("--max", type=int, default=None, help="research at most this many companies")
    sr.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    w = sub.add_parser("watch", help="watch companies for free and ask before any paid re-run")
    wsub = w.add_subparsers(dest="action", required=True)
    wsub.add_parser("add", help="watch a company that has a saved plan").add_argument("company")
    wsub.add_parser("remove", help="stop watching a company").add_argument("company")
    wsub.add_parser("list", help="watched companies and pending suggestions")
    wc = wsub.add_parser("check", help="free check of every watched company ($0); cron-friendly")
    wc.add_argument("--no-alert", action="store_true", help="do not post new suggestions to Slack")
    wa = wsub.add_parser("approve", help="approve a suggestion: runs paid research after you confirm")
    wa.add_argument("id", type=int)
    wa.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    wsub.add_parser("dismiss", help="dismiss a suggestion (no cost)").add_argument("id", type=int)
    sub.add_parser("ping")
    return p


def _segment(args, service) -> int:
    import json
    from datetime import date

    from flowscout import segment_mode as sm
    from flowscout import watch
    from flowscout.config import OUTPUTS_DIR
    from flowscout.render.segment import segment_markdown

    deps = service.default_deps(offline=True)
    seg = deps.segment
    rows = sm.plan(deps.conn, seg.seed_companies)
    if args.action == "plan":
        missing = [r for r in rows if not r["run_id"]]
        print(f"{seg.name}: {len(rows) - len(missing)} of {len(rows)} seed companies have a saved plan")
        for r in rows:
            print(f"  {r['seed']}: " + (f"{r['company']} ({r['run_at']:%b %d})" if r["run_id"]
                                       else f"no plan yet, about ${r['est_cost']:.2f}"))
        if missing:
            print(f"Researching the {len(missing)} missing would cost about ${sum(r['est_cost'] for r in missing):.2f}"
                  " (flowscout segment run asks before spending).")
        return 0
    if args.action == "leaderboard":
        runs = sm.latest_runs(deps.conn, seg.seed_companies)
        if not runs:
            print("no saved plans for this segment yet; run flowscout segment plan")
            return 1
        today = date.today()
        board, ins = sm.leaderboard(runs, today), sm.insights(runs, today)
        out = OUTPUTS_DIR / "segments"
        out.mkdir(parents=True, exist_ok=True)
        slug = service.slugify(seg.name)
        (out / f"{slug}.json").write_text(json.dumps({"segment": seg.name, "prospects": board, "insights": ins},
                                                     default=str, indent=2))
        (out / f"{slug}.md").write_text(segment_markdown(seg.name, board, ins, rows))
        for p in board:
            e = p["est_monthly_flowids"]
            print(f"{p['rank']}. {p['company']}: score {p['total_score']}, {e['low']:,}-{e['high']:,} FlowIDs/mo "
                  f"(model estimate), confidence {p['confidence']}")
        print(out / f"{slug}.md")
        return 0
    missing = [r for r in rows if not r["run_id"]][: args.max]
    if not missing:
        print("every seed company already has a saved plan; nothing to spend")
        return 0
    total = sum(r["est_cost"] for r in missing)
    print(f"This researches {len(missing)} companies: {', '.join(r['seed'] for r in missing)}.\n"
          f"Real searches and model calls, about ${total:.2f} in all and about 13 minutes each.")
    if not args.yes and input("Type yes to spend it: ").strip().lower() != "yes":
        print("not approved; nothing was spent")
        return 1
    live = service.default_deps()
    spent = 0.0
    for r in missing:
        try:
            run = service.run_company(r["seed"], live)
        except Exception as exc:  # noqa: BLE001 - one company failing never stops the segment
            print(f"  {r['seed']}: failed ({exc})")
            continue
        spent += run.meta.cost_usd
        print(f"  {r['seed']}: /runs/{run.meta.run_id} (${run.meta.cost_usd:.2f})")
        try:
            watch.add(live.conn, run.company.name)
        except watch.WatchError as exc:
            print(f"    not watched: {exc}")
    print(f"spent ${spent:.2f}; run flowscout segment leaderboard to rank them")
    return 0


def _watch(args, service) -> int:
    from flowscout import watch
    from flowscout.slack.bot import post_webhook

    conn = service.default_deps(offline=True).conn
    base = os.environ.get("FLOWSCOUT_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    try:
        if args.action == "add":
            e = watch.add(conn, args.company)
            print(f"watching {e['company']} ({e['domain']}); the next check records a baseline")
        elif args.action == "remove":
            print("removed" if watch.remove(conn, args.company) else f"not watched: {args.company}")
        elif args.action == "list":
            for e in watch.watchlist(conn):
                print(f"{e['company']} ({e['domain']}) · last checked {e['last_checked'] or 'never'}")
            for s in watch.suggestions(conn):
                print(f"#{s['id']} {watch.alert_text(s, conn, base)}")
        elif args.action == "check":
            for r in watch.check(conn):
                if r["error"]:
                    print(f"{r['company']}: check failed ({r['error']})")
                elif r["baseline"]:
                    print(f"{r['company']}: baseline recorded")
                elif not r["new"]:
                    print(f"{r['company']}: nothing new")
                else:
                    text = watch.alert_text(r["suggestion"], conn, base)
                    print(f"#{r['suggestion']['id']} {text}")
                    if not args.no_alert:
                        post_webhook(text)
        elif args.action == "dismiss":
            watch.dismiss(conn, args.id)
            print(f"dismissed #{args.id}")
        elif args.action == "approve":
            s = watch.get_suggestion(conn, args.id)
            if s["status"] != "pending":
                raise watch.WatchError(f"Suggestion #{args.id} is not pending (it was {s['status']}).")
            print(f"This runs live research on {s['company']}: real searches and model calls, "
                  f"about ${s['est_cost']:.2f}.")
            if not args.yes and input("Type yes to spend it: ").strip().lower() != "yes":
                print("not approved; nothing was spent")
                return 1

            def start(company: str) -> str:
                run = service.run_company(company, service.default_deps())
                print(f"done: /runs/{run.meta.run_id} (cost ${run.meta.cost_usd:.2f})")
                return run.meta.run_id

            watch.approve(conn, args.id, start=start)
        return 0
    except watch.WatchError as exc:
        print(exc)
        return 1


def _eval_groups(spec: dict) -> dict[str, list[str]]:
    """Run-id groups in runs.json (before, after, cheap, other companies): every list of run ids, not the
    clarify cases or the excluded runs."""
    return {g: v for g, v in spec.items() if g not in ("excluded", "clarify") and isinstance(v, list)}


def _full_evals(args, service) -> int:
    """Before/after report over the run ids in docs/evals/runs.json, written to docs/evals/report.md."""
    import json
    from types import SimpleNamespace

    from flowscout import config, storage
    from flowscout.evals.full import full_eval, render_report

    spec = json.loads((config.ROOT_DIR / "docs" / "evals" / "runs.json").read_text())
    deps = service.default_deps(offline=True)
    groups = {g: [storage.load_run(deps.conn, rid) for rid in rids] for g, rids in _eval_groups(spec).items()}
    llm = verifier = None
    if args.no_judge and not args.no_minicheck:  # free mode: MiniCheck locally if it loads, never a paid fallback
        try:
            from flowscout.evals.minicheck import MiniCheck
            verifier = MiniCheck()
        except Exception as exc:  # noqa: BLE001
            print(f"MiniCheck unavailable ({exc}); continuing without it")
    if not args.no_judge:
        llm = service.default_deps().llm  # live client with its own cost tracker
        if not args.no_minicheck:
            from flowscout.evals.minicheck import load_verifier
            verifier = load_verifier(llm)
    res = full_eval(groups, deps.cache, llm, verifier, deps.conn, reviews=storage.list_reviews(deps.conn))
    if llm is not None:
        from flowscout.evals.ranking import generic_canary
        res["canary"] = generic_canary(SimpleNamespace(llm=llm), company=groups["after"][0].company.name
                                       if groups["after"] else "Navimow")
        res["clarify"] = _clarify_cases(spec.get("clarify", []), service)
        from flowscout.evals.emails import email_canary
        res["email_canary"] = email_canary(llm)
    report = render_report(res)
    if llm is not None:
        cost = llm.budget.totals()["cost_usd"] + (res.get("clarify") or {}).get("cost_usd", 0.0)
        report += f"\nJudge and clarify-check cost for this report: ${cost:.2f}.\n"
        print(f"judge cost ${cost:.2f}")
    out = config.ROOT_DIR / "docs" / "evals" / "report.md"
    out.write_text(report)
    (config.OUTPUTS_DIR / "evals").mkdir(parents=True, exist_ok=True)
    (config.OUTPUTS_DIR / "evals" / "full.json").write_text(json.dumps(res, default=str, indent=2))
    print(out)
    return 0


def _label_set(service) -> int:
    """Priority set to label first: 60 balanced claim–URL pairs across the before/after runs (by the saved MiniCheck
    verdicts) and each run's top 5 ideas for 0–3 grades. Saved in the database; /evals/label shows it first."""
    import json

    from flowscout import config, storage
    from flowscout.evals import labels as lb

    spec = json.loads((config.ROOT_DIR / "docs" / "evals" / "runs.json").read_text())
    deps = service.default_deps(offline=True)
    groups = {g: spec.get(g, []) for g in ("before", "after")}
    claims = lb.select_claims(deps.conn, groups["before"] + groups["after"], n=60)
    ideas = [{"run_id": rid, "opp_id": o.id, "group": g}
             for g, rids in groups.items() for rid in rids
             for o in sorted(storage.load_run(deps.conn, rid).opportunities, key=lambda o: o.rank)[:5]]
    lb.save_label_set(deps.conn, {"claims": claims, "ideas": ideas})
    print(f"priority set: {len(claims)} claims ({sum(c['likely'] for c in claims)} likely supported), "
          f"{len(ideas)} ideas to grade")
    return 0


def _clarify_cases(cases: list[dict], service) -> dict:
    """Real resolve calls on names that are (or aren't) ambiguous: does the agent ask instead of guessing?"""
    from flowscout.nodes.resolve import resolve

    deps = service.default_deps()
    out, correct = [], 0
    for c in cases:
        try:
            company = resolve({"query": c["query"]}, deps)["company"]
            got = "question" if company.status != "ok" else "resolved"
        except Exception as exc:  # noqa: BLE001
            company, got = None, f"error: {exc}"
        ok = got == ("question" if c["ambiguous"] else "resolved")
        correct += ok
        out.append({**c, "got": got, "clarify": company.clarify if company else ""})
    return {"n": len(cases), "correct": correct, "cases": out, "cost_usd": deps.llm.budget.totals()["cost_usd"]}


def _offline_evals(service) -> int:
    import json
    import re

    from flowscout import config, storage
    from flowscout.evals.offline import offline_evals, render_offline_report

    deps = service.default_deps(offline=True)
    metas = storage.list_runs(deps.conn)  # newest first
    newest = {}
    for m in metas:
        newest.setdefault(m.company.lower(), m)
    runs = [storage.load_run(deps.conn, m.run_id) for m in newest.values()]
    if not runs:
        print("no saved runs to evaluate")
        return 1
    golden = config.ROOT_DIR / "docs" / "evals" / "golden.md"
    m = re.search(r"^Holdout:\s*(.*)$", golden.read_text(), re.M) if golden.exists() else None
    holdout = [h.strip() for h in m.group(1).split(",") if h.strip()] if m else []
    res = offline_evals(runs, deps.cache, storage.list_reviews(deps.conn), holdout=holdout, metas=metas)
    out = config.OUTPUTS_DIR / "evals"
    out.mkdir(parents=True, exist_ok=True)
    (out / "offline-report.md").write_text(render_offline_report(res))
    (out / "offline-report.json").write_text(json.dumps(res, default=lambda o: getattr(o, "__dict__", str(o)),
                                                        indent=2))
    for c in res["companies"]:
        n = c["new"]
        print(f"{c['company']}: {n['claims_supported_on_page']}/{n['claims']} claims supported on page, "
              f"{len(c['missed_by_old'])} missed by the old check, {len(c['estimates'].failures)} estimate flags")
    print(out / "offline-report.md")
    return 0


def _eval(args, service) -> int:
    from flowscout.config import OUTPUTS_DIR
    from flowscout.evals.ranking import judge_eval, ranking_eval
    from flowscout.evals.report import render_eval_report
    from flowscout.evals.sourcing import citation_eval, sourcing_eval
    from flowscout.storage import list_reviews

    deps = service.default_deps(offline=True)
    try:
        run = service.get_run(args.run_id, deps)
    except KeyError:
        print(f"run not found: {args.run_id}")
        return 1
    src = sourcing_eval(run, deps)
    cit = None if args.no_llm else citation_eval(run, deps)
    jud = None if args.no_llm else judge_eval(run, deps)
    rank = ranking_eval([run], list_reviews(deps.conn, args.run_id))
    md = render_eval_report(src, cit, rank, jud, run.meta)
    out = OUTPUTS_DIR / "evals" / f"{args.run_id}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(out)
    pct = "n/a" if src.verified_on_page_pct is None else f"{src.verified_on_page_pct:.1f}%"
    print(f"verified on page {src.verified_on_page}/{src.total} ({pct}), "
          f"+{src.verified - src.verified_on_page} by search citation only, "
          f"labeled {rank.labeled}, cost ${run.meta.cost_usd:.2f}/company")
    n_opps = len(run.opportunities)
    if not args.no_llm:
        print(f"citation failed {cit.failed}/{n_opps}, judge failed {jud.failed}/{n_opps}")
        if n_opps and (cit.failed == n_opps or jud.failed == n_opps):
            print("error: every citation or judge call failed; the report has no numbers for it")
            return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = _parser().parse_args(argv)
    if args.cmd == "ping":
        print("pong")
        return 0
    from flowscout import service

    if args.cmd == "catalog":
        from flowscout.catalog import build as cb
        from flowscout.config import CATALOG_PATH

        plan = cb.plan_catalog()
        print(f"catalog: {plan.page_count} pages to crawl ({len(plan.urls['customer_story'])} "
              f"customer stories, {plan.help_count} help articles), up to {plan.model_calls} model calls", flush=True)
        if args.dry_run:
            return 0
        deps = service.default_deps()
        cat = cb.build_catalog(deps.llm, deps.cache, plan=plan, max_cost=args.max_cost)
        t = deps.llm.budget.totals()
        print(f"catalog: cost ${t['cost_usd']:.2f} of cap ${args.max_cost:.2f} "
              f"({t['input_tokens']} input / {t['output_tokens']} output tokens)"
              + (", PARTIAL: cost cap reached" if cat.build_stats.get("partial") else ""))
        st = cat.build_stats
        kept, dropped = st.get("chains_kept", 0), st.get("chains_dropped", 0)
        pct = f"{kept / (kept + dropped):.0%}" if kept + dropped else "n/a"
        print(f"catalog: usage chains: {kept} kept, {dropped} dropped ({pct}); labels verified "
              f"{st.get('labels_verified', 0)}, model labels {st.get('labels_unverified', 0)}")
        try:
            old = cb.load_catalog(CATALOG_PATH) if CATALOG_PATH.exists() else None
        except (OSError, ValueError):
            old = None
        why = cb.refusal_reason(old, cat)
        if why:
            print(f"catalog: not saved, {why}; keeping the existing catalog")
            for e in cat.build_errors[:10]:
                print(f"  {e}")
            return 1
        cb.save_catalog(cat, CATALOG_PATH, deps.conn)
        print(f"catalog: {len(cat.pages)} pages, {len(cat.cases)} cases, {len(cat.plays)} plays, "
              f"{len(cat.product_profiles)} product profiles, {len(cat.products)} products, "
              f"{len(cat.releases)} releases, "
              f"{len(cat.build_errors)} errors -> {CATALOG_PATH}")
        return 0

    if args.cmd == "company":
        try:
            run = service.run_company(args.query, service.default_deps(offline=args.offline))
        except service.CompanyNotResolved as e:
            print(e.company.note or f"could not resolve {args.query!r} ({e.company.status})")
            return 1
        except Exception as e:  # noqa: BLE001 - one clean line instead of a traceback
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(service.output_path(run, "md"))
        m = run.meta
        print(f"{len(run.opportunities)} opportunities, cost ${m.cost_usd:.2f}, {m.searches} searches"
              + (f", partial: {m.partial_reason}" if m.partial else ""))
        return 0
    if args.cmd == "sample":
        from flowscout.samples import write_sample

        try:
            run = service.get_run(args.run_id, service.default_deps(offline=True))
        except KeyError:
            print(f"run not found: {args.run_id}")
            return 1
        name = args.name or run.company.name.lower().split()[0]
        for p in write_sample(run, Path(args.out), name):
            print(p)
        return 0
    if args.cmd == "load":
        from flowscout import storage
        from flowscout.models import CompanyRun

        try:
            run = CompanyRun.model_validate_json(Path(args.path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"could not load {args.path}: {e}")
            return 1
        deps = service.default_deps(offline=True)
        try:
            service.get_run(run.meta.run_id, deps)
            print(f"already loaded: {run.meta.run_id}")
        except KeyError:
            storage.save_run(deps.conn, run)
            print(f"loaded {run.company.name}: {run.meta.run_id}. Run `flowscout serve` and open /runs/{run.meta.run_id}")
        return 0
    if args.cmd == "recheck":
        try:
            up, checked = service.recheck_sources(args.run_id, service.default_deps(offline=True))
        except KeyError:
            print(f"run not found: {args.run_id}")
            return 1
        print(f"{up} of {checked} search-snippet quotes now found word for word on the cached page")
        return 0
    if args.cmd == "brand":
        try:
            run = service.add_brand(args.run_id, service.default_deps())
        except KeyError:
            print(f"run not found: {args.run_id}")
            return 1
        print(f"{run.company.name}: logo {'yes' if run.brand and run.brand.logo_url else 'no'}, "
              f"brand image {'yes' if run.brand and run.brand.image_url else 'no'}, "
              f"{len(run.brand.videos) if run.brand else 0} videos, {len(run.glance)} glance lines")
        return 0
    if args.cmd == "replay":
        try:
            print(service.replay(args.run_id, service.default_deps(offline=True)))
        except KeyError:
            print(f"run not found: {args.run_id}")
            return 1
        return 0
    if args.cmd == "evals":
        if args.label_set:
            return _label_set(service)
        return _full_evals(args, service) if args.full else _offline_evals(service)
    if args.cmd == "eval":
        return _eval(args, service)
    if args.cmd == "export":
        from flowscout import storage
        from flowscout.config import OUTPUTS_DIR
        from flowscout.export.hubspot import write_hubspot_contacts_csv, write_hubspot_csv

        deps = service.default_deps(offline=True)
        run_ids = args.run_ids or [m.run_id for m in storage.list_runs(deps.conn)]
        out = Path(args.out) if args.out else OUTPUTS_DIR / "hubspot_import.csv"
        n = write_hubspot_csv(run_ids, deps.conn, out)
        if not n:
            print("no approved opportunities to export; approve some in the web brief first")
            return 1
        contacts_out = out.with_name("hubspot_contacts.csv")
        n_contacts = write_hubspot_contacts_csv(run_ids, deps.conn, contacts_out)
        print(f"{out}\n{n} approved opportunities ready for HubSpot import (Companies + Deals)\n"
              f"{contacts_out}\n{n_contacts} contacts linked to them (Contacts import)")
        return 0
    if args.cmd == "segment":
        return _segment(args, service)
    if args.cmd == "watch":
        return _watch(args, service)
    if args.cmd == "serve":
        import uvicorn

        from flowscout.web.app import create_app

        uvicorn.run(create_app(service.default_deps()), port=args.port)
        return 0
    if args.cmd == "slack":
        from flowscout.slack.bot import run_socket_mode

        run_socket_mode(service.default_deps())
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
