"""Background jobs for the live-run page: a real run reporting each graph step, or a labelled replay of saved research.

Jobs live in memory (one server process, one demo); they are not kept across restarts.
"""
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

from flowscout import service, storage
from flowscout.models import CompanyRun
from flowscout.slack.bot import post_run_summary

# Graph node -> what the reviewer sees, in graph order.
STEPS: list[tuple[str, str]] = [
    ("resolve", "Finding the company"),
    ("plan_queries", "Planning searches"),
    ("research", "Researching campaigns, products and touchpoints"),
    ("source_check", "Checking every quote against its source"),
    ("free_sources", "Reading their own channels: YouTube, newsroom, news (free)"),
    ("account_intel", "Campaigns, people and partners"),
    ("touchpoints", "Mapping touchpoints"),
    ("ideate_touchpoints", "New touchpoint ideas"),
    ("journeys_and_match", "Writing Flowcode opportunities"),
    ("skeptic", "Double-checking every claim against its sources"),
    ("ground", "Removing numbers no source states"),
    ("verify_gate", "Judging every claim against its page (shipping gate)"),
    ("rank", "Ranking"),
    ("rep_kit", "Drafting outreach emails"),
    ("glance", "Writing the 'At a glance' card"),
]
MAX_SITES, MAX_VIDEOS, MAX_CAMPAIGNS, MAX_PEOPLE = 18, 3, 6, 5
LABELS = dict(STEPS)
VERIFIED_TIERS = ("fetched", "archive")
REPLAY_DELAY = 0.7  # seconds between replayed steps: about 7 s for the whole run, readable in a demo


class Busy(Exception):
    """A live run is already in progress; live runs cost money, so only one runs at a time."""


@dataclass
class Step:
    name: str
    label: str
    detail: str
    at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class Job:
    id: str
    kind: str  # "live" | "replay"
    query: str
    status: str = "running"  # running | done | failed
    steps: list[Step] = field(default_factory=list)
    run_id: str | None = None
    error: str = ""
    label: str = ""
    cost_usd: float | None = None
    # "Found so far": what the run has turned up, filled in step by step (logo, image, sites, videos, ...)
    found: dict = field(default_factory=dict)


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(self, kind: str, query: str) -> Job:
        job = Job(id=secrets.token_hex(6), kind=kind, query=query)
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def add_step(self, job: Job, name: str, detail: str, update: dict | None = None) -> None:
        with self._lock:
            job.steps.append(Step(name=name, label=LABELS.get(name, name), detail=detail))
            if update:
                merge_found(job.found, update)

    def live_running(self) -> bool:
        return any(j.kind == "live" and j.status == "running" for j in self._jobs.values())


def _company_line(company) -> str:
    line = company.name
    if getattr(company, "parent", None):
        line += f", part of {company.parent}"
    if getattr(company, "domain", None):
        line += f" · {company.domain}"
    return line


def _plan_line(plan: dict) -> str:
    n = sum(len(q) for q in plan.values())
    return f"{n} searches planned across {len(plan)} channels"


def _https(url) -> str | None:
    return url if isinstance(url, str) and url.startswith("https://") else None


def merge_found(found: dict, update: dict) -> None:
    """Fold one step's output into the "Found so far" panel data. Only plain, page-safe values are kept."""
    company = update.get("company")
    if company is not None and getattr(company, "domain", None):
        found["domain"] = company.domain
    sigs = update.get("signals") or update.get("raw_signals") or []
    if sigs:
        hosts = list(found.get("sites", []))
        for s in sigs:
            src = getattr(s, "source", None)
            url = getattr(src, "url", None) or getattr(s, "url", None) or ""
            host = urlsplit(url).hostname if url.startswith(("http://", "https://")) else None
            host = host.removeprefix("www.") if host else None
            if host and host not in hosts:
                hosts.append(host)
        found["sites"], found["site_count"] = hosts[:MAX_SITES], len(hosts)
    brand = update.get("brand")
    if brand is not None:
        found["logo"], found["image"] = _https(brand.logo_url), _https(brand.image_url)
        found["videos"] = [{"id": v.id, "title": v.title, "url": v.url} for v in brand.videos[:MAX_VIDEOS]
                           if re.fullmatch(r"[\w-]+", v.id or "") and _https(v.url)]
    if update.get("campaigns"):
        order = {"live": 0, "upcoming": 1}
        camps = sorted(update["campaigns"], key=lambda c: order.get(c.status, 2))
        found["campaigns"] = [{"name": c.name, "status": c.status} for c in camps[:MAX_CAMPAIGNS]]
        found["campaign_count"] = len(update["campaigns"])
    if update.get("contacts"):
        found["people"] = [{"name": c.name, "title": c.title} for c in update["contacts"][:MAX_PEOPLE]]


def _free_line(items: int, videos: int) -> str:
    parts = ([f"{items} dated items from their own channels"] if items else []) + \
        ([f"{videos} videos from their YouTube channel"] if videos else [])
    return ", ".join(parts) if parts else "Nothing new on their own channels"


def step_detail(name: str, update: dict) -> str:
    """One line for a finished live step, from the node's own output; empty when it reported nothing countable."""
    if name == "resolve" and update.get("company") is not None:
        return _company_line(update["company"])
    if name == "plan_queries" and update.get("query_plan"):
        return _plan_line(update["query_plan"])
    if name == "research" and "raw_signals" in update:
        return f"{len(update['raw_signals'])} sources found"
    if name == "source_check" and "signals" in update:
        return f"{len(update['signals'])} sources kept after checking"
    if name == "account_intel" and "campaigns" in update:
        return (f"{len(update.get('campaigns') or [])} campaigns, {len(update.get('contacts') or [])} people, "
                f"{len(update.get('partners') or [])} partners")
    if name in ("touchpoints", "ideate_touchpoints") and "touchpoints" in update:
        status = "existing" if name == "touchpoints" else "new"
        n = sum(1 for t in update["touchpoints"] if getattr(t, "status", None) == status)
        return f"{n} touchpoints the company uses today" if status == "existing" else f"{n} new touchpoint ideas"
    if name == "journeys_and_match" and "opportunities" in update:
        return f"{len(update['opportunities'])} opportunities written"
    if name == "rank" and update.get("opportunities"):
        top = min(update["opportunities"], key=lambda o: o.rank)
        return f"Top idea: {top.title}"
    if name == "rep_kit" and "rep_kits" in update:
        return f"{len(update['rep_kits'])} outreach emails drafted"
    if name == "free_sources" and "signals" in update:
        return _free_line(sum(1 for s in update["signals"] if s.id.startswith("free-")),
                          len(update["brand"].videos) if update.get("brand") is not None else 0)
    if name == "skeptic" and update.get("skeptic_stats"):
        st = update["skeptic_stats"]
        return (f"{st['sentences']} claims checked: {st['revised']} revised, {st['dropped']} dropped, "
                f"{st['hedged']} attributed to their site")
    if name == "verify_gate" and update.get("gate_stats"):
        st = update["gate_stats"]
        dropped = len(st.get("no_support") or [])
        return (f"{st['claims']} claims judged: {st['claims'] - st['moved']} shipped, {st['moved']} held back, "
                f"{dropped} idea{'' if dropped == 1 else 's'} dropped")
    if name == "glance" and update.get("glance"):
        return f"{len(update['glance'])} sourced lines about the company"
    return ""


def replay_updates(run: CompanyRun, today=None) -> dict[str, dict]:
    """What each step contributed, rebuilt from a saved run, for the "Found so far" panel."""
    from datetime import date

    from flowscout.account import refresh_campaigns, visible_contacts

    today = today or date.today()
    return {"resolve": {"company": run.company},
            "research": {"signals": [s for s in run.signals if not s.id.startswith("free-")]},
            "free_sources": {"signals": run.signals, **({"brand": run.brand} if run.brand else {})},
            "account_intel": {"campaigns": refresh_campaigns(run.campaigns, today),
                              "contacts": visible_contacts(run.contacts, today)}}


def replay_steps(run: CompanyRun) -> list[Step]:
    """The same steps a live run reports, rebuilt from what a saved run contains."""
    verified = sum(1 for s in run.signals if s.source.verified_via in VERIFIED_TIERS)
    plan = run.meta.query_plan or {}
    top = min(run.opportunities, key=lambda o: o.rank) if run.opportunities else None
    detail = {
        "resolve": _company_line(run.company),
        "plan_queries": _plan_line(plan) if plan else "Search plan not saved with this run",
        "research": f"{len(run.signals)} sources kept",
        "source_check": f"{verified} of {len(run.signals)} quotes re-found on the source page",
        "account_intel": f"{len(run.campaigns)} campaigns, {len(run.contacts)} people, {len(run.partners)} partners",
        "touchpoints": f"{sum(1 for t in run.touchpoints if t.status == 'existing')} touchpoints the company uses today",
        "ideate_touchpoints": f"{sum(1 for t in run.touchpoints if t.status == 'new')} new touchpoint ideas",
        "journeys_and_match": f"{len(run.opportunities)} opportunities written",
        "skeptic": "Each claim re-checked against its own sources",
        "ground": "Numbers no source states removed",
        "verify_gate": "Every claim judged against its page; only supported claims shipped",
        "rank": f"Top idea: {top.title}" if top else "No opportunities to rank",
        "rep_kit": f"{len(run.rep_kits)} outreach emails drafted",
        "free_sources": _free_line(sum(1 for s in run.signals if s.id.startswith("free-")),
                                   len(run.brand.videos) if run.brand else 0),
        "glance": (f"{len(run.glance)} sourced lines about the company" if run.glance
                   else "Not part of this saved run (researched before this step existed)"),
    }
    return [Step(name=name, label=label, detail=detail[name]) for name, label in STEPS]


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _find_saved(deps, query: str):
    """The newest saved run whose company name matches exactly, else the newest whose name contains every word of
    the query as a whole word ("Segway" finds "Segway Navimow"). Fragments shorter than 3 letters match nothing."""
    q = query.strip().lower()
    if len(q) < 3:
        return None
    metas = storage.list_runs(deps.conn)  # newest first
    exact = next((m for m in metas if m.company.lower() == q), None)
    return exact or next((m for m in metas if _words(q) <= _words(m.company)), None)


def _start(work, wait: bool) -> None:
    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True).start()


def start_replay(store: JobStore, deps, query: str, post_slack: bool = False, delay: float | None = None,
                 wait: bool = False) -> Job:
    """Replay saved research step by step: no searches, no model calls, no cost. Clearly labelled as a replay."""
    delay = REPLAY_DELAY if delay is None else delay
    job = store.create("replay", query)
    meta = _find_saved(deps, query)
    if meta is None:
        job.status, job.error = "failed", f"No saved research for '{query.strip()}'. Run it live instead."
        return job
    job.label = ""  # owner, Nov 30: the replay shows no notice

    def work() -> None:
        try:
            run = storage.load_run(deps.conn, meta.run_id)
            updates = replay_updates(run)
            for step in replay_steps(run):
                time.sleep(delay)
                store.add_step(job, step.name, step.detail, updates.get(step.name))
            if post_slack:
                try:
                    post_run_summary(run, deps)
                except Exception as exc:  # noqa: BLE001 - the replay itself finished; Slack is a side effect
                    job.error = f"Slack post failed: {exc}"
            job.run_id, job.cost_usd, job.status = run.meta.run_id, 0.0, "done"
        except Exception as exc:  # noqa: BLE001 - the page shows the failure instead of hanging
            job.status, job.error = "failed", f"Replay failed: {exc}"

    _start(work, wait)
    return job


def start_live(store: JobStore, deps, query: str, wait: bool = False) -> Job:
    """Run real research in the background, reporting each graph step as it finishes."""
    if store.live_running():
        raise Busy("A live run is already in progress. Wait for it to finish.")
    job = store.create("live", query)
    job.label = "Live research: real searches and model calls (about 12 minutes, about $4.50)."

    def work() -> None:
        try:
            run = service.run_company(query, deps, on_step=lambda name, update: store.add_step(
                job, name, step_detail(name, update), update))
            job.run_id, job.cost_usd = run.meta.run_id, run.meta.cost_usd
            job.status = "done"
            if run.meta.partial:
                job.error = f"Partial run: {run.meta.partial_reason or 'incomplete'}"
        except service.CompanyNotResolved as exc:
            job.status, job.error = "failed", f"Could not pin down one company: {exc}"
        except Exception as exc:  # noqa: BLE001
            job.status, job.error = "failed", f"Live run failed: {exc}"

    _start(work, wait)
    return job
