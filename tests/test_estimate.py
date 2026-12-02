from flowscout.estimate import estimate_flowids
from flowscout.models import Assumption


def a(name, value, url=None, est=True):
    return Assumption(name=name, value=value, source_url=url, is_estimate=est)


def test_estimate_math():
    units = a("units_per_year", 120000, "https://x.com/s1", False)
    reach = a("reach", 0.6)
    rate = a("identify_rate", 0.25)
    e = estimate_flowids(units, reach, rate)
    assert (e.low, e.mid, e.high) == (750, 1500, 2250)
    assert e.assumptions == [units, reach, rate]


def test_estimate_rounds_to_int():
    e = estimate_flowids(a("u", 1000), a("r", 0.5), a("i", 0.5))  # mid = 20.83
    assert (e.low, e.mid, e.high) == (10, 21, 31)
    assert all(isinstance(v, int) for v in (e.low, e.mid, e.high))
