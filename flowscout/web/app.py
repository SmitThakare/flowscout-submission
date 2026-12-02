from collections.abc import Callable
from datetime import date
from pathlib import Path
import os
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from flowscout import jobs, service, storage, watch
from flowscout.account import refresh_campaigns, visible_contacts
from flowscout.deps import Deps
from flowscout.models import Contact
from flowscout.render.account_view import (WINDOW_BEFORE, campaign_dates, home_stats, key_numbers, kit_is_current, next_moves,
                                           opportunity_campaign, partner_contact_names, pitch_guidance, plan_view,
                                           timeline)
from flowscout.nodes.glance import own_glance
from flowscout.nodes.rank import TIER_REASONS
from flowscout.owners import related_people
from flowscout.render.markdown import person_source, roster_groups, roster_line, short_name
from flowscout.render.markdown import (TOP_N, cited_sentences, clean_quote, coverage, date_label,
                                       first_dated_source, flowid_range, flowid_span, group_notes, host,
                                       local_time, model_estimate, num, play_line, play_text, product_labels, run_date, source_link,
                                       weak_last)
from flowscout.scoring import is_weak_source

PLAY_TYPES = ["proven", "adjacent", "new"]
TEMPLATES = Jinja2Templates(directory=Path(__file__).parent / "templates")
TEMPLATES.env.tests["http_url"] = lambda u: isinstance(u, str) and u.startswith(("http://", "https://"))
TEMPLATES.env.filters["local_time"] = lambda dt: local_time(dt).strftime("%Y-%m-%d %H:%M")


ROLE_GROUPS = [("marketing", "Marketing"), ("channel_retail", "Channel and retail"),
               ("ecommerce_crm", "E-commerce and CRM"), ("partnerships", "Partnerships"),
               ("regional_gm", "Regional leadership"), ("product", "Product"), ("executive", "Executive"),
               ("other", "Other")]


def people_groups(contacts: list[Contact]) -> tuple[list[tuple[str, list[Contact]]], list[Contact]]:
    """Visible contacts grouped by buying role (in selling order), and agency contacts apart."""
    groups = [(label, [c for c in contacts if c.buying_role == role]) for role, label in ROLE_GROUPS]
    return [(label, cs) for label, cs in groups if cs], [c for c in contacts if c.buying_role == "agency"]


def live_enabled() -> bool:
    """Live runs spend API credit, so the web page only offers them when the operator opts in."""
    return os.environ.get("FLOWSCOUT_ALLOW_LIVE") == "1"


def same_origin(request: Request) -> None:
    """Only this page may start work: another site open in the browser must not trigger a paid run or a Slack post
    (a cross-site form POST carries its own Origin/Referer)."""
    for header in ("origin", "referer"):
        value = request.headers.get(header)
        if value and urlsplit(value).netloc != request.headers.get("host", request.url.netloc):
            raise HTTPException(403, "This can only be started from this Flowscout page.")


def create_app(deps: Deps, today: Callable[[], date] = date.today) -> FastAPI:
    """`today` is injectable so tests can pin campaign status, timeline and contact freshness."""
    app = FastAPI(title="Flowscout")
    app.state.jobs = jobs.JobStore()

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.post("/jobs")
    async def start_job(request: Request):
        same_origin(request)
        # python-multipart is not an approved dependency; parse the urlencoded body directly.
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace"),
                                             keep_blank_values=True).items()}
        company, mode = form.get("company", "").strip(), form.get("mode", "")
        if not company or mode not in ("replay", "live"):
            raise HTTPException(400, "Enter a company and choose Replay or Run live.")
        if mode == "replay":
            job = jobs.start_replay(app.state.jobs, deps, company, post_slack=form.get("post_slack") == "1")
        else:
            if not live_enabled():
                raise HTTPException(403, "Live runs are off (each costs about $4.50). Set FLOWSCOUT_ALLOW_LIVE=1 "
                                         "and restart the server to turn them on.")
            try:
                job = jobs.start_live(app.state.jobs, deps, company)
            except jobs.Busy as exc:
                raise HTTPException(409, str(exc))
        return RedirectResponse(f"/jobs/{job.id}", status_code=303)

    def _job_or_404(job_id: str) -> jobs.Job:
        job = app.state.jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "job not found")
        return job

    def _job_json(job: jobs.Job) -> dict:
        return {"status": job.status, "kind": job.kind, "query": job.query, "label": job.label,
                "error": job.error, "cost_usd": job.cost_usd, "total": len(jobs.STEPS),
                "run_url": f"/runs/{job.run_id}" if job.run_id else None,
                "steps": [{"name": s.name, "label": s.label, "detail": s.detail} for s in job.steps],
                "found": dict(job.found)}

    # The .json route is declared first so "/jobs/{id}" never swallows "<id>.json".
    @app.get("/jobs/{job_id}.json")
    def job_json(job_id: str) -> dict:
        return _job_json(_job_or_404(job_id))

    @app.get("/jobs/{job_id}", response_class=HTMLResponse)
    def job_page(request: Request, job_id: str):
        job = _job_or_404(job_id)
        return TEMPLATES.TemplateResponse(request, "job.html", {"job": job, "data": _job_json(job),
                                                                "all_steps": jobs.STEPS})

    @app.get("/", response_class=HTMLResponse)
    def runs(request: Request):
        metas = service.list_runs(deps)
        card = None
        if metas:  # the latest plan's brand image and three facts, as its own page shows them
            run = plan_view(service.get_run(max(metas, key=lambda m: m.run_at).run_id, deps))
            brand = run.brand or service.saved_brand(run.company.domain, deps)
            card = {"image": brand.image_url if brand else None, "stats": home_stats(run, today())}
        return TEMPLATES.TemplateResponse(request, "runs.html", {"runs": metas, "card": card,
                                                                 "live_enabled": live_enabled()})

    @app.get("/runs/{run_id}/hubspot.csv")
    def hubspot_csv(run_id: str):
        from flowscout.export.hubspot import hubspot_rows, to_csv

        try:
            run = plan_view(service.get_run(run_id, deps))
        except KeyError:
            raise HTTPException(404, "run not found")
        return Response(to_csv(hubspot_rows(run, deps.conn)), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{run_id}-hubspot.csv"'})

    @app.get("/runs/{run_id}/hubspot-contacts.csv")
    def hubspot_contacts_csv(run_id: str):
        from flowscout.export.hubspot import contacts_rows, contacts_to_csv

        try:
            run = plan_view(service.get_run(run_id, deps))
        except KeyError:
            raise HTTPException(404, "run not found")
        return Response(contacts_to_csv(contacts_rows(run, deps.conn, today())), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{run_id}-hubspot-contacts.csv"'})

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def brief(request: Request, run_id: str, play_type: str | None = None):
        try:
            run = plan_view(service.get_run(run_id, deps))
        except KeyError:
            raise HTTPException(status_code=404, detail=f"run not found: {run_id}")
        if run.brand is None:  # an older plan: show the brand header another plan of the same website saved
            brand = service.saved_brand(run.company.domain, deps)
            run = run.model_copy(update={"brand": brand}) if brand else run
        opps = sorted(run.opportunities, key=lambda o: o.rank)
        if play_type in PLAY_TYPES:
            opps = [o for o in opps if o.play_type == play_type]
        reviews = {r["opportunity_id"]: r for r in storage.list_reviews(deps.conn, run_id)}  # ordered by id: last wins
        names = {t.id: t.name for t in run.touchpoints}
        grid_cols, grid_rows = coverage(run)
        now = today()
        campaigns = refresh_campaigns(run.campaigns, now)
        contacts = visible_contacts(run.contacts, now)
        by_sig = {sg.id: sg.source for sg in run.signals}
        ranked = sorted(run.opportunities, key=lambda o: o.rank)
        camp_opps: dict[str, list[str]] = {}
        for o in ranked:
            c = opportunity_campaign(run, o, now)
            if c:
                camp_opps.setdefault(c.id, []).append(o.title)
        groups, agency_contacts = people_groups(contacts)
        return TEMPLATES.TemplateResponse(request, "brief.html", {
            "run": run, "top": opps[:TOP_N], "rest": opps[TOP_N:], "play_type": play_type,
            "reason_codes": service.REASON_CODES,
            "play_types": PLAY_TYPES, "tp_names": names, "link": source_link,
            "first_dated": lambda o: first_dated_source(o, run.signals), "host": host, "num": num,
            "cited": lambda o: cited_sentences(o, run.signals), "play": play_text, "span": flowid_span,
            "play_line": play_line, "products": product_labels,
            "is_weak": is_weak_source, "model_estimate": model_estimate, "grid_cols": grid_cols,
            "grid_rows": grid_rows, "evidence": sorted(run.signals, key=lambda s: is_weak_source(s.source.url)),
            "flowids": flowid_range, "clean_quote": clean_quote, "date_label": date_label,
            "run_date": run_date, "notes": group_notes(run.errors), "reviews": reviews,
            "campaigns": campaigns, "contacts": contacts, "ranked": ranked, "today": now,
            "moves": next_moves(run, now), "tl": timeline(run, now), "numbers": key_numbers(run, now),
            "pitch_guidance": pitch_guidance, "partner_contacts": lambda p: partner_contact_names(p, contacts),
            "now_col": WINDOW_BEFORE, "partners": run.partners, "kits": {k.opportunity_id: k for k in run.rep_kits},
            "kit_current": lambda k: kit_is_current(k, run, now),
            "opp_campaign": lambda o: opportunity_campaign(run, o, now),
            "opp_contact": lambda o: next((c for c in contacts if o.id in c.opportunity_ids), None),
            "camp_dates": lambda c: campaign_dates(c, now), "camp_opps": camp_opps,
            "groups": groups, "agency_contacts": agency_contacts,
            "first_source": lambda ids: next(iter(weak_last([by_sig[i] for i in ids if i in by_sig])), None),
            "titles": {o.id: o.title for o in ranked}, "roster_line": roster_line,
            "roster_groups": roster_groups, "short_name": short_name, "person_source": person_source,
            "rank_id": {o.rank: o.id for o in ranked}, "related_people": related_people,
            "glance_lines": own_glance(run.glance, run.partners), "tier_reasons": TIER_REASONS})

    @app.post("/runs/{run_id}/opportunities/{opp_id}/review")
    async def review(request: Request, run_id: str, opp_id: str):
        # python-multipart is not an approved dependency; parse the urlencoded body directly.
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace"),
                                             keep_blank_values=True).items()}
        try:
            raw_grade = form.get("grade", "").strip()
            grade = int(raw_grade) if raw_grade else None
            service.review_opportunity(run_id, opp_id, form.get("verdict", ""), form.get("reason", ""),
                                       form.get("reviewer", "").strip() or "web", deps, grade=grade,
                                       reason_code=form.get("reason_code", "").strip() or None)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except KeyError:
            raise HTTPException(status_code=404, detail="run or opportunity not found")
        return RedirectResponse(f"/runs/{run_id}", status_code=303)

    @app.get("/papers", response_class=HTMLResponse)
    def papers(request: Request):
        from flowscout.web.papers import PAPERS
        from flowscout.web.papers import CAPTION, COST_LINE, HEADER, RETRIEVAL, RETRIEVAL_FOOT, RETRIEVAL_LEAD, TRIGGER_LINE
        return TEMPLATES.TemplateResponse(request, "papers.html", {"papers": PAPERS, "header": HEADER,
                                                                   "cost_line": COST_LINE, "trigger_line": TRIGGER_LINE, "caption": CAPTION, "retrieval": RETRIEVAL, "retrieval_foot": RETRIEVAL_FOOT, "retrieval_lead": RETRIEVAL_LEAD})

    @app.get("/catalog", response_class=HTMLResponse)
    def catalog(request: Request):
        cat = deps.catalog
        by_industry: dict[str, list] = {}
        for case in (cat.cases if cat else []):
            by_industry.setdefault(case.industry, []).append(case)
        page_types: dict[str, int] = {}
        for page in (cat.pages if cat else []):
            page_types[page.page_type] = page_types.get(page.page_type, 0) + 1
        return TEMPLATES.TemplateResponse(
            request, "catalog.html", {"catalog": cat, "by_industry": dict(sorted(by_industry.items())),
                                      "page_types": dict(sorted(page_types.items())),
                                      "matrix": cat.channel_matrix if cat else None})

    # Labels for judge calibration. Not linked from the main pages; it never shows a judge's verdict (no anchoring).
    @app.get("/evals/label", response_class=HTMLResponse)
    def label_page(request: Request, run: str | None = None):
        from flowscout.evals import labels as lb

        metas = storage.list_runs(deps.conn)
        run_id = run or (metas[0].run_id if metas else None)
        if run_id is None:
            raise HTTPException(404, "no saved runs")
        try:
            r = storage.load_run(deps.conn, run_id)
        except KeyError:
            raise HTTPException(404, "run not found")
        done_claims, done_roles = lb.labels(deps.conn, "claim"), lb.labels(deps.conn, "role_fit")
        # the priority set (balanced claims across runs, top ideas before and after) comes first
        ls = lb.load_label_set(deps.conn)
        runs_by_id, priority, ideas = {}, [], []
        for item in ls.get("claims", []):
            if item["run_id"] not in runs_by_id:
                try:
                    runs_by_id[item["run_id"]] = storage.load_run(deps.conn, item["run_id"])
                except KeyError:
                    continue
            found = next((c for c in lb.claims_to_label(runs_by_id[item["run_id"]]) if c["key"] == item["key"]), None)
            if found:
                priority.append({**found, "run_id": item["run_id"]})
        for item in ls.get("ideas", []):
            try:
                pr = runs_by_id.get(item["run_id"]) or storage.load_run(deps.conn, item["run_id"])
            except KeyError:
                continue
            o = next((o for o in pr.opportunities if o.id == item["opp_id"]), None)
            if o:
                ideas.append({"run_id": item["run_id"], "opp_id": o.id, "rank": o.rank, "title": o.title,
                              "group": item.get("group", "")})
        return TEMPLATES.TemplateResponse(request, "evals_label.html", {
            "run": r, "runs": metas, "claims": lb.claims_to_label(r), "roles": lb.roles_to_label(r),
            "done_claims": done_claims, "done_roles": done_roles, "priority": priority, "priority_ideas": ideas,
            "emails": lb.emails_to_label(r), "done_emails": lb.grades(deps.conn, "email_grade"),
            "labelled_total": len(done_claims)})

    @app.post("/evals/label")
    async def save_label(request: Request):
        from flowscout.evals import labels as lb

        same_origin(request)
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace")).items()}
        kind, run_id, key, value = form.get("kind"), form.get("run", ""), form.get("key", ""), form.get("value")
        if kind == "email_grade":
            if not key or value not in ("1", "2", "3", "4", "5"):
                raise HTTPException(400, "an email grade is 1 to 5")
            lb.save_grade(deps.conn, kind, run_id, key, int(value))
            return RedirectResponse(f"/evals/label?run={run_id}#{key}", status_code=303)
        if kind not in ("claim", "role_fit") or not key or value not in ("0", "1"):
            raise HTTPException(400, "kind, key and value (0 or 1) are required")
        lb.save_label(deps.conn, kind, run_id, key, value == "1")
        return RedirectResponse(f"/evals/label?run={run_id}#{key}", status_code=303)

    # Segment leaderboard: built from saved plans ($0). Not linked from the main pages; nothing here spends.
    @app.get("/segment", response_class=HTMLResponse)
    def segment_page(request: Request):
        from flowscout import segment_mode as sm

        seeds = deps.segment.seed_companies
        runs = sm.latest_runs(deps.conn, seeds)
        return TEMPLATES.TemplateResponse(request, "segment.html", {
            "segment": deps.segment, "board": sm.leaderboard(runs, today()), "ins": sm.insights(runs, today()),
            "plan": sm.plan(deps.conn, seeds)})

    # Watch mode. Deliberately not linked from the home page or the account pages: open /watch directly.
    @app.get("/watch", response_class=HTMLResponse)
    def watch_page(request: Request, checked: int = 0):
        entries = watch.watchlist(deps.conn)
        pending = {s["company"]: s for s in watch.suggestions(deps.conn)}
        rows = [{**e, "suggestion": pending.get(e["company"]),
                 "new_items": watch.items(deps.conn, e["company"], "new"),
                 "what": watch.describe(deps.conn, pending[e["company"]]) if e["company"] in pending else ""}
                for e in entries]
        decided = [s for s in watch.suggestions(deps.conn, status=None) if s["status"] != "pending"][:10]
        return TEMPLATES.TemplateResponse(request, "watch.html", {"rows": rows, "decided": decided,
                                                                  "live_enabled": live_enabled(),
                                                                  "checked": checked})

    @app.post("/watch/check")
    def watch_check(request: Request):
        same_origin(request)  # free ($0), but it fetches pages, so only from this page
        watch.check(deps.conn, today=today())
        return RedirectResponse("/watch?checked=1", status_code=303)

    @app.post("/watch/{suggestion_id}/dismiss")
    def watch_dismiss(request: Request, suggestion_id: int):
        same_origin(request)
        try:
            watch.dismiss(deps.conn, suggestion_id)
        except watch.WatchError as exc:
            raise HTTPException(409, str(exc))
        return RedirectResponse("/watch", status_code=303)

    @app.post("/watch/{suggestion_id}/approve")
    def watch_approve(request: Request, suggestion_id: int):
        same_origin(request)
        if not live_enabled():
            raise HTTPException(403, "Live runs are off on this server, so nothing was spent. Approve from the "
                                     f"command line instead: flowscout watch approve {suggestion_id}")
        try:
            job_id = watch.approve(deps.conn, suggestion_id,
                                   start=lambda company: jobs.start_live(app.state.jobs, deps, company).id)
        except watch.WatchError as exc:
            raise HTTPException(409, str(exc))
        except jobs.Busy as exc:
            raise HTTPException(409, str(exc))
        return RedirectResponse(f"/jobs/{job_id}", status_code=303)

    return app
