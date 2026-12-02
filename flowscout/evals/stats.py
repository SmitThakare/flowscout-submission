"""Eval statistics: judge calibration, ranking quality, percentiles. Pure functions, no dependencies."""
import math

RELEVANT = 2  # a 0-3 grade of 2 or 3 counts as relevant for precision@k


def tpr_tnr_kappa(pairs: list[tuple[bool, bool]]) -> dict:
    """(human, judge) verdicts -> true positive rate, true negative rate, Cohen's kappa (and raw agreement, which
    alone overstates a judge when one class dominates). Kappa is None when chance agreement is total."""
    n = len(pairs)
    if not n:
        return {"n": 0, "tpr": None, "tnr": None, "kappa": None, "agreement": None}
    tp = sum(h and j for h, j in pairs)
    tn = sum(not h and not j for h, j in pairs)
    pos = sum(h for h, _ in pairs)
    neg = n - pos
    po = (tp + tn) / n
    jpos = sum(j for _, j in pairs) / n
    pe = (pos / n) * jpos + (neg / n) * (1 - jpos)
    return {"n": n, "tpr": tp / pos if pos else None, "tnr": tn / neg if neg else None,
            "kappa": round((po - pe) / (1 - pe), 4) if pe < 1 else None, "agreement": po}


def _dcg(grades: list[int]) -> float:
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def ndcg_at_k(grades_in_rank_order: list[int], k: int) -> float | None:
    """nDCG@k with gain 2^g - 1. The ideal order uses every graded item. None when nothing is relevant."""
    ideal = _dcg(sorted(grades_in_rank_order, reverse=True)[:k])
    return _dcg(grades_in_rank_order[:k]) / ideal if ideal else None


def precision_at_k(grades_in_rank_order: list[int], k: int) -> float | None:
    top = grades_in_rank_order[:k]
    return sum(g >= RELEVANT for g in top) / len(top) if top else None


def p50_p95(values: list[float]) -> tuple[float | None, float | None]:
    """Percentiles with linear interpolation between closest ranks."""
    xs = sorted(values)
    if not xs:
        return None, None

    def pct(p: float) -> float:
        pos = (len(xs) - 1) * p
        lo = math.floor(pos)
        hi = min(lo + 1, len(xs) - 1)
        return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)

    return pct(0.5), pct(0.95)
