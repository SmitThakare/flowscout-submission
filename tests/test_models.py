from datetime import date, datetime

import pytest
from pydantic import ValidationError

from flowscout.models import (
    Company,
    CompanyRun,
    FlowIDEstimate,
    Opportunity,
    RunMeta,
    ScoreBreakdown,
    Signal,
    Source,
    Touchpoint,
)


def _source(d=date(2026, 10, 1)):
    return Source(url="https://example.com/a", date=d, quote="a quote")


def _opportunity(sources):
    return Opportunity(
        id="o1",
        title="QR on packaging",
        touchpoint="packaging",
        controlled_by="brand",
        lifecycle_stage="own",
        whats_happening="Launching a new product",
        why_flowcode="Connects pack to app",
        flowcode_products=["Flowcode Pro"],
        play_type="proven",
        precedent=None,
        signal_ids=["s1"],
        sources=sources,
        fit_rationale="Strong fit",
        fit_score=80,
        est_monthly_flowids=FlowIDEstimate(low=1, mid=2, high=3, assumptions=[]),
        buyer_role="CMO",
        next_step="Intro call",
        confidence="high",
    )


def test_opportunity_requires_a_dated_source():
    with pytest.raises(ValidationError):
        _opportunity([])
    with pytest.raises(ValidationError):
        _opportunity([_source(None)])
    assert _opportunity([_source(None), _source()]).suggested_package == ""


def test_score_breakdown_bounds():
    with pytest.raises(ValidationError):
        ScoreBreakdown(recency=26, fit=0, evidence=0, deal_size=0)
    assert ScoreBreakdown(recency=25, fit=30, evidence=25, deal_size=20).total == 100


def test_company_run_roundtrips_json():
    run = CompanyRun(
        meta=RunMeta(
            run_id="r1",
            company="Acme",
            segment="consumer",
            run_at=datetime(2026, 11, 22, 12, 0),
            query_plan={"launches": ["acme launch"]},
        ),
        company=Company(
            input="acme", name="Acme", domain="acme.com", parent=None, segment="consumer"
        ),
        signals=[
            Signal(
                id="s1",
                claim="Acme launches X",
                channel="launches",
                touchpoint="packaging",
                controlled_by="brand",
                source=_source(),
                confidence="high",
            )
        ],
        touchpoints=[
            Touchpoint(
                id="t1",
                name="Pack",
                lifecycle_stage="own",
                controlled_by="brand",
                status="existing",
                can_place_code=True,
                signal_ids=["s1"],
                rationale="r",
            )
        ],
        opportunities=[_opportunity([_source()])],
    )
    assert CompanyRun.model_validate_json(run.model_dump_json()) == run
