"""Ranking quality from user labels, and an LLM rubric judge."""
from pydantic import BaseModel

from flowscout.config import JUDGE_MODEL
from flowscout.models import CompanyRun


class RankingReport(BaseModel):
    labeled: int
    approved: int = 0
    top5_hits: int = 0
    top5_n: int = 0
    n_good: int = 0
    n_bad: int = 0
    approve_rate: float | None = None
    precision_at_5: float | None = None
    mean_score_good: float | None = None
    mean_score_bad: float | None = None


# Recommendation rubric of Bhandari et al., "Actionable Advice from Reviews via Mixture of LoRA Experts"
# (arXiv 2601.12338): an eight-dimension operational rubric for business recommendations.
DIMENSIONS = ["actionability", "specificity", "feasibility", "expected_impact", "novelty", "non_redundancy", "bias",
              "clarity"]


class RubricScore(BaseModel):
    opportunity_id: str
    reasoning: str = ""  # written before the scores (field order), so the scores follow from it
    specific_to_company: int
    sourced: int
    correct_flowcode_product: int
    innovative: int
    # 1-5 each; 0 = not scored (judge results saved before these existed)
    actionability: int = 0
    specificity: int = 0
    feasibility: int = 0
    expected_impact: int = 0
    novelty: int = 0
    non_redundancy: int = 0
    bias: int = 0  # 5 = balanced, no unsupported favouring of one product, channel or vendor
    clarity: int = 0


class JudgeReport(BaseModel):
    # failed counts opportunities whose judge call raised
    per_opportunity: list[RubricScore]
    failed: int = 0


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def ranking_eval(runs: list[CompanyRun], reviews: list[dict]) -> RankingReport:
    latest: dict[tuple[str, str], str] = {}
    for r in reviews:  # rows arrive oldest first, so the last one wins
        latest[(r["run_id"], r["opportunity_id"])] = r["verdict"]
    labeled = 0
    approved = 0
    hits: list[bool] = []
    good: list[float] = []
    bad: list[float] = []
    for run in runs:
        rows = [(o, latest[(run.meta.run_id, o.id)]) for o in run.opportunities
                if (run.meta.run_id, o.id) in latest]
        labeled += len(rows)
        for o, v in rows:
            if v == "approve":
                approved += 1
                good.append(o.score)
            else:
                bad.append(o.score)
        top5 = sorted(rows, key=lambda r: r[0].rank)[:5]
        hits += [v == "approve" for _, v in top5]
    return RankingReport(
        labeled=labeled, approved=approved, top5_hits=sum(hits), top5_n=len(hits),
        n_good=len(good), n_bad=len(bad),
        approve_rate=approved / labeled if labeled else None,
        precision_at_5=sum(hits) / len(hits) if hits else None,
        mean_score_good=_mean(good), mean_score_bad=_mean(bad))


JUDGE_SYSTEM = (
    "You grade one Flowcode sales opportunity for a company. Write your reasoning first, then score each criterion "
    "1 (poor) to 5 (excellent): specific_to_company (not generic), sourced (claims backed by the given quotes), "
    "correct_flowcode_product (products fit the use case), innovative (beyond an obvious QR code); and the "
    "recommendation rubric: actionability (a rep could act on it this week: who, what, next step), specificity "
    "(concrete to this company, product, channel and moment; generic advice that fits any brand scores 1), "
    "feasibility (the company and Flowcode could ship it within a quarter with what exists today), expected_impact "
    "(likely business effect if done), novelty (not an idea the brand already runs), non_redundancy (distinct from "
    "the other ideas listed), bias (5 = balanced; no unsupported favouring of one product, channel or vendor), clarity "
    "(a reader understands it on first read). Return opportunity_id unchanged.")

# A deliberately generic idea: the judge must score it low on specificity, or the judge can't be trusted.
GENERIC_IDEA = {"title": "Add QR codes to your marketing to engage customers",
                "whats_happening": "The company does marketing across several channels.",
                "why_flowcode": "QR codes connect offline and online experiences.", "products": "Flowcodes"}


def _clamp(v: int) -> int:
    return max(1, min(5, int(v)))


def judge_eval(run: CompanyRun, deps) -> JudgeReport:
    out: list[RubricScore] = []
    failed = 0
    for o in run.opportunities:
        quotes = "\n".join(f"- {s.quote}" for s in o.sources)
        others = "\n".join(f"- {x.title}" for x in run.opportunities if x.id != o.id) or "- none"
        user = (f"opportunity_id: {o.id}\nCompany: {run.company.name}\nTitle: {o.title}\n"
                f"What is happening: {o.whats_happening}\nWhy Flowcode: {o.why_flowcode}\n"
                f"Products: {', '.join(o.flowcode_products)}\nNext step: {o.next_step}\n"
                f"Source quotes:\n{quotes}\n\nOther ideas in this plan:\n{others}")
        try:
            s = deps.llm.parse(model=JUDGE_MODEL, system=JUDGE_SYSTEM, user=user, schema=RubricScore)
        except Exception:  # noqa: BLE001
            failed += 1
            continue
        dims = {d: _clamp(getattr(s, d)) if getattr(s, d) else 0 for d in DIMENSIONS}
        out.append(RubricScore(opportunity_id=o.id, reasoning=s.reasoning,
                               specific_to_company=_clamp(s.specific_to_company), sourced=_clamp(s.sourced),
                               correct_flowcode_product=_clamp(s.correct_flowcode_product),
                               innovative=_clamp(s.innovative), **dims))
    return JudgeReport(per_opportunity=out, failed=failed)


def recommendation_means(rep: JudgeReport) -> dict[str, float | None]:
    return {d: _mean([getattr(s, d) for s in rep.per_opportunity if getattr(s, d)]) for d in DIMENSIONS}


def generic_canary(deps, company: str) -> dict:
    """Score the deliberately generic idea; it passes when the judge gives it 2 or less on specificity."""
    g = GENERIC_IDEA
    s = deps.llm.parse(model=JUDGE_MODEL, system=JUDGE_SYSTEM, schema=RubricScore,
                       user=(f"opportunity_id: generic\nCompany: {company}\nTitle: {g['title']}\n"
                             f"What is happening: {g['whats_happening']}\nWhy Flowcode: {g['why_flowcode']}\n"
                             f"Products: {g['products']}\nNext step: Reach out.\nSource quotes:\n- none\n\n"
                             "Other ideas in this plan:\n- none"))
    return {"specificity": s.specificity, "passes": 0 < s.specificity <= 2}
