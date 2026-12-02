"""Item 4: a CoVe-style skeptic (arXiv 2309.11495) after journeys_and_match, plus calibration rules."""
from datetime import date

from flowscout.models import CitedSentence, Signal, Source
from flowscout.nodes import skeptic as sk
from tests.fakes import FakeLLM
from tests.test_render import make_run

TODAY = date(2026, 11, 26)


def sig(sid, tier, url="https://news.example/a", excerpt=""):
    return Signal(id=sid, claim=f"claim {sid}", channel="press", touchpoint="t", controlled_by="brand",
                  confidence="high", source=Source(url=url, date=date(2026, 10, 1), quote=f"quote {sid}",
                                                   verified_via=tier, excerpt=excerpt))


def state_with(sentences):
    run = make_run(1)
    o = run.opportunities[0]
    o.whats_happening_cited = [CitedSentence(sentence=s, signal_ids=ids) for s, ids in sentences]
    o.whats_happening = " ".join(s for s, _ in sentences)
    signals = [sig("a", "fetched", excerpt="Navimow will exhibit at CES 2027 in January."),
               sig("b", "search_citation", url="https://www.techradar.com/x")]
    return {"company": run.company, "opportunities": [o], "signals": signals, "errors": []}


def cove_llm(revisions):
    return FakeLLM(parse_responses={
        "VerificationPlan": [sk.VerificationPlan(items=[sk.Questions(sentence_index=i, questions=["Q?"])
                                                        for i in range(len(revisions))])],
        "VerificationAnswers": [sk.VerificationAnswers(answers=[sk.Answer(question="Q?", answer="A.",
                                                                          evidence_says="partly")])],
        "Revisions": [sk.Revisions(items=revisions)]})


def test_cove_revises_overstated_sentences_and_answers_without_seeing_the_draft(make_deps):
    st = state_with([("Navimow launched the X5 at CES 2027.", ["a"]), ("Dealers stock the X3.", ["a"])])
    llm = cove_llm([sk.Revision(sentence_index=0, reasoning="the page says it will exhibit, not launched",
                                verdict="revise", revised="Navimow plans to exhibit at CES 2027."),
                    sk.Revision(sentence_index=1, reasoning="fine", verdict="keep", revised="")])
    out = sk.skeptic(st, make_deps(llm), today=TODAY)
    o = out["opportunities"][0]
    assert [c.sentence for c in o.whats_happening_cited] == ["Navimow plans to exhibit at CES 2027.",
                                                             "Dealers stock the X3."]
    assert o.whats_happening == "Navimow plans to exhibit at CES 2027. Dealers stock the X3."
    answer_call = next(c for c in llm.calls if c["schema"] == "VerificationAnswers")
    assert "launched the X5" not in answer_call["user"]  # factored: the evidence alone, never the draft
    assert "will exhibit at CES 2027" in answer_call["user"]  # it reads the page excerpt
    assert out["skeptic_stats"] == {"sentences": 2, "revised": 1, "dropped": 0, "hedged": 0, "flagged": 0}


def test_an_idea_never_loses_its_last_sentence(make_deps):
    st = state_with([("Navimow is the world's leading brand.", ["a"])])
    llm = cove_llm([sk.Revision(sentence_index=0, reasoning="unsupported", verdict="drop", revised="")])
    o = sk.skeptic(st, make_deps(llm), today=TODAY)["opportunities"][0]
    assert len(o.whats_happening_cited) == 1  # kept: dropping it would leave the idea with no evidence line


def test_snippet_only_sentences_are_attributed_to_their_site(make_deps):
    st = state_with([("Reviewers praise the X3 mapping.", ["b"])])
    llm = cove_llm([sk.Revision(sentence_index=0, reasoning="ok", verdict="keep", revised="")])
    o = sk.skeptic(st, make_deps(llm), today=TODAY)["opportunities"][0]
    assert o.whats_happening_cited[0].sentence == "According to techradar.com, reviewers praise the X3 mapping."


def test_calibration_rules():
    assert sk.past_as_upcoming("Navimow will exhibit at CES in January 2026.", TODAY)
    assert sk.past_as_upcoming("The upcoming IFA 2025 booth.", TODAY)
    assert not sk.past_as_upcoming("Navimow exhibited at CES in January 2026.", TODAY)
    assert not sk.past_as_upcoming("Navimow will exhibit at CES 2027.", TODAY)
    assert sk.unlabelled_estimate("This reaches 2,000 FlowIDs a month.")
    assert not sk.unlabelled_estimate("This reaches an estimated 2,000 FlowIDs a month (model estimate).")


def test_a_failing_model_call_leaves_the_ideas_unchanged(make_deps):
    st = state_with([("Dealers stock the X3.", ["a"])])
    out = sk.skeptic(st, make_deps(FakeLLM()), today=TODAY)  # nothing queued: every call raises
    assert out["opportunities"][0].whats_happening_cited[0].sentence == "Dealers stock the X3."
    assert any("skeptic" in e for e in out["errors"])
