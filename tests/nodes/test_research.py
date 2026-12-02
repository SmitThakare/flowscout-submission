from datetime import date

from flowscout.budget import BudgetTracker
from flowscout.llm import LLMRefused, SearchCitation, SearchResult
from flowscout.models import Company
from flowscout.nodes.plan_queries import CHANNELS
from flowscout.nodes.research import ExtractedSignal, ExtractedSignals, research, research_channel
from tests.fakes import FakeLLM

CO = Company(input="Navimow", name="Navimow", domain="navimow.segway.com", parent=None, segment="S")
CITE = SearchCitation(url="https://a", title="", cited_text="X3 launches at Home Depot")


def ex(idx=0, d=None):
    return ExtractedSignal(claim="X3 launches", touchpoint="retail shelf", controlled_by="brand",
                           citation_index=idx, date=d, confidence="high")


def fake(extracted, budget=None):
    return FakeLLM(
        parse_responses={"ExtractedSignals": [ExtractedSignals(signals=extracted)]},
        search_responses=[SearchResult(text="t", citations=[CITE], searches_used=1)],
        budget=budget,
    )


class RoutingLLM(FakeLLM):
    """Order-independent responses for concurrent channels: routed by channel name in the prompt."""

    def __init__(self, fail=(), **kw):
        super().__init__(**kw)
        self.fail = set(fail)

    def search(self, *, model, system, user, max_searches):
        ch = user.split("Channel: ")[1].split("\n")[0]
        with self._lock:
            self.calls.append({"kind": "search", "channel": ch, "user": user, "max_searches": max_searches})
        if ch in self.fail:
            raise LLMRefused("cyber")
        granted = self.budget.reserve_searches(max_searches)
        return SearchResult(text="t", citations=[CITE] if granted else [], searches_used=1, granted=granted)

    def parse(self, *, model, system, user, schema, effort="medium"):
        return ExtractedSignals(signals=[ex()])


def test_signal_url_and_quote_come_from_citation(make_deps):
    sigs = research_channel("retail", ["q"], CO, make_deps(fake([ex()])))
    assert sigs[0].source.url == "https://a"
    assert sigs[0].source.quote == "X3 launches at Home Depot"
    assert sigs[0].source.verified_via is None
    assert sigs[0].source.date is None
    assert sigs[0].id == "retail-0"


def test_date_passed_through_and_citations_numbered_in_prompt(make_deps):
    llm = fake([ex(d=date(2026, 3, 1))])
    sigs = research_channel("retail", ["q"], CO, make_deps(llm))
    assert sigs[0].source.date == date(2026, 3, 1)
    parse_call = [c for c in llm.calls if c["kind"] == "parse"][0]
    assert "[0] https://a" in parse_call["user"]
    assert "X3 launches at Home Depot" in parse_call["user"]


def test_bad_citation_index_dropped(make_deps):
    assert research_channel("retail", ["q"], CO, make_deps(fake([ex(5), ex(-1)]))) == []


def test_retry_only_runs_retry_channels_with_unique_ids(make_deps):
    llm = RoutingLLM()
    state = {"company": CO, "query_plan": {"retail": ["r"], "events": ["e"]},
             "retry_channels": ["retail"], "retries": 1}
    out = research(state, make_deps(llm))
    searches = [c for c in llm.calls if c["kind"] == "search"]
    assert [c["channel"] for c in searches] == ["retail"]
    assert [s.id for s in out["raw_signals"]] == ["retail-r1-0"]
    assert "partial" not in out


def test_first_pass_runs_all_planned_channels(make_deps):
    llm = RoutingLLM()
    plan = {"retail": ["r"], "events": ["e"], "press": ["p"], "hiring": ["h"], "launches": ["l"]}
    out = research({"company": CO, "query_plan": plan}, make_deps(llm))
    assert sorted(s.id for s in out["raw_signals"]) == sorted(f"{c}-0" for c in plan)


def test_budget_exhausted_marks_partial(make_deps):
    llm = fake([ex()], budget=BudgetTracker(max_searches=0))
    out = research({"company": CO, "query_plan": {"retail": ["r"]}}, make_deps(llm))
    assert out == {"raw_signals": [], "partial": True, "partial_reason": "search budget exhausted",
                   "query_plan": {"retail": ["r"]}}
    assert llm.calls == []


def test_channel_failure_recorded_not_raised(make_deps):
    llm = RoutingLLM(fail={"retail"})
    out = research({"company": CO, "query_plan": {"retail": ["r"], "events": ["e"]}}, make_deps(llm))
    assert [s.id for s in out["raw_signals"]] == ["events-0"]
    assert len(out["errors"]) == 1 and out["errors"][0].startswith("research:retail: ")
    assert "partial" not in out


def test_empty_plan_falls_back_to_channels_md_examples(make_deps):
    llm = RoutingLLM()
    research({"company": CO, "query_plan": {}}, make_deps(llm))
    searches = [c for c in llm.calls if c["kind"] == "search"]
    assert {c["channel"] for c in searches} == set(CHANNELS)
    text = "\n".join(c["user"] for c in searches)
    assert "{company}" not in text and "{domain}" not in text and "{year}" not in text
    assert f"site:{CO.domain} news OR press" in text
    assert str(date.today().year) in text
    assert all(c["max_searches"] <= (5 if c["channel"] == "people" else 2) for c in searches)


def test_budget_runs_out_inside_search_marks_partial(make_deps):
    llm = RoutingLLM(budget=BudgetTracker(max_searches=1))
    # single worker pass-through is not guaranteed; both channels may pass the pre-check
    out = research({"company": CO, "query_plan": {"retail": ["r"], "events": ["e"]}}, make_deps(llm))
    assert out["partial"] is True and out["partial_reason"] == "search budget exhausted"
    assert len(out["raw_signals"]) == 1


def test_first_pass_writes_back_the_plan_it_used(make_deps):
    llm = RoutingLLM()
    out = research({"company": CO, "query_plan": {}}, make_deps(llm))
    assert set(out["query_plan"]) == set(CHANNELS)
    assert f"site:{CO.domain} news OR press" in out["query_plan"]["newsroom"]
    planned = {"retail": ["r"]}
    assert research({"company": CO, "query_plan": planned}, make_deps(RoutingLLM()))["query_plan"] == planned


def test_fallback_plan_fits_the_plan_cap():
    from flowscout.nodes.plan_queries import MAX_PLAN_QUERIES
    from flowscout.nodes.research import _fallback_plan
    assert sum(len(q) for q in _fallback_plan(CO).values()) <= MAX_PLAN_QUERIES


def test_channel_granted_fewer_is_noted_not_partial(make_deps):
    llm = RoutingLLM(budget=BudgetTracker(max_searches=1))
    out = research({"company": CO, "query_plan": {"retail": ["r1", "r2"]}}, make_deps(llm))
    assert "partial" not in out
    assert out["errors"] == ["research:retail:budget_short"]
    assert len(out["raw_signals"]) == 1


def test_retry_rephrases_queries_and_lists_cited_urls(make_deps):
    from flowscout.models import Signal, Source
    old = Signal(id="retail-0", claim="c", channel="retail", touchpoint="t", controlled_by="brand",
                 confidence="high", source=Source(url="https://cited.example/a", date=None, quote="q"))
    other = old.model_copy(update={"id": "events-0", "channel": "events",
                                   "source": Source(url="https://events.example/b", date=None, quote="q")})
    llm = RoutingLLM()
    state = {"company": CO, "query_plan": {"retail": ["navimow home depot"]}, "signals": [old, other],
             "retry_channels": ["retail"], "retries": 1}
    out = research(state, make_deps(llm))
    user = [c for c in llm.calls if c["kind"] == "search"][0]["user"]
    assert "https://cited.example/a" in user and "https://events.example/b" not in user
    assert "different" in user
    assert "- navimow home depot\n" not in user + "\n"  # rephrased, not the same query again
    assert "navimow home depot shelf" in user  # angle from channels.md typical touchpoint
    assert "query_plan" not in out  # the original plan stays in state
    state2 = {**state, "retries": 2}
    research(state2, make_deps(llm2 := RoutingLLM()))
    user2 = [c for c in llm2.calls if c["kind"] == "search"][0]["user"]
    assert "navimow home depot display" in user2  # a different angle on the second retry


def test_retry_budget_short_never_marks_partial(make_deps):
    llm = RoutingLLM(budget=BudgetTracker(max_searches=0))
    state = {"company": CO, "query_plan": {"retail": ["r"]}, "retry_channels": ["retail"], "retries": 1}
    out = research(state, make_deps(llm))
    assert "partial" not in out and out["errors"] == ["research:retail:budget_short"]


def test_channel_exception_prints_traceback(make_deps, capsys):
    llm = RoutingLLM(fail={"retail"})
    research({"company": CO, "query_plan": {"retail": ["r"]}}, make_deps(llm))
    assert "Traceback" in capsys.readouterr().err


def test_people_channel_extracts_one_signal_per_named_person(make_deps):
    cite = SearchCitation(url="https://www.techradar.com/ceo", title="CEO interview",
                          cited_text="George Ren, CEO of Segway Navimow, said the X3 will sell at Home Depot.")
    llm = FakeLLM(
        parse_responses={"ExtractedSignals": [ExtractedSignals(signals=[ExtractedSignal(
            claim="George Ren is CEO at Segway Navimow and said the X3 will sell at Home Depot",
            touchpoint="leadership", controlled_by="brand", citation_index=0, date=None,
            confidence="high")])]},
        search_responses=[SearchResult(text="t", citations=[cite], searches_used=1)])
    sigs = research_channel("people", ["q"], CO, make_deps(llm))
    assert len(sigs) == 1
    assert sigs[0].claim.startswith("George Ren is CEO at Segway Navimow")
    assert "George Ren, CEO of Segway Navimow" in sigs[0].source.quote
    system = next(c for c in llm.calls if c["kind"] == "parse")["system"]
    assert "one signal per named person" in system and "<Name> is <Title> at <Org>" in system


def test_other_channels_keep_the_generic_extraction_prompt(make_deps):
    cite = SearchCitation(url="https://a", title="", cited_text="X3 launches")
    llm = FakeLLM(parse_responses={"ExtractedSignals": [ExtractedSignals(signals=[])]},
                  search_responses=[SearchResult(text="t", citations=[cite], searches_used=1)])
    research_channel("retail", ["q"], CO, make_deps(llm))
    assert "one signal per named person" not in next(c for c in llm.calls if c["kind"] == "parse")["system"]
