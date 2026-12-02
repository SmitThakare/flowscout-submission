"""Campaign recall against a golden list (docs/evals/golden_<company>.md) and search efficiency.

Search efficiency is per channel: the run stores its planned queries per channel, not which query returned which
signal, so a query "yields" when its channel produced at least one page-verified signal (an approximation, labelled).
"""
import re
from datetime import date

from flowscout.config import ROOT_DIR
from flowscout.models import CompanyRun

_LINE = re.compile(r"^- (.+?) \| (.+?) \| (https://\S+) \| (\d{4}-\d{2}-\d{2})$", re.M)
VERIFIED = ("fetched", "archive")


def load_golden(company: str) -> list[dict]:
    path = ROOT_DIR / "docs" / "evals" / f"golden_{company.lower()}.md"
    if not path.exists():
        return []
    return [{"name": n, "pattern": p, "url": u, "date": date.fromisoformat(d)}
            for n, p, u, d in _LINE.findall(path.read_text(encoding="utf-8"))]


def campaign_recall(run: CompanyRun, golden: list[dict]) -> dict:
    evidence = " ".join(f"{s.claim} {s.source.quote}" for s in run.signals)
    plan = " ".join([c.name for c in run.campaigns] + [f"{o.title} {o.whats_happening}" for o in run.opportunities])
    in_ev = in_plan = found = 0
    missed = []
    for g in golden:
        e, p = bool(re.search(g["pattern"], evidence, re.I)), bool(re.search(g["pattern"], plan, re.I))
        in_ev += e
        in_plan += p
        found += e or p
        if not (e or p):
            missed.append(g["name"])
    n = len(golden)
    return {"total": n, "found": found, "in_evidence": in_ev, "in_plan": in_plan,
            "recall": found / n if n else None, "missed": missed}


def search_efficiency(run: CompanyRun) -> dict:
    verified = [s for s in run.signals if s.source.verified_via in VERIFIED]
    plan = run.meta.query_plan or {}
    queries = sum(len(q) for q in plan.values())
    yielding = sum(len(q) for ch, q in plan.items() if any(s.channel == ch for s in verified))
    return {"searches_per_verified_signal": run.meta.searches / len(verified) if verified and run.meta.searches
            else None,
            "share_of_queries_with_a_verified_signal": yielding / queries if queries else None,
            "verified_signals": len(verified)}
