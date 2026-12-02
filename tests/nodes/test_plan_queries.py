from flowscout.config import MAX_SEARCHES, STRONG_MODEL
from flowscout.models import Company
from flowscout.nodes.plan_queries import (CHANNELS, MAX_PLAN_QUERIES, ChannelQueries, QueryPlan,
                                          plan_queries)
from tests.fakes import FakeLLM

CO = Company(input="Navimow", name="Navimow", domain="navimow.segway.com", parent="Segway-Ninebot",
             segment="Test Segment")


def cq(channel, queries):
    return ChannelQueries(channel=channel, queries=queries)


def test_plan_cap_leaves_room_for_resolve_and_retries():
    assert MAX_SEARCHES == 23
    assert MAX_PLAN_QUERIES == MAX_SEARCHES - 2 - 3 == 18


def test_plan_queries_caps_per_channel_and_returns_dict(make_deps):
    plan = QueryPlan(channels=[cq("retail", [f"q{i}" for i in range(5)]), cq("events", ["e1"])])
    llm = FakeLLM({"QueryPlan": [plan]})
    out = plan_queries({"query": "Navimow", "company": CO}, make_deps(llm))["query_plan"]
    assert out == {"retail": ["q0", "q1"], "events": ["e1"]}
    assert set(out) <= set(CHANNELS)
    call = llm.calls[0]
    assert call["model"] == STRONG_MODEL
    text = call["user"] + call["system"]
    assert "SEGMENT-MARKER" in text
    assert "Newsroom" in text  # channels.md content
    assert "navimow.segway.com" in call["user"]
    assert "18 queries in total" in call["system"]
    assert "Flowcode touchpoints" in call["system"]


def test_plan_queries_merges_repeated_channels_and_dedupes(make_deps):
    plan = QueryPlan(channels=[cq("ads_social", ["a", "a", " a ", "b"]), cq("retail", ["r"]),
                               cq("retail", ["r", "r2", "r3"]), cq("events", ["", "  "])])
    llm = FakeLLM({"QueryPlan": [plan]})
    out = plan_queries({"query": "Navimow", "company": CO}, make_deps(llm))["query_plan"]
    assert out == {"ads_social": ["a", "b"], "retail": ["r", "r2"]}


def test_plan_queries_total_capped_in_model_priority_order(make_deps):
    plan = QueryPlan(channels=[cq(ch, [f"{ch}1", f"{ch}2"]) for ch in CHANNELS])  # 20 queries
    llm = FakeLLM({"QueryPlan": [plan]})
    out = plan_queries({"query": "Navimow", "company": CO}, make_deps(llm))["query_plan"]
    assert sum(len(q) for q in out.values()) == MAX_PLAN_QUERIES
    assert list(out) == CHANNELS[:9] and "people" not in out  # the last channel loses out when capped
    assert out[CHANNELS[5]] == [f"{CHANNELS[5]}1", f"{CHANNELS[5]}2"]


def test_case_studies_channel_with_example_queries():
    from flowscout.nodes.plan_queries import CHANNELS_PATH
    from flowscout.nodes.research import _channel_rows, _fallback_plan
    assert "case_studies" in CHANNELS
    rows = dict(zip(CHANNELS, _channel_rows()))
    queries, angles = rows["case_studies"]
    assert queries and all("{company}" in q for q in queries)
    assert any("case study" in q for q in queries)
    assert angles  # typical touchpoints used to rephrase a retry
    assert "Case studies" in CHANNELS_PATH.read_text(encoding="utf-8")
    plan = _fallback_plan(CO)
    assert plan["case_studies"] and "Navimow" in plan["case_studies"][0]
