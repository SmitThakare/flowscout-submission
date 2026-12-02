"""Monthly FlowID estimate: a labeled assumption chain, units/yr x reach x identify rate / 12."""
from flowscout.models import Assumption, FlowIDEstimate


def estimate_flowids(units_per_year: Assumption, reach: Assumption, identify_rate: Assumption) -> FlowIDEstimate:
    mid = units_per_year.value * reach.value * identify_rate.value / 12
    return FlowIDEstimate(low=round(mid * 0.5), mid=round(mid), high=round(mid * 1.5),
                          assumptions=[units_per_year, reach, identify_rate])
