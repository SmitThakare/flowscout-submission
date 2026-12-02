"""Cheap profile (FLOWSCOUT_PROFILE=cheap): excerpts only where claims are written (journeys, ~1,000 chars), and
the CoVe skeptic only on the top 5 ideas. The full profile is unchanged."""
from datetime import date

from flowscout.config import profile
from flowscout.models import CitedSentence, Signal, Source
from flowscout.nodes import skeptic as sk
from flowscout.nodes.touchpoints import _line
from tests.fakes import FakeLLM
from tests.test_render import make_run

EXCERPT = "…" + "word " * 150 + "X3 launches at Home Depot" + " word" * 150 + "…"


def sig():
    return Signal(id="s1", claim="c", channel="retail", touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url="https://n.example/a", date=date(2026, 10, 1), quote="X3 launches at Home Depot",
                                verified_via="fetched", excerpt=EXCERPT))


def test_profile_reads_the_environment(monkeypatch):
    monkeypatch.delenv("FLOWSCOUT_PROFILE", raising=False)
    assert profile() == "full"
    monkeypatch.setenv("FLOWSCOUT_PROFILE", "cheap")
    assert profile() == "cheap"


def test_cheap_profile_keeps_excerpts_only_for_journeys_and_shorter(monkeypatch):
    monkeypatch.setenv("FLOWSCOUT_PROFILE", "cheap")
    assert "[page excerpt]" not in _line(sig())  # touchpoints and ideate: the quote only
    j = _line(sig(), for_claims=True)  # journeys_and_match writes the claims
    assert "[page excerpt]" in j and "X3 launches at Home Depot" in j and len(j) < 1200
    monkeypatch.setenv("FLOWSCOUT_PROFILE", "full")
    assert len(_line(sig())) > 1400


def test_cheap_profile_runs_the_skeptic_on_the_top_five_ideas_only(monkeypatch, make_deps):
    monkeypatch.setenv("FLOWSCOUT_PROFILE", "cheap")
    run = make_run(7)
    for i, o in enumerate(run.opportunities):
        o.fit_score = 30 - i
        o.whats_happening_cited = [CitedSentence(sentence=f"Fact {i}.", signal_ids=["s1"])]
    llm = FakeLLM()  # nothing queued: each checked idea logs an error, unchecked ones don't
    out = sk.skeptic({"company": run.company, "opportunities": run.opportunities, "signals": [sig()], "errors": []},
                     make_deps(llm), today=date(2026, 11, 26))
    assert sum("skeptic:" in e for e in out["errors"]) == 5
