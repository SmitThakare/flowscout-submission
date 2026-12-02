"""A1: the plan always covers promotions/cashback/UGC and dealer/online-to-offline pickup (the two golden Navimow
campaigns the fully fixed run missed). The must-cover queries live in docs/industries.md, not in code."""
import re

from flowscout.evals.search import load_golden
from flowscout.models import Company
from flowscout.nodes.plan_queries import MAX_PLAN_QUERIES, ChannelQueries, QueryPlan, ensure_coverage, plan_queries
from flowscout.segments import load_active_segment
from tests.fakes import FakeLLM

CO = Company(input="Navimow", name="Navimow", domain="navimow.com", parent="Segway-Ninebot", segment="s")
MISSED = ("$200 new-model cashback and UGC campaign", "Dealer and online-to-offline pickup program")


def _golden_patterns():
    return {g["name"]: g["pattern"] for g in load_golden("navimow") if g["name"] in MISSED}


def test_segment_config_lists_must_cover_queries():
    seg = load_active_segment()
    assert {m["channel"] for m in seg.must_cover} >= {"ads_social", "retail"}
    assert all("{name}" in m["query"] for m in seg.must_cover)


def test_plan_without_them_gets_queries_matching_both_missed_golden_campaigns():
    seg = load_active_segment()
    plan = {"newsroom": ["Navimow news 2026"], "events": ["Navimow CES 2026"]}
    out = ensure_coverage(plan, seg.must_cover, name="Navimow", year=2026)
    queries = [q for qs in out.values() for q in qs]
    for name, pattern in _golden_patterns().items():
        assert any(re.search(pattern, q, re.I) for q in queries), name
    assert out["newsroom"] == ["Navimow news 2026"]  # existing queries kept


def test_a_full_plan_stays_within_the_caps():
    seg = load_active_segment()
    channels = ["newsroom", "press", "launches", "events", "retail", "ads_social", "partnerships", "hiring",
                "case_studies"]
    plan = {ch: [f"{ch} 1", f"{ch} 2"] for ch in channels}  # 18 queries: the cap
    out = ensure_coverage(plan, seg.must_cover, name="Navimow", year=2026)
    assert sum(len(q) for q in out.values()) <= MAX_PLAN_QUERIES
    assert all(len(q) <= 2 for q in out.values())
    queries = [q for qs in out.values() for q in qs]
    for name, pattern in _golden_patterns().items():
        assert any(re.search(pattern, q, re.I) for q in queries), name


def test_plan_queries_applies_the_segment_must_cover_list(make_deps):
    llm = FakeLLM({"QueryPlan": [QueryPlan(channels=[ChannelQueries(channel="events", queries=["e1"])])]})
    deps = make_deps(llm)
    deps.segment = load_active_segment()
    out = plan_queries({"query": "Navimow", "company": CO}, deps)["query_plan"]
    assert any("cashback" in q.lower() for q in out.get("ads_social", []))
    assert any("online-to-offline" in q.lower() for q in out.get("retail", []))
