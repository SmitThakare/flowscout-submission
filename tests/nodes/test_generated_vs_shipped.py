"""Generated vs shipped: a run keeps the ideas as journeys_and_match wrote them (before the skeptic and the ground
filter) and the two filters' counts, so evals can compare the faithfulness of what was generated with what shipped."""
from datetime import datetime, timezone

from flowscout import service
from flowscout.models import CompanyRun, RunMeta
from flowscout.nodes import skeptic as sk
from tests.nodes.test_skeptic import TODAY, cove_llm, state_with
from tests.test_render import make_run


def test_skeptic_keeps_a_copy_of_the_ideas_as_generated(make_deps):
    st = state_with([("Navimow launched the X5 at CES 2027.", ["a"])])
    original = st["opportunities"][0].whats_happening_cited[0].sentence
    llm = cove_llm([sk.Revision(sentence_index=0, reasoning="overstated", verdict="revise",
                                revised="Navimow plans to exhibit at CES 2027.")])
    out = sk.skeptic(st, make_deps(llm), today=TODAY)
    assert out["generated_opportunities"][0].whats_happening_cited[0].sentence == original
    assert out["opportunities"][0].whats_happening_cited[0].sentence != original


def test_run_from_state_saves_generated_ideas_and_filter_counts():
    base = make_run(2)
    meta = RunMeta(run_id="r", company="Navimow", segment="s", run_at=datetime(2026, 11, 26, tzinfo=timezone.utc))
    state = {"opportunities": base.opportunities[:1], "generated_opportunities": base.opportunities,
             "skeptic_stats": {"sentences": 4, "dropped": 1}, "ground_stats": {"ideas_dropped": 1}}
    run = service.run_from_state(meta, base.company, state)
    assert [o.id for o in run.generated_opportunities] == [o.id for o in base.opportunities]
    assert [o.id for o in run.opportunities] == [base.opportunities[0].id]
    assert run.filter_stats == {"skeptic": {"sentences": 4, "dropped": 1}, "ground": {"ideas_dropped": 1}}


def test_runs_saved_before_this_still_load():
    data = make_run(1).model_dump(mode="json")
    data.pop("generated_opportunities", None)
    data.pop("filter_stats", None)
    run = CompanyRun.model_validate(data)
    assert run.generated_opportunities == [] and run.filter_stats == {}
