"""Reviewer finding, Dec 1: the shipping gate must run inside live research, before rank, emails and publication.

A full run_company with a fake model whose judge rejects one claim: that claim must not reach the saved plan, the
Markdown brief, the email writer's prompt, the Slack summary or the plan page (except folded under "Unverified (not
counted)"); an idea left with no supported claim is dropped; a judge error fails closed."""
from fastapi.testclient import TestClient

from flowscout import service
from flowscout.evals import labels as lb
from flowscout.evals.verify import ClaimVerdict
from flowscout.models import CitedSentence
from flowscout.nodes.journeys import Draft
from flowscout.render.markdown import render_markdown
from flowscout.slack.bot import summary_blocks
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_graph import make_deps, scripted_llm  # noqa: F401 - make_deps is a fixture

GOOD = "X3 launches at Home Depot."
BAD = "Navimow is printing a QR code on the box of every mower sold at Lowe's."


class JudgingLLM(FakeLLM):
    """The scripted run, plus a judge that rejects any claim containing a `reject` phrase (or raises on `boom`)."""

    def __init__(self, base: FakeLLM, reject: tuple[str, ...] = (), boom: tuple[str, ...] = ()):
        super().__init__(budget=base.budget)
        self.parse_responses, self.search_responses = base.parse_responses, base.search_responses
        self.reject, self.boom = reject, boom

    def parse(self, *, model, system, user, schema, effort="medium"):
        if schema is not ClaimVerdict:
            return super().parse(model=model, system=system, user=user, schema=schema, effort=effort)
        self.calls.append({"kind": "parse", "schema": "ClaimVerdict", "user": user})
        claim = user.split("Claim: ", 1)[1].split("\n", 1)[0]
        if any(b in claim for b in self.boom):
            raise RuntimeError("judge unavailable")
        ok = not any(r in claim for r in self.reject)
        return ClaimVerdict(reasoning="page says so" if ok else "page does not say this", relevant=True,
                            supported=ok, overstated=False)


def two_claim_llm(**judge) -> JudgingLLM:
    base = scripted_llm()
    opp = base.parse_responses["Draft"][0].opportunities[0]
    two = opp.model_copy(update={"whats_happening_sentences": [
        CitedSentence(sentence=GOOD, signal_ids=["retail-0"]), CitedSentence(sentence=BAD, signal_ids=["retail-0"])]})
    base.parse_responses["Draft"] = [Draft(opportunities=[two])]
    return JudgingLLM(base, **judge)


def _page(deps, run) -> str:
    with TestClient(create_app(deps)) as c:
        return c.get(f"/runs/{run.meta.run_id}").text


def _outside_unverified_fold(html: str) -> str:
    """The page with every "Unverified (not counted)" fold cut out."""
    out, rest = [], html
    while "Unverified (not counted)" in rest:
        head, _, tail = rest.partition("Unverified (not counted)")
        out.append(head.rsplit("<details", 1)[0])
        rest = tail.split("</details>", 1)[1] if "</details>" in tail else ""
    return "".join(out) + rest


def test_unsupported_claim_never_reaches_the_final_output(make_deps):
    llm = two_claim_llm(reject=(BAD,))
    deps = make_deps(llm)
    run = service.run_company("Navimow", deps)

    [idea] = run.opportunities
    assert GOOD in idea.whats_happening and BAD not in idea.whats_happening
    assert [c.sentence for c in idea.whats_happening_cited] == [GOOD]
    assert [c.sentence for c in idea.unverified_cited] == [BAD]  # kept for audit, never counted
    assert BAD not in render_markdown(run)
    assert BAD not in summary_blocks(run)[0] and BAD not in str(summary_blocks(run)[1])
    email_prompts = [c["user"] for c in llm.calls if c.get("schema") == "RepKitSet"]
    assert email_prompts and all(BAD not in p for p in email_prompts)
    assert BAD not in _outside_unverified_fold(_page(deps, run))
    # the judge ran before rank: the score counts only the shipped claim
    assert run.filter_stats["gate"]["claims"] == 2 and run.filter_stats["gate"]["moved"] == 1
    # verdicts are stored under the real run id, so the eval and a later re-gate read the same decisions
    saved = lb.verdicts(deps.conn, "sonnet-support")
    assert saved[lb.claim_key(run.meta.run_id, idea.id, BAD, "https://news.example/navimow-x3")] is False
    assert saved[lb.claim_key(run.meta.run_id, idea.id, GOOD, "https://news.example/navimow-x3")] is True


def test_idea_with_no_supported_claim_is_dropped_before_ranking_and_emails(make_deps):
    llm = two_claim_llm(reject=(GOOD, BAD))
    deps = make_deps(llm)
    run = service.run_company("Navimow", deps)

    assert run.opportunities == [] and run.rep_kits == []
    assert run.filter_stats["gate"]["no_support"]
    md = render_markdown(run)
    assert BAD not in md and GOOD not in md and "X3 shelf quiz" not in md
    assert not [c for c in llm.calls if c.get("schema") == "RepKitSet" and "X3 shelf quiz" in c["user"]]


def test_judge_error_fails_closed(make_deps):
    run = service.run_company("Navimow", make_deps(two_claim_llm(boom=(BAD,))))
    [idea] = run.opportunities
    assert BAD not in idea.whats_happening and GOOD in idea.whats_happening


def test_gate_runs_after_ground_and_before_rank(make_deps):
    seen = []
    service.run_company("Navimow", make_deps(two_claim_llm()), on_step=lambda name, _: seen.append(name))
    assert seen.index("ground") < seen.index("verify_gate") < seen.index("rank") < seen.index("rep_kit")


def test_live_page_reports_the_gate_step():
    from flowscout import jobs

    assert ("verify_gate", "Judging every claim against its page (shipping gate)") in jobs.STEPS
    line = jobs.step_detail("verify_gate", {"gate_stats": {"claims": 12, "moved": 3, "no_support": ["o1"]}})
    assert line == "12 claims judged: 9 shipped, 3 held back, 1 idea dropped"
