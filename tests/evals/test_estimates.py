"""FlowID estimates must follow from their stated inputs."""
from flowscout.estimate import estimate_flowids
from flowscout.evals.estimates import estimate_checks
from flowscout.models import Assumption, FlowIDEstimate
from tests.test_render import make_run


def a(name, value, url=None, est=True):
    return Assumption(name=name, value=value, source_url=url, is_estimate=est)


def run_with(*estimates):
    run = make_run(len(estimates))
    for o, e in zip(sorted(run.opportunities, key=lambda o: o.rank), estimates):
        o.est_monthly_flowids = e
    return run


def test_a_consistent_estimate_passes():
    good = estimate_flowids(a("units", 12000), a("reach", 0.5), a("identify rate", 0.4))
    rep = estimate_checks(run_with(good))
    assert rep.opportunities == 1 and rep.consistent == 1 and rep.failures == []


def test_each_inconsistency_is_flagged():
    tampered = estimate_flowids(a("units", 12000), a("reach", 0.5), a("identify rate", 0.4))
    tampered = tampered.model_copy(update={"high": tampered.high * 3})  # range no longer follows from inputs
    missing = FlowIDEstimate(low=1, mid=2, high=3, assumptions=[a("units", 100)])
    bad_rate = estimate_flowids(a("units", 1000), a("reach", 1.4), a("identify rate", 0.3))
    benchmark = estimate_flowids(a("units", 1000), a("reach", 0.5),
                                 a("identify rate: Waterpik 76% sweepstakes benchmark", 0.35))
    unsourced = estimate_flowids(a("units", 1000, est=False), a("reach", 0.5), a("identify rate", 0.3))
    rep = estimate_checks(run_with(tampered, missing, bad_rate, benchmark, unsourced))
    kinds = {(f.rank, f.kind) for f in rep.failures}
    assert kinds == {(1, "math_mismatch"), (2, "missing_inputs"), (3, "rate_out_of_range"),
                     (4, "benchmark_without_link"), (5, "data_without_source")}
    assert rep.consistent == 0
