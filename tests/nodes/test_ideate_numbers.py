"""A5: a new touchpoint idea may only use numbers (years, regulation IDs, prices, percents) its own cited signals
state. Same filter as before rank, but stricter: a number in another, uncited source doesn't count."""
from datetime import date

from flowscout.models import Signal, Source, Touchpoint
from flowscout.nodes.ground import ground_new_touchpoints


def sig(sid, quote):
    return Signal(id=sid, claim=f"claim {sid}", channel="press", touchpoint="t", controlled_by="brand",
                  confidence="high", source=Source(url=f"https://n.example/{sid}", date=date(2026, 10, 1), quote=quote))


def tp(name, rationale, ids, status="new"):
    return Touchpoint(id=name, name=name, lifecycle_stage="own", controlled_by="brand", status=status,
                      can_place_code=True, signal_ids=ids, rationale=rationale)


SIGNALS = [sig("a", "The H2 sells in 18 EU countries."), sig("b", "The EU battery rule applies from 2027.")]


def test_sentences_with_numbers_from_uncited_sources_are_removed():
    t = tp("Battery compartment code", "H2 is sold in 18 EU countries. The rule starts in 2027.", ["a"])
    [out], stats = ground_new_touchpoints([t], SIGNALS)
    assert out.rationale == "H2 is sold in 18 EU countries."  # 2027 is only in signal b, which it doesn't cite
    assert stats == {"rationale_sentences_removed": 1, "ideas_dropped": 0}


def test_an_idea_named_with_an_unsourced_number_is_dropped():
    t = tp("GS1 Sunrise 2027 code on blade packs", "Blade packs are reordered.", ["a"])
    kept, stats = ground_new_touchpoints([t], SIGNALS)
    assert kept == [] and stats["ideas_dropped"] == 1


def test_existing_touchpoints_and_sourced_ideas_are_untouched():
    existing = tp("Box insert", "Sold in 2025 and 2027.", [], status="existing")
    ok = tp("EU battery label code", "The rule applies from 2027.", ["b"])
    kept, stats = ground_new_touchpoints([existing, ok], SIGNALS)
    assert kept == [existing, ok] and stats == {"rationale_sentences_removed": 0, "ideas_dropped": 0}


def test_ideate_node_applies_the_filter(make_deps):
    from tests.nodes.test_ideate import empty_lenses, fake, idea, keep_all, run
    from flowscout.nodes.ideate import Ideas

    bad, good = idea("GS1 Sunrise 2027 blade pack"), idea("Blade pack reorder code")
    out = run(fake(empty_lenses(Ideas(ideas=[bad, good])), keep_all(bad.name, good.name)), make_deps)
    names = [t.name for t in out["touchpoints"] if t.status == "new"]
    assert names == ["Blade pack reorder code"]  # 2027 is in no cited signal
    assert any(e.startswith("ideate:unsourced_number:") for e in out["errors"])
