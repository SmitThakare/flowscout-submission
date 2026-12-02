from datetime import date

from flowscout.config import STRONG_MODEL
from flowscout.llm import LLMRefused
from flowscout.models import Company, Signal, Source, Touchpoint
from flowscout.nodes.touchpoints import TouchpointMap, touchpoints
from tests.fakes import FakeLLM

CO = Company(input="Navimow", name="Navimow", domain="navimow.segway.com", parent=None, segment="Test Segment")


def sig(i, quote, d=date(2026, 5, 1), **kw):
    return Signal(id=i, claim=f"claim {i}", channel="retail", touchpoint="shelf", controlled_by="retailer",
                  source=Source(url=f"https://x.com/{i}", date=d, quote=quote, verified_via="fetched"),
                  confidence="high", **kw)


def tp(i, ids, status="new", name="Shelf"):
    return Touchpoint(id=i, name=name, lifecycle_stage="buy", controlled_by="retailer", status=status,
                      can_place_code=True, signal_ids=ids, rationale="r")


def run(llm, signals, make_deps):
    return touchpoints({"company": CO, "signals": signals}, make_deps(llm))


def test_prompt_contains_only_verified_signals(make_deps):
    s = [sig("s1", "QUOTE-ONE"), sig("s2", "QUOTE-TWO", d=None, background=True)]
    llm = FakeLLM({"TouchpointMap": [TouchpointMap(touchpoints=[tp("a", ["s1"])])]})
    run(llm, s, make_deps)
    call = llm.calls[0]
    assert call["model"] == STRONG_MODEL and call["effort"] == "medium"
    u = call["user"]
    assert "QUOTE-ONE" in u and "QUOTE-TWO" in u
    assert "s1 | 2026-05-01 | claim s1 | QUOTE-ONE | https://x.com/s1" in u
    assert "undated" in u and "(background)" in u
    assert "Navimow" in u and "SEGMENT-MARKER" in u
    assert "CachedPage" not in u


def test_conflict_marker(make_deps):
    s = [sig("s1", "Q1", conflict=True, conflict_with=["s2"]), sig("s2", "Q2")]
    llm = FakeLLM({"TouchpointMap": [TouchpointMap(touchpoints=[])]})
    run(llm, s, make_deps)
    assert "(conflict with s2)" in llm.calls[0]["user"]


def test_touchpoint_with_unknown_signal_id_dropped(make_deps):
    m = TouchpointMap(touchpoints=[tp("a", ["s1"], name="Keep"), tp("b", ["nope"], name="Bad"),
                                   tp("c", [], name="Empty"), tp("d", ["s1", "zzz"], name="Mixed")])
    res = run(FakeLLM({"TouchpointMap": [m]}), [sig("s1", "q")], make_deps)
    out = res["touchpoints"]
    assert [t.name for t in out] == ["Keep", "Mixed"]  # unknown ids filtered; dropped only when none remain
    assert [t.id for t in out] == ["tp-1", "tp-2"]
    assert out[1].signal_ids == ["s1"]
    assert res["errors"] == ["touchpoints:dropped:2"]


def test_all_existing_status(make_deps):
    m = TouchpointMap(touchpoints=[tp("x", ["s1"], status="new"), tp("y", ["s1"], status="existing")])
    out = run(FakeLLM({"TouchpointMap": [m]}), [sig("s1", "q")], make_deps)["touchpoints"]
    assert [t.status for t in out] == ["existing", "existing"]
    assert [t.id for t in out] == ["tp-1", "tp-2"]


def test_no_signals_skips_model(make_deps):
    llm = FakeLLM()
    assert run(llm, [], make_deps) == {"touchpoints": []}
    assert llm.calls == []


def test_model_error_recorded(make_deps):
    class Boom(FakeLLM):
        def parse(self, **kw):
            raise LLMRefused("x")

    out = touchpoints({"company": CO, "signals": [sig("s1", "q")], "errors": ["old"]}, make_deps(Boom()))
    assert out["touchpoints"] == []
    assert out["errors"][0] == "old" and out["errors"][1].startswith("touchpoints: ")


def test_flowcode_knowledge_in_system_and_channel_kind_kept(make_deps):
    t = tp("a", ["s1"]).model_copy(update={"channel_kind": "digital"})
    llm = FakeLLM({"TouchpointMap": [TouchpointMap(touchpoints=[t])]})
    out = run(llm, [sig("s1", "q")], make_deps)
    system = llm.calls[0]["system"]
    assert "channel_kind" in system and "physical" in system and "digital" in system
    assert "Flowcode product profiles" in system and "FlowURLs™" in system
    assert out["touchpoints"][0].channel_kind == "digital"
