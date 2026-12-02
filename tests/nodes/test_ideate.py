from datetime import date, datetime, timezone

from flowscout.catalog.build import Case, FlowcodeCatalog
from flowscout.config import STRONG_MODEL
from flowscout.models import Company, Signal, Source, Touchpoint
from flowscout.nodes.ideate import LENSES, Idea, Ideas, Verdict, Verdicts, ideate_touchpoints
from tests.fakes import FakeLLM

CO = Company(input="Navimow", name="Navimow", domain="navimow.segway.com", parent=None, segment="Test Segment")


def sig(i, d=date(2026, 5, 1), **kw):
    return Signal(id=i, claim=f"claim {i}", channel="retail", touchpoint="shelf", controlled_by="retailer",
                  source=Source(url=f"https://x.com/{i}", date=d, quote=f"QUOTE-{i}", verified_via="fetched"),
                  confidence="high", **kw)


EXISTING = [Touchpoint(id="tp-1", name="Home Depot shelf display", lifecycle_stage="buy",
                       controlled_by="retailer", status="existing", can_place_code=True,
                       signal_ids=["s1"], rationale="r")]


def idea(name, anchors=("s1",), products=("Flowcodes",), can=True, lens="product_itself", kind="physical"):
    return Idea(name=name, lens=lens, lifecycle_stage="own", controlled_by="brand", channel_kind=kind,
                anchor_signal_ids=list(anchors), flowcode_products=list(products),
                can_place_code=can, rationale=f"why {name}")


def keep_all(*names):
    return Verdicts(items=[Verdict(idea_name=n, keep=True, reason="ok") for n in names])


def fake(per_lens, verdicts=None):
    """per_lens: list of len(LENSES) Ideas responses (one per lens, in LENSES order of consumption)."""
    q = {"Ideas": list(per_lens)}
    if verdicts is not None:
        q["Verdicts"] = [verdicts]
    return FakeLLM(q)


def empty_lenses(first: Ideas):
    return [first] + [Ideas(ideas=[]) for _ in range(len(LENSES) - 1)]


def run(llm, make_deps, signals=None, existing=None, catalog=None, errors=None):
    deps = make_deps(llm)
    deps.catalog = catalog
    state = {"company": CO, "signals": [sig("s1")] if signals is None else signals,
             "touchpoints": EXISTING if existing is None else existing}
    if errors is not None:
        state["errors"] = errors
    return ideate_touchpoints(state, deps)


def test_runs_all_five_lenses(make_deps):
    llm = fake([Ideas(ideas=[]) for _ in range(len(LENSES))])
    run(llm, make_deps)
    ideas_calls = [c for c in llm.calls if c["schema"] == "Ideas"]
    assert len(ideas_calls) == len(LENSES) == 6
    assert all(c["model"] == STRONG_MODEL and c["effort"] == "high" for c in ideas_calls)
    users = " ".join(c["user"] for c in ideas_calls)
    for lens in LENSES:
        assert f"Lens: {lens}" in users


def test_lens_calls_share_one_cached_system_prefix(make_deps):
    llm = fake([Ideas(ideas=[]) for _ in range(len(LENSES))])
    run(llm, make_deps)
    calls = [c for c in llm.calls if c["schema"] == "Ideas"]
    assert len({c["system"] for c in calls}) == 1  # identical system -> one cache prefix for all lenses
    system = calls[0]["system"]
    assert "Lens:" not in system
    assert "SEGMENT-MARKER" in system and "QUOTE-s1" in system and "Flowcodes" in system
    assert '"connections"' in system  # Flowcode terms
    assert all(c["user"].startswith("Lens: ") for c in calls)


def test_idea_without_anchor_dropped_even_if_critic_keeps(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Mower body QR", anchors=["nope"]), idea("Dock QR")])),
               keep_all("Mower body QR", "Dock QR"))
    out = run(llm, make_deps)
    assert [t.name for t in out["touchpoints"][1:]] == ["Dock QR"]
    assert "ideate:dropped:1:no_valid_anchor" in out["errors"]


def test_unknown_anchor_filtered_not_dropped(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Dock QR", anchors=["zzz", "s1"])])), keep_all("Dock QR"))
    new = run(llm, make_deps)["touchpoints"][1:]
    assert new[0].signal_ids == ["s1"]


def test_undated_only_anchor_dropped(make_deps):
    signals = [sig("s1"), sig("s2", d=None, background=True)]
    llm = fake(empty_lenses(Ideas(ideas=[idea("Old", anchors=["s2"]), idea("Mixed", anchors=["s2", "s1"])])),
               keep_all("Old", "Mixed"))
    out = run(llm, make_deps, signals=signals)
    assert [t.name for t in out["touchpoints"][1:]] == ["Mixed"]
    assert "ideate:dropped:1:no_current_anchor" in out["errors"]


def test_unknown_flowcode_product_dropped(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Magic", products=["MagicCode"]),
                                         idea("Real", products=["FlowHub", "smart rules"]),
                                         idea("Part", products=["MagicCode", "Flowcodes"])])),
               keep_all("Magic", "Real", "Part"))
    out = run(llm, make_deps)
    assert [t.name for t in out["touchpoints"][1:]] == ["Real", "Part"]  # unknown filtered, idea kept
    assert "ideate:dropped:1:no_valid_product" in out["errors"]


def test_background_or_conflict_only_anchor_dropped(make_deps):
    signals = [sig("s1"), sig("bg", background=True), sig("cf", conflict=True, conflict_with=["s1"])]
    llm = fake(empty_lenses(Ideas(ideas=[idea("Bg", anchors=["bg"]), idea("Cf", anchors=["cf"]),
                                         idea("Ok", anchors=["bg", "cf", "s1"])])),
               keep_all("Bg", "Cf", "Ok"))
    out = run(llm, make_deps, signals=signals)
    assert [t.name for t in out["touchpoints"][1:]] == ["Ok"]
    assert "ideate:dropped:2:no_current_anchor" in out["errors"]


def test_missing_verdict_kept_and_logged(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Dock QR"), idea("Blade QR"), idea("Bad", anchors=[])])),
               keep_all("Dock QR"))
    out = run(llm, make_deps)
    assert [t.name for t in out["touchpoints"][1:]] == ["Dock QR", "Blade QR"]
    assert "ideate:critic:missing:2" in out["errors"]
    assert "ideate:dropped:1:no_valid_anchor" in out["errors"]


def test_no_missing_log_when_critic_complete(make_deps):
    out = run(fake(empty_lenses(Ideas(ideas=[idea("Dock QR")])), keep_all("Dock QR")), make_deps)
    assert "errors" not in out


def test_products_checked_against_catalog_when_present(make_deps):
    cat = FlowcodeCatalog(built_at=datetime.now(timezone.utc), products=[{"name": "Flowcodes®"}])
    llm = fake(empty_lenses(Ideas(ideas=[idea("A", products=["Flowcodes"]), idea("B", products=["FlowID"])])),
               keep_all("A", "B"))
    out = run(llm, make_deps, catalog=cat)
    assert [t.name for t in out["touchpoints"][1:]] == ["A"]


def test_cannot_place_code_dropped(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Neighbour's lawn", can=False), idea("Dock QR")])),
               keep_all("Neighbour's lawn", "Dock QR"))
    out = run(llm, make_deps)
    assert [t.name for t in out["touchpoints"][1:]] == ["Dock QR"]


def test_critic_reject_dropped(make_deps):
    v = Verdicts(items=[Verdict(idea_name="dock qr", keep=False, reason="generic"),
                        Verdict(idea_name="Blade QR", keep=True, reason="ok")])
    llm = fake(empty_lenses(Ideas(ideas=[idea("Dock QR"), idea("Blade QR")])), v)
    out = run(llm, make_deps)
    assert [t.name for t in out["touchpoints"][1:]] == ["Blade QR"]
    assert "ideate:dropped:1:critic" in out["errors"]
    critic = [c for c in llm.calls if c["schema"] == "Verdicts"][0]
    assert "Dock QR" in critic["user"] and "QUOTE-s1" in critic["user"]


def test_critic_failure_keeps_code_filtered(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Dock QR"), idea("Bad", anchors=[])])))  # no Verdicts queued
    out = run(llm, make_deps)
    assert [t.name for t in out["touchpoints"][1:]] == ["Dock QR"]
    assert any(e.startswith("ideate:critic: ") for e in out["errors"])


def test_duplicate_of_existing_touchpoint_dropped(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("  home depot SHELF display "), idea("Dock QR")])),
               keep_all("  home depot SHELF display ", "Dock QR"))
    out = run(llm, make_deps)
    assert [t.name for t in out["touchpoints"]] == ["Home Depot shelf display", "Dock QR"]
    assert "ideate:dropped:1:existing" in out["errors"]


def test_duplicate_ideas_across_lenses_deduped(make_deps):
    per = [Ideas(ideas=[idea("Dock QR")]), Ideas(ideas=[idea("dock qr", lens="moments")])] + \
          [Ideas(ideas=[]) for _ in range(len(LENSES) - 2)]
    out = run(fake(per, keep_all("Dock QR")), make_deps)
    new = out["touchpoints"][1:]
    assert [t.name.lower() for t in new] == ["dock qr"]  # which lens wins is thread-order dependent
    assert "ideate:dropped:1:duplicate" in out["errors"]


def test_new_touchpoints_status_new(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Mower body QR", lens="wrong"), idea("Dock QR")])),
               keep_all("Mower body QR", "Dock QR"))
    out = run(llm, make_deps)
    assert out["touchpoints"][0] == EXISTING[0]
    new = out["touchpoints"][1:]
    assert [t.status for t in new] == ["new", "new"]
    assert [t.id for t in new] == ["new-1", "new-2"]
    assert all(t.can_place_code for t in new)
    lens = [c for c in llm.calls if c["schema"] == "Ideas"][0]["user"].split("Lens: ")[1].split("\n")[0]
    assert new[0].rationale == f"why Mower body QR (lens: {lens})"


def test_one_lens_failing_others_continue(make_deps):
    llm = fake([Ideas(ideas=[idea("Dock QR")])] + [Ideas(ideas=[]) for _ in range(len(LENSES) - 2)], keep_all("Dock QR"))
    out = run(llm, make_deps, errors=["old"])
    assert [t.name for t in out["touchpoints"][1:]] == ["Dock QR"]
    assert out["errors"][0] == "old"
    assert len([e for e in out["errors"] if e.startswith("ideate:") and "dropped" not in e]) == 1


def test_analogy_lens_gets_cases_or_proof(make_deps):
    llm = fake([Ideas(ideas=[]) for _ in range(len(LENSES))])
    run(llm, make_deps)
    analogy = [c for c in llm.calls if "Lens: analogy" in c["user"]][0]
    assert "Lunchables" in analogy["user"]  # Proof lines from docs/flowcode.md
    cat = FlowcodeCatalog(built_at=datetime.now(timezone.utc), products=[{"name": "Flowcodes®"}],
                          cases=[Case(brand="CASE-BRAND", industry="Retail & CPG", results=["+9%"])])
    llm = fake([Ideas(ideas=[]) for _ in range(len(LENSES))])
    run(llm, make_deps, catalog=cat)
    analogy = [c for c in llm.calls if "Lens: analogy" in c["user"]][0]
    assert "CASE-BRAND" in analogy["user"]
    other = [c for c in llm.calls if "Lens: moments" in c["user"]][0]
    assert "CASE-BRAND" not in other["user"]


def test_prompt_grounding(make_deps):
    llm = fake([Ideas(ideas=[]) for _ in range(len(LENSES))])
    run(llm, make_deps)
    u = llm.calls[0]["system"]
    assert "s1 | 2026-05-01 | claim s1 | QUOTE-s1 | https://x.com/s1" in u
    assert "Home Depot shelf display" in u and "SEGMENT-MARKER" in u and "Navimow" in u


def test_no_signals_or_no_touchpoints_skips_model(make_deps):
    llm = FakeLLM()
    assert run(llm, make_deps, signals=[]) == {"touchpoints": EXISTING}
    assert run(llm, make_deps, existing=[]) == {"touchpoints": []}
    assert llm.calls == []


def test_touchpoint_checklist_lens_lists_flowcode_case_touchpoints(make_deps):
    from flowscout.catalog.knowledge import CaseUsage
    assert "flowcode_touchpoint_checklist" in LENSES
    u = CaseUsage(touchpoint="seat tag", channel_kind="physical", flowcode_products=["Flowcodes®"], quote="q")
    cat = FlowcodeCatalog(built_at=datetime.now(timezone.utc),
                          cases=[Case(brand="Milwaukee Bucks", industry="Sports & Ent", usage=[u])])
    llm = fake([Ideas(ideas=[]) for _ in range(len(LENSES))])
    run(llm, make_deps, catalog=cat)
    lens = [c for c in llm.calls if "Lens: flowcode_touchpoint_checklist" in c["user"]][0]
    assert "- seat tag (physical; Milwaukee Bucks)" in lens["user"]
    assert "equivalent" in lens["user"] and "signal" in lens["user"]


def test_new_touchpoint_keeps_idea_channel_kind(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Owner email series", kind="digital", products=["FlowURLs"]),
                                         idea("Dock QR")])), keep_all("Owner email series", "Dock QR"))
    new = {t.name: t for t in run(llm, make_deps)["touchpoints"][1:]}
    assert new["Owner email series"].channel_kind == "digital"
    assert new["Dock QR"].channel_kind == "physical"


def test_system_prefix_carries_flowcode_knowledge(make_deps):
    llm = fake([Ideas(ideas=[]) for _ in range(len(LENSES))])
    run(llm, make_deps)
    system = [c for c in llm.calls if c["schema"] == "Ideas"][0]["system"]
    assert "Flowcode product profiles" in system and "Channel" in system
    assert "FlowURLs™" in system and "ShopperHub" in system
    assert "channel_kind" in system


def test_ideate_maps_product_synonyms(make_deps):
    llm = fake(empty_lenses(Ideas(ideas=[idea("Event Flowpage", products=["Flowpage", "Flowtag"])])),
               keep_all("Event Flowpage"))
    out = run(llm, make_deps)
    assert [t.name for t in out["touchpoints"][1:]] == ["Event Flowpage"]
