"""verify_gate: the shipping gate inside live research, after the skeptic and ground filters and before rank.

Each "What's happening" claim is judged against its cached source page (Sonnet, flowscout.evals.verify), then the
4-check gate (flowscout.gate) keeps only claims with the quote on the page, a current date, a "supported" verdict and
no "overstated" verdict. Moved claims stay on the idea as `unverified_cited` (shown folded, never counted); an idea left
with no shipped claim is dropped, so rank, the emails, the brief, Slack and HubSpot only ever see shipped claims.

Fails closed: a judge error or a page missing from the cache means no verdict, so the claim does not ship; if the step
itself breaks, no idea ships.
"""
import sys
import traceback
from datetime import date, datetime, timezone

from flowscout.deps import Deps
from flowscout.evals.labels import claim_key
from flowscout.evals.verify import verify_claims
from flowscout.gate import gate_run
from flowscout.graph.state import RunState
from flowscout.models import CompanyRun, RunMeta

PENDING = "pending"  # verdict keys before the run id exists; run_company re-keys them under the saved run id


def verify_gate(state: RunState, deps: Deps, today: date | None = None) -> dict:
    today = today or date.today()
    opps = state.get("opportunities") or []
    if not opps:
        return {"gate_stats": {"claims": 0, "moved": 0, "no_support": [], "judged": 0, "judge_errors": 0}}
    try:
        company = state["company"]
        run = CompanyRun(meta=RunMeta(run_id=PENDING, company=company.name, segment=company.segment,
                                      run_at=datetime.now(timezone.utc)),
                         company=company, signals=state.get("signals") or [], opportunities=opps,
                         touchpoints=state.get("touchpoints") or [],
                         campaigns=state.get("campaigns") or [])
        rep = verify_claims(run, deps.cache, deps.llm, today=today, skip_errors=True)
        supported, overstated = {}, {}
        for d in rep.verdicts:
            k = claim_key(PENDING, d["opp_id"], d["claim"], d["url"])
            supported[k], overstated[k] = d["supported"], d["overstated"]
        fetched = {}
        for sg in run.signals:
            page = deps.cache.get(sg.source.url)
            if page is not None:
                fetched[sg.source.url] = page.fetched_at
        gated, stats = gate_run(run, supported, today, overstated=overstated, fetched=fetched)
    except Exception as exc:  # noqa: BLE001 - fail closed: nothing unchecked ships
        print(traceback.format_exc(), file=sys.stderr)
        return {"opportunities": [], "errors": list(state.get("errors") or []) + [f"verify_gate: {exc}"],
                "gate_stats": {"claims": 0, "moved": 0, "no_support": [o.id for o in opps], "error": str(exc)}}
    stats.update(judged=rep.judged, judge_errors=sum(f.check == "judge_error" for f in rep.failures))
    verdicts = [{k: d[k] for k in ("opp_id", "claim", "url", "relevant", "supported", "overstated")}
                for d in rep.verdicts]
    return {"opportunities": [o for o in gated.opportunities if not o.no_support], "signals": gated.signals,
            "gate_stats": stats, "gate_verdicts": verdicts}
