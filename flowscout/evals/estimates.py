"""FlowID estimate consistency (code only, $0): each range must follow from its stated inputs.

An estimate is units/yr x reach x identify rate / 12, low/high at 50%/150% of the midpoint (flowscout.estimate).
Flags: the numbers don't follow from the inputs; inputs missing; a rate outside 0-1; an input that names a benchmark
but links no source; an input presented as data (not an estimate) with no source. No standard exists for this check;
range hit rate against real FlowIDs needs actuals, which do not exist yet.
"""
import re
from dataclasses import dataclass, field

from flowscout.models import CompanyRun

TOLERANCE = 0.01  # 1% (plus one FlowID for rounding)
_BENCHMARK = re.compile(r"\b(benchmark|case study|reported|according to)\b", re.I)


@dataclass
class EstimateFailure:
    kind: str  # math_mismatch | missing_inputs | rate_out_of_range | benchmark_without_link | data_without_source
    rank: int
    title: str
    detail: str


@dataclass
class EstimateReport:
    opportunities: int = 0
    consistent: int = 0
    failures: list[EstimateFailure] = field(default_factory=list)


def _off(stated: int, expected: float) -> bool:
    return abs(stated - expected) > max(1.0, TOLERANCE * abs(expected))


def estimate_checks(run: CompanyRun) -> EstimateReport:
    rep = EstimateReport()
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        rep.opportunities += 1
        e = o.est_monthly_flowids
        found: list[EstimateFailure] = []
        if len(e.assumptions) != 3:
            found.append(EstimateFailure("missing_inputs", o.rank, o.title,
                                         f"{len(e.assumptions)} of 3 inputs (units/yr, reach, identify rate)"))
        else:
            units, reach, rate = e.assumptions
            mid = units.value * reach.value * rate.value / 12
            if _off(e.mid, mid) or _off(e.low, mid * 0.5) or _off(e.high, mid * 1.5):
                found.append(EstimateFailure("math_mismatch", o.rank, o.title,
                                             f"stated {e.low:,}-{e.high:,}, inputs give {mid * 0.5:,.0f}-{mid * 1.5:,.0f}"))
            for x in (reach, rate):
                if not 0 < x.value <= 1:
                    found.append(EstimateFailure("rate_out_of_range", o.rank, o.title, f"{x.name} = {x.value}"))
        for x in e.assumptions:
            if not x.source_url and _BENCHMARK.search(x.name):
                found.append(EstimateFailure("benchmark_without_link", o.rank, o.title, x.name))
            elif not x.source_url and not x.is_estimate:
                found.append(EstimateFailure("data_without_source", o.rank, o.title, x.name))
        rep.failures += found
        rep.consistent += not found
    return rep
