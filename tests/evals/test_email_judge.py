"""C: email judge (Sonnet, reasoning first, 1-5) on personalization, specificity, all claims sourced, clarity, clear
ask and length; a deliberately generic email must score <= 2 (the canary)."""
from flowscout.config import JUDGE_MODEL
from flowscout.evals.emails import EMAIL_DIMENSIONS, EmailScore, email_canary, email_eval
from flowscout.models import EmailVariant, Objection, RepKit
from tests.fakes import FakeLLM
from tests.test_render import make_run


def score(v, reasoning="r"):
    return EmailScore(reasoning=reasoning, **{d: v for d in EMAIL_DIMENSIONS})


def kit_run():
    run = make_run(3)
    o = sorted(run.opportunities, key=lambda o: o.rank)[0]
    emails = [EmailVariant(audience="economic_buyer", to_name="Jane Doe", subject="s1", body="Hi Jane, " + "w " * 30),
              EmailVariant(audience="champion", subject="s2", body="Hello, " + "w " * 150)]
    run.rep_kits = [RepKit(opportunity_id=o.id, email_subject="s1", email_body=emails[0].body, talk_track=["a"] * 3,
                           objections=[Objection(objection="o", answer="a")] * 2, pilot="p", emails=emails,
                           source="template")]
    return run


def test_every_email_is_judged_with_its_sources_and_means_reported():
    llm = FakeLLM(parse_responses={"EmailScore": [score(4), score(2)]})
    rep = email_eval(kit_run(), llm)
    assert len(llm.calls) == 2 and all(c["model"] == JUDGE_MODEL for c in llm.calls)
    assert "Source quotes" in llm.calls[0]["user"] and "Hi Jane" in llm.calls[0]["user"]
    assert rep["means"]["personalization"] == 3.0 and rep["emails"] == 2
    assert rep["over_120_words"] == 0.5  # the champion email is 150 words
    assert rep["template_share"] == 1.0
    assert EmailScore.model_fields and list(EmailScore.model_fields)[0] == "reasoning"  # reasoning before scores


def test_the_generic_canary_passes_only_at_2_or_less():
    assert email_canary(FakeLLM(parse_responses={"EmailScore": [score(2)]}))["passes"]
    assert not email_canary(FakeLLM(parse_responses={"EmailScore": [score(3)]}))["passes"]


def test_full_eval_reports_email_scores(tmp_path):
    from flowscout.evals.full import full_eval, render_report
    from tests.evals.test_claims import TODAY, cache_with_pages

    llm = FakeLLM(parse_responses={"EmailScore": [score(5), score(3)]})
    res = full_eval({"after": [kit_run()]}, cache_with_pages(tmp_path), llm=llm, verifier=None, conn=None,
                    today=TODAY, parts={"emails"})
    m = res["groups"]["after"]["metrics"]
    assert m["email_personalization"]["mean"] == 4.0 and m["email_over_120_words"]["mean"] == 0.5
    assert "## 10. Emails" in render_report(res)


def test_stage_b_rules_are_in_the_judge_and_counted_in_code():
    from flowscout.evals.emails import SYSTEM
    for rule in ("owner", "question", "one metric", "generic meeting ask", "precedent"):
        assert rule in SYSTEM, rule
    run = kit_run()
    k = run.rep_kits[0]
    k.emails = [EmailVariant(audience="owner", to_name="Jane Doe", subject="s",
                             body="Hi Jane, no publication date (Sep 1, 2026). Worth a 20-minute call?"),
                EmailVariant(audience="owner", subject="s", body="Hello, a pilot. Would you pilot it on one placement?")]
    rep = email_eval(run)
    assert rep["generic_ask_share"] == 0.5 and rep["contradictory_date_share"] == 0.5
    assert rep["no_question_share"] == 0.0
