"""The only API the CLI, web app, Slack bot and chat use."""
import json
import re
import secrets
import sys
import time
from types import SimpleNamespace
from datetime import datetime, timezone

from flowscout import storage
from flowscout.budget import BudgetTracker
from flowscout.cache import PageCache
from flowscout.config import CATALOG_PATH, OUTPUTS_DIR, profile
from flowscout.deps import Deps
from flowscout.models import Company, CompanyRun, RunMeta
from flowscout.render.markdown import render_markdown
from flowscout.segments import load_active_segment
from flowscout.slack.bot import post_run_summary

VERDICTS = {"approve", "reject"}
# Why a reviewer graded an idea as they did (labels for ranking evals), in the order the form shows them.
REASON_CODES = {"good": "Good: would pitch it", "not_current": "Not current", "wrong_product": "Wrong Flowcode product",
                "not_specific": "Not specific to this company", "weak_source": "Weak or wrong source",
                "other": "Other"}

__all__ = ["Deps", "CompanyNotResolved", "default_deps", "run_company", "replay", "get_run", "list_runs", "latest_run",
           "review_opportunity"]


def default_deps(offline: bool = False) -> Deps:
    from flowscout.catalog.build import load_catalog
    from flowscout.llm import AnthropicLLM

    catalog = None
    if CATALOG_PATH.exists():
        try:
            catalog = load_catalog(CATALOG_PATH)
        except (OSError, ValueError) as e:  # corrupt or outdated file must not block commands
            print(f"warning: ignoring unreadable catalog {CATALOG_PATH}: {e}", file=sys.stderr)
    from flowscout.enrichment import providers

    return Deps(llm=AnthropicLLM(BudgetTracker()), conn=storage.connect(), cache=PageCache(),
                catalog=catalog, segment=load_active_segment(), offline=offline,
                people_providers=[] if offline else providers())


class CompanyNotResolved(Exception):
    """The query did not resolve to one company; `company.note` says why."""

    def __init__(self, company: Company) -> None:
        self.company = company
        super().__init__(" ".join(x for x in (company.clarify, company.note) if x)
                         or f"could not resolve {company.input!r} ({company.status})")


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "company"


def output_path(run: CompanyRun, suffix: str):
    return OUTPUTS_DIR / f"{slugify(run.company.name)}.{suffix}"


def run_from_state(meta: RunMeta, company, state: dict) -> CompanyRun:
    """The saved run from the graph's final state, including the ideas as generated (before the skeptic and the
    ground filter) and both filters' counts."""
    filters = {k: state[f"{k}_stats"] for k in ("skeptic", "ground", "gate") if state.get(f"{k}_stats")}
    return CompanyRun(
        meta=meta, company=company, signals=state.get("signals") or [],
        touchpoints=state.get("touchpoints") or [], opportunities=state.get("opportunities") or [],
        low_evidence_channels=state.get("low_evidence_channels") or [], errors=state.get("errors") or [],
        campaigns=state.get("campaigns") or [], contacts=state.get("contacts") or [],
        partners=state.get("partners") or [], rep_kits=state.get("rep_kits") or [],
        brand=state.get("brand"), glance=state.get("glance") or [],
        generated_opportunities=state.get("generated_opportunities") or [], filter_stats=filters,
        roster=state.get("roster") or [])


def save_gate_verdicts(conn, run_id: str, verdicts: list[dict]) -> None:
    """The live gate's judge verdicts, keyed by the saved run id: evals and a later re-gate read the same decisions."""
    from flowscout.evals import labels as lb

    for d in verdicts:
        key = lb.claim_key(run_id, d["opp_id"], d["claim"], d["url"])
        lb.save_verdict(conn, "sonnet-support", run_id, key, d["supported"])
        lb.save_verdict(conn, "sonnet-overstated", run_id, key, d["overstated"])
        lb.save_verdict(conn, "sonnet-relevant", run_id, key, d["relevant"])


def run_company(query: str, deps: Deps, on_step=None) -> CompanyRun:
    """Research one company. `on_step(node_name, update)` is called as each graph step finishes."""
    from flowscout.graph.company import RECURSION_LIMIT, build_company_graph

    deps.llm.budget = BudgetTracker()  # per-company totals and 23-search cap
    started = time.monotonic()
    state = build_company_graph(deps, on_step).invoke({"query": query}, {"recursion_limit": RECURSION_LIMIT})
    company = state.get("company")
    if company is None:
        raise RuntimeError("; ".join(state.get("errors") or ["resolve produced no company"]))
    if company.status != "ok":
        raise CompanyNotResolved(company)

    now = datetime.now(timezone.utc)
    run_id = f"{slugify(company.name)}-{now.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(2)}"
    totals = deps.llm.budget.totals()
    meta = RunMeta(
        run_id=run_id, company=company.name, segment=company.segment, run_at=now, profile=profile(),
        searches=totals["searches"], input_tokens=totals["input_tokens"],
        output_tokens=totals["output_tokens"], cache_read_tokens=totals["cache_read_tokens"],
        cost_usd=totals["cost_usd"], duration_s=round(time.monotonic() - started, 1),
        partial=bool(state.get("partial")), partial_reason=state.get("partial_reason", ""),
        query_plan=state.get("query_plan") or {})
    if state.get("opportunities") and "gate_stats" not in state:
        # nothing ships without the gate: a graph that skipped it publishes no ideas
        state = {**state, "opportunities": [], "rep_kits": [],
                 "errors": list(state.get("errors") or []) + ["verify_gate: did not run; no ideas shipped"]}
    run = run_from_state(meta, company, state)
    storage.save_run(deps.conn, run)
    save_gate_verdicts(deps.conn, run_id, state.get("gate_verdicts") or [])
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    output_path(run, "json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    output_path(run, "md").write_text(render_markdown(run), encoding="utf-8")
    try:
        post_run_summary(run, deps)
    except Exception as exc:  # noqa: BLE001 - a Slack problem never fails the run
        print(f"warning: Slack summary failed: {exc}", file=sys.stderr)
    return run


def replay(run_id: str, deps: Deps) -> str:
    return render_markdown(get_run(run_id, deps))


def add_brand(run_id: str, deps: Deps) -> CompanyRun:
    """Add the brand header (logo, brand image, videos) and the "At a glance" card to a saved run, without new
    research: the brand assets come from the company's website, the glance lines from the run's own signals."""
    from flowscout.nodes.free_sources import free_sources
    from flowscout.nodes.glance import glance

    run = get_run(run_id, deps)
    online = SimpleNamespace(offline=False)  # brand assets need the network even if the deps are offline
    brand = free_sources({"company": run.company, "signals": run.signals, "errors": []}, deps=online).get("brand")
    lines = glance({"company": run.company, "signals": run.signals, "partners": run.partners,
                    "campaigns": run.campaigns, "errors": []}, deps).get("glance", [])
    run = run.model_copy(update={"brand": brand or run.brand, "glance": lines or run.glance})
    storage.update_run(deps.conn, run)
    return run


def recheck_sources(run_id: str, deps: Deps) -> tuple[int, int]:
    """Re-verify a saved run's search-snippet quotes against the cached pages (no network, no model calls, $0).

    Only upgrades: a quote now found word for word on the cached page (or its archive copy) becomes "fetched"
    (or "archive"). Nothing is downgraded because a page is missing from the cache. Returns (upgraded, checked)."""
    from flowscout.nodes.source_check import _tier

    run = get_run(run_id, deps)
    offline = SimpleNamespace(cache=deps.cache, offline=True)
    upgraded: dict[tuple[str, str], str] = {}
    checked = 0
    for sig in run.signals:
        if sig.source.verified_via != "search_citation":
            continue
        checked += 1
        tier = _tier(sig, offline)[0]
        if tier in ("fetched", "archive"):
            upgraded[(sig.source.url, sig.source.quote)] = tier

    def lift(src):
        tier = upgraded.get((src.url, src.quote))
        return src.model_copy(update={"verified_via": tier}) if tier and src.verified_via == "search_citation" else src

    run = run.model_copy(update={
        "signals": [s.model_copy(update={"source": lift(s.source)}) for s in run.signals],
        "opportunities": [o.model_copy(update={"sources": [lift(x) for x in o.sources]}) for o in run.opportunities]})
    if upgraded:
        storage.update_run(deps.conn, run)
    return len(upgraded), checked


def saved_brand(domain: str | None, deps: Deps):
    """The brand header (logo, image, videos) from the newest saved plan of the same website, for display only.
    Free: no fetch, no model call. None when no plan of that website has one."""
    if not domain:
        return None
    for meta in storage.list_runs(deps.conn):  # newest first
        run = storage.load_run(deps.conn, meta.run_id)
        if run.brand is not None and run.company.domain == domain:
            return run.brand
    return None


def get_run(run_id: str, deps: Deps) -> CompanyRun:
    return storage.load_run(deps.conn, run_id)


def list_runs(deps: Deps, company: str | None = None) -> list[RunMeta]:
    return storage.list_runs(deps.conn, company)


def latest_run(company: str, deps: Deps) -> CompanyRun | None:
    metas = storage.list_runs(deps.conn, company)
    return get_run(metas[0].run_id, deps) if metas else None


def review_opportunity(run_id: str, opportunity_id: str, verdict: str, reason: str,
                       reviewer: str, deps: Deps, grade: int | None = None,
                       reason_code: str | None = None) -> None:
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {sorted(VERDICTS)}, got {verdict!r}")
    if grade is not None and grade not in (0, 1, 2, 3):
        raise ValueError(f"grade must be 0-3, got {grade!r}")
    if reason_code is not None and reason_code not in REASON_CODES:
        raise ValueError(f"reason code must be one of {list(REASON_CODES)}, got {reason_code!r}")
    run = get_run(run_id, deps)
    if not any(o.id == opportunity_id for o in run.opportunities):
        raise KeyError(opportunity_id)
    storage.save_review(deps.conn, run_id, opportunity_id, verdict, reason, reviewer, grade, reason_code)
