import json
from datetime import date, datetime, timedelta, timezone

import pytest

from flowscout import service
from flowscout.budget import BudgetTracker
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.evals.verify import ClaimVerdict
from flowscout.llm import SearchCitation, SearchResult
from flowscout.models import Assumption, CitedSentence, Company, JourneyStep, Touchpoint
from flowscout.nodes.account_intel import AccountDraft
from flowscout.nodes.rep_kit import RepKitSet
from flowscout.nodes.ideate import Idea, Ideas, Verdict, Verdicts
from flowscout.nodes.journeys import Draft, DraftOpp
from flowscout.nodes.plan_queries import ChannelQueries, QueryPlan
from flowscout.nodes.research import ExtractedSignal, ExtractedSignals
from flowscout.nodes.source_check import Conflicts, SupportVerdict
from flowscout.nodes.touchpoints import TouchpointMap
from flowscout.segments import load_active_segment
from flowscout.storage import connect, list_runs
from tests.fakes import FakeLLM

NOW = datetime.now(timezone.utc)
WHEN = date.today() - timedelta(days=30)
URL1, URL2 = "https://news.example/navimow-x3", "https://retail.example/navimow"
Q1 = "Segway Navimow's new X3 series launches in Home Depot stores this spring, with a QR code on every box."
Q2 = "The robotic mower works without boundary wires and is available for pre-order now."


def company(status="ok", note=""):
    return Company(input="Navimow", name="Navimow", domain=None, parent=None, segment="x",
                   status=status, note=note)


def resolve_search():
    return SearchResult(text="Navimow is a Segway robot mower.", searches_used=1,
                        citations=[SearchCitation(url=URL1, title="t", cited_text=Q1)])


def a(name, value):
    return Assumption(name=name, value=value, source_url=None, is_estimate=True)


def scripted_llm(status="ok", note=""):
    sigs = ExtractedSignals(signals=[
        ExtractedSignal(claim="X3 launches at Home Depot", touchpoint="Retail shelf", controlled_by="retailer",
                        citation_index=0, date=WHEN, confidence="high"),
        ExtractedSignal(claim="Pre-orders open", touchpoint="Web store", controlled_by="brand",
                        citation_index=1, date=WHEN, confidence="high")])
    tp = Touchpoint(id="x", name="Home Depot shelf", lifecycle_stage="consider", controlled_by="retailer",
                    status="existing", can_place_code=True, signal_ids=["retail-0"], rationale="r")
    idea = Idea(name="Box-top QR", lens="x", lifecycle_stage="set_up", controlled_by="brand", channel_kind="physical",
                anchor_signal_ids=["retail-0"], flowcode_products=["FlowHub"], can_place_code=True, rationale="r")
    opp = DraftOpp(
        title="X3 shelf quiz to box scan", touchpoint="tp-1", controlled_by="retailer", lifecycle_stage="consider",
        whats_happening_sentences=[CitedSentence(sentence="X3 launches at Home Depot", signal_ids=["retail-0"])],
        flowcode_play="Shelf quiz to box scan", why_flowcode="FlowID links shelf to box",
        flowcode_products=["FlowHub"], signal_ids=["retail-0", "retail-1"], fit_rationale="r", fit_score=25,
        buyer_role="CMO", next_step="call", confidence="high",
        journey_steps=[JourneyStep(order=i, touchpoint_id=t, action="a", flowcode_products=["FlowHub"],
                                   data_captured=["model"]) for i, t in enumerate(["tp-1", "new-1", "tp-1"], 1)],
        units_per_year=a("units", 100000), reach=a("reach", 0.5), identify_rate=a("rate", 0.3))
    return FakeLLM(
        search_responses=[
            resolve_search(),
            SearchResult(text="x", searches_used=1, citations=[
                SearchCitation(url=URL1, title="t", cited_text=Q1),
                SearchCitation(url=URL2, title="t2", cited_text=Q2)])],
        parse_responses={
            "Company": [company(status, note)],
            "QueryPlan": [QueryPlan(channels=[ChannelQueries(channel="retail", queries=["navimow home depot"])])],
            "ExtractedSignals": [sigs],
            "SupportVerdict": [SupportVerdict(supports=True, reason="ok")] * 2,
            "Conflicts": [Conflicts(pairs=[])],
            "TouchpointMap": [TouchpointMap(touchpoints=[tp])],
            "Ideas": [Ideas(ideas=[idea])] + [Ideas(ideas=[])] * 5,
            "Verdicts": [Verdicts(items=[Verdict(idea_name="Box-top QR", keep=True, reason="ok")])],
            "Draft": [Draft(opportunities=[opp])],
            "AccountDraft": [AccountDraft(campaigns=[], contacts=[], partners=[])],
            "RepKitSet": [RepKitSet(kits=[])],
            "ClaimVerdict": [ClaimVerdict(reasoning="ok", relevant=True, supported=True, overstated=False)] * 10})


@pytest.fixture
def make_deps(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "OUTPUTS_DIR", tmp_path / "out")
    for k in ["SLACK_BOT_TOKEN", "SLACK_CHANNEL", "SLACK_WEBHOOK_URL"]:
        monkeypatch.delenv(k, raising=False)
    conns = []

    def _make(llm):
        conn = connect(tmp_path / "t.db")
        conns.append(conn)
        cache = PageCache(tmp_path / "cache")
        body = " ".join(["The X3 series is Navimow's wire-free robotic mower range for mid-size lawns."] * 8)
        cache.put(URL1, 200, f"News, {WHEN.isoformat()}. " + Q1 + " " + Q2 + " " + body, NOW)
        return Deps(llm=llm, conn=conn, cache=cache, catalog=None, segment=load_active_segment(), offline=True)
    yield _make
    for c in conns:
        c.close()


def test_graph_end_to_end_with_fake_llm(make_deps, tmp_path):
    deps = make_deps(scripted_llm())
    run = service.run_company("Navimow", deps)
    assert len(run.opportunities) >= 1
    assert [o.rank for o in run.opportunities] == list(range(1, len(run.opportunities) + 1))
    urls = {s.source.url for s in run.signals}
    assert all(src.url in urls for o in run.opportunities for src in o.sources)
    assert run.meta.searches == 2 and not run.meta.partial and run.meta.run_id.startswith("navimow-")
    assert any(len(o.journey_steps) == 3 for o in run.opportunities)
    assert service.get_run(run.meta.run_id, deps) == run
    out = tmp_path / "out"
    assert json.loads((out / "navimow.json").read_text())["meta"]["run_id"] == run.meta.run_id
    assert "## Top 5" in (out / "navimow.md").read_text()
    assert service.replay(run.meta.run_id, deps) == (out / "navimow.md").read_text()


def test_ambiguous_company_raises_and_saves_nothing(make_deps, tmp_path):
    llm = FakeLLM(search_responses=[resolve_search()],
                  parse_responses={"Company": [company("ambiguous", "Navimow or Segway Navimow?")]})
    deps = make_deps(llm)
    with pytest.raises(service.CompanyNotResolved) as e:
        service.run_company("Navimow", deps)
    assert "Segway Navimow" in e.value.company.note
    assert list_runs(deps.conn) == [] and not (tmp_path / "out").exists()


def test_budget_exhaustion_yields_partial_run(make_deps, monkeypatch):
    monkeypatch.setattr(service, "BudgetTracker", lambda: BudgetTracker(max_searches=1))
    llm = FakeLLM(search_responses=[resolve_search()],
                  parse_responses={"Company": [company()], "QueryPlan": [QueryPlan(channels=[ChannelQueries(channel="retail", queries=["q"])])]})
    deps = make_deps(llm)
    run = service.run_company("Navimow", deps)
    assert run.meta.partial is True and run.meta.partial_reason
    # retries found no budget left (the segment's must-cover queries add channels, each short of budget)
    assert all(e.startswith("research:") and e.endswith(":budget_short") for e in run.errors)
    assert "Partial run" in service.replay(run.meta.run_id, deps)
    assert list_runs(deps.conn)[0].partial is True


def test_node_exception_yields_partial_run(make_deps):
    llm = scripted_llm()
    llm.parse_responses.pop("QueryPlan")  # plan_queries has no guard: FakeLLM raises AssertionError
    deps = make_deps(llm)
    run = service.run_company("Navimow", deps)
    assert run.meta.partial is True
    assert any(e.startswith("plan_queries: ") for e in run.errors)
    assert run.opportunities == [] and service.get_run(run.meta.run_id, deps) == run


def test_slack_summary_failure_not_fatal(make_deps, monkeypatch):
    def boom(run, deps):
        raise RuntimeError("slack down")
    monkeypatch.setattr(service, "post_run_summary", boom)
    run = service.run_company("Navimow", make_deps(scripted_llm()))
    assert run.opportunities


def test_account_intel_and_rep_kit_failures_are_logged_and_the_run_continues(make_deps):
    llm = scripted_llm()
    llm.parse_responses.pop("AccountDraft")
    llm.parse_responses.pop("RepKitSet")
    run = service.run_company("Navimow", make_deps(llm))
    assert run.opportunities and not run.meta.partial
    assert any(e.startswith("account_intel: ") for e in run.errors)
    assert any(e.startswith("rep_kit: ") for e in run.errors)
    assert run.campaigns == run.contacts == run.partners == []
    assert run.rep_kits and all(k.source == "template" for k in run.rep_kits)  # A3: drafts always exist


def test_account_intel_runs_between_source_check_and_touchpoints(make_deps):
    llm = scripted_llm()
    run = service.run_company("Navimow", make_deps(llm))
    order = [c["schema"] for c in llm.calls if c["kind"] == "parse"]
    assert order.index("SupportVerdict") < order.index("AccountDraft") < order.index("TouchpointMap")
    assert order.index("Draft") < order.index("RepKitSet")
    assert run.campaigns == [] and all(k.source == "template" for k in run.rep_kits)


def test_on_step_reports_each_finished_node_in_order(make_deps):
    seen = []
    run = service.run_company("Navimow", make_deps(scripted_llm()), on_step=lambda name, update: seen.append(name))
    assert seen[:3] == ["resolve", "plan_queries", "research"]
    assert seen[-3:] == ["rank", "rep_kit", "glance"]
    assert "journeys_and_match" in seen and run.opportunities


def test_on_step_failure_never_breaks_the_run(make_deps):
    def boom(name, update):
        raise RuntimeError("page closed")
    run = service.run_company("Navimow", make_deps(scripted_llm()), on_step=boom)
    assert run.opportunities and not run.meta.partial
