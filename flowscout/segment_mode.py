"""Segment mode: one segment's companies, ranked against each other, plus what they have in common.

- `plan` maps the segment's seed companies (docs/industries.md) to saved plans and prices the missing ones. $0.
- `leaderboard` ranks the latest saved plan of each seed company (docs/output-schema.md: total_score = sum of the
  top-5 opportunity scores, ties broken by est. FlowIDs). $0: it reads saved plans, no model calls.
- `insights` are deterministic and sourced: channels most of the segment uses (common touchpoints), channels the
  brands are active on that few plans pitch (white space), and live or upcoming campaigns (why now).
- Running the missing companies is paid, so the CLI prices it and asks before it spends anything.
"""
import re
import sqlite3
from collections import defaultdict
from datetime import date

from flowscout import storage
from flowscout.account import refresh_campaigns
from flowscout.models import CompanyRun, RunMeta, Source

DEFAULT_COST = 4.00  # measured v2 full-profile cost per company (N=2)
CHANNEL_LABELS = {"ads_social": "Ads and social", "retail": "Retail and shelf", "events": "Events and trade shows",
                  "press": "Press coverage", "newsroom": "Brand newsroom", "launches": "Product launches",
                  "partnerships": "Partners and dealers", "case_studies": "Customer stories and reviews",
                  "hiring": "Hiring", "people": "People"}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def match_run(metas: list[RunMeta], seed: str) -> RunMeta | None:
    """The newest saved plan for a seed: exact name first, else the brand word ("Husqvarna Automower" ->
    "Husqvarna Group", "Roborock" -> "Beijing Roborock Technology Co., Ltd.")."""
    # the newest plan whose name is the seed or shares a distinctive word with it ("Segway Navimow" <-> "Navimow"):
    # an older exact-name plan never beats a newer one for the same brand
    words = {w for w in _words(seed) if len(w) >= 4 and w not in _GENERIC}
    return next((m for m in metas if m.company.lower() == seed.strip().lower() or words & _words(m.company)), None)


_GENERIC = {"group", "technology", "technologies", "beijing", "home", "robotics", "company", "automower", "landroid",
            "blade"}  # product-line words in seeds ("Husqvarna Automower") don't identify the company


def average_cost(metas: list[RunMeta], recent: int = 5) -> float:
    """Mean cost of the most recent runs (metas are newest first): older agent versions were cheaper."""
    costs = [m.cost_usd for m in metas if m.cost_usd > 0][:recent]
    return round(sum(costs) / len(costs), 2) if costs else DEFAULT_COST


def plan(conn: sqlite3.Connection, seeds: list[str]) -> list[dict]:
    metas = storage.list_runs(conn)  # newest first
    est = average_cost(metas)
    out = []
    for seed in seeds:
        m = match_run(metas, seed)
        out.append({"seed": seed, "run_id": m.run_id if m else None, "company": m.company if m else None,
                    "run_at": m.run_at if m else None, "est_cost": 0.0 if m else est})
    return out


def _verified_share(run: CompanyRun) -> float:
    srcs = [s for o in run.opportunities for s in o.sources]
    return sum(1 for s in srcs if s.verified_via in ("fetched", "archive")) / len(srcs) if srcs else 0.0


def prospect(run: CompanyRun, today: date, name: str | None = None) -> dict:
    opps = sorted(run.opportunities, key=lambda o: o.rank or 99)
    top5 = sorted((o.score for o in run.opportunities), reverse=True)[:5]
    top3 = opps[:3]
    live = [c for c in refresh_campaigns(run.campaigns, today) if c.status in ("live", "upcoming")]
    share = _verified_share(run)
    return {"company": name or run.company.name, "legal_name": run.company.name, "run_id": run.meta.run_id,
            "run_at": run.meta.run_at, "has_campaigns": bool(run.campaigns),
            "total_score": sum(top5), "opportunity_count": len(opps),
            "top_opportunity": opps[0].title if opps else "",
            "top_opportunity_id": opps[0].id if opps else "",
            "est_monthly_flowids": {"low": sum(o.est_monthly_flowids.low for o in top3),
                                    "high": sum(o.est_monthly_flowids.high for o in top3)},
            "suggested_package": next((o.suggested_package for o in top3 if o.suggested_package), ""),
            "live_campaigns": [c.name for c in live],
            "verified_share": round(share, 2),
            "confidence": "high" if share >= 0.6 else "medium" if share >= 0.4 else "low"}


def latest_runs(conn: sqlite3.Connection, seeds: list[str]) -> list[tuple[str, CompanyRun]]:
    """(brand name from the seed list, its newest saved plan) for every seed that has one."""
    seen, runs = set(), []
    for row in plan(conn, seeds):
        if row["run_id"] and row["run_id"] not in seen:
            seen.add(row["run_id"])
            runs.append((row["seed"], storage.load_run(conn, row["run_id"])))
    return runs


def leaderboard(runs: list[tuple[str, CompanyRun]], today: date) -> list[dict]:
    rows = sorted((prospect(r, today, name) for name, r in runs),
                  key=lambda p: (-p["total_score"], -p["est_monthly_flowids"]["high"], p["company"]))
    return [{"rank": i, **p} for i, p in enumerate(rows, 1)]


def _first_source(run: CompanyRun, signal_ids: list[str]) -> Source | None:
    by_id = {s.id: s for s in run.signals}
    for sid in signal_ids:
        s = by_id.get(sid)
        if s and s.source.url.startswith(("http://", "https://")):
            return s.source
    return None


def insights(runs: list[tuple[str, CompanyRun]], today: date) -> dict:
    """Common touchpoints, white space and why-now, each with one source per company. No model calls."""
    active: dict[str, dict[str, Source]] = defaultdict(dict)  # channel -> company -> a source
    pitched: dict[str, set[str]] = defaultdict(set)  # channel -> companies whose plan pitches it
    for name, run in runs:
        cited = {sid for o in run.opportunities for sid in o.signal_ids}
        usable = [s for s in run.signals if s.channel not in ("people", "hiring") and not s.background
                  and not s.conflict and s.source.url.startswith(("http://", "https://"))]
        # the source shown for a company: one its plan relies on, verified on the page, newest, first
        usable.sort(key=lambda s: (s.id not in cited, s.source.verified_via not in ("fetched", "archive"),
                                   -(s.source.date.toordinal() if s.source.date else 0)))
        for s in usable:
            active[s.channel].setdefault(name, s.source)
        by_id = {s.id: s for s in run.signals}
        for o in run.opportunities:
            for sid in o.signal_ids:
                if sid in by_id:
                    pitched[by_id[sid].channel].add(name)
    n = len(runs)
    label = lambda ch: CHANNEL_LABELS.get(ch, ch.replace("_", " ").capitalize())  # noqa: E731
    common = [{"touchpoint": label(ch), "channel": ch, "companies": sorted(by_co),
               "sources": [by_co[c] for c in sorted(by_co)]}
              for ch, by_co in active.items() if n >= 2 and len(by_co) >= max(2, (n + 1) // 2)]
    common.sort(key=lambda x: (-len(x["companies"]), x["touchpoint"]))
    white = []
    for ch, by_co in active.items():
        unpitched = sorted(c for c in by_co if c not in pitched.get(ch, set()))
        if len(by_co) >= 2 and len(unpitched) >= max(2, (len(by_co) + 1) // 2):
            white.append({"gap": label(ch), "channel": ch, "companies": unpitched,
                          "why_it_matters": f"{len(by_co)} of {n} brands are active here, but "
                                            f"{len(unpitched)} of their plans pitch nothing on it.",
                          "sources": [by_co[c] for c in unpitched]})
    white.sort(key=lambda x: (-len(x["companies"]), x["gap"]))
    why_now = []
    for name, run in runs:
        for c in refresh_campaigns(run.campaigns, today):
            if c.status in ("live", "upcoming"):
                src = _first_source(run, c.signal_ids)
                why_now.append({"company": name, "trigger": c.name, "status": c.status,
                                "date": c.start, "end": c.end, "sources": [src] if src else []})
    why_now.sort(key=lambda w: (w["status"] != "live", w["date"] or date.max, w["company"]))
    return {"common_touchpoints": common, "white_space": white, "why_now": why_now}
