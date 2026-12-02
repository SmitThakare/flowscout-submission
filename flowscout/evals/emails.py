"""Email judge (C). PRACTITIONER PRACTICE, not research: a Sonnet judge, a different family from the Opus writer,
reasons first and then scores each outreach email 1-5 on personalization, specificity, all claims sourced, clarity,
clear ask and length. A deliberately generic email is the canary: it must score <= 2 on personalization and
specificity, or the judge is too lenient to trust. Code also counts emails over 110 words and template fallbacks."""
from pydantic import BaseModel

from flowscout.config import JUDGE_MODEL
from flowscout.models import CompanyRun, EmailVariant

EMAIL_DIMENSIONS = ["personalization", "specificity", "claims_sourced", "clarity", "clear_ask", "length"]
MAX_WORDS = 110

SYSTEM = (
    "You grade one B2B outreach email from Flowcode to a company: a draft to the owner of one idea. Write your "
    "reasoning first, then score each criterion 1 (poor) to 5 (excellent): personalization (written to this owner and "
    "the company's current, dated activity; a mail-merge that fits anyone scores 1), specificity (names this "
    "company's own product, channel, event or placement; generic value claims score 1), claims_sourced (every fact "
    "about the company is backed by the source quotes given, and the Flowcode precedent is real or the email says "
    "there is no direct precedent; any unsupported claim, invented number, contradictory date or internal pricing "
    "scores 1), clarity (plain, short sentences, the gap asked as a question, no hype words), clear_ask (one small "
    "pilot, 1-2 dealers or one placement, with one metric and one start date; a generic meeting ask such as 'a 20-minute call' scores at "
    "most 2; vague asks score 1), length (5 = at most 110 words before any case-study link; 1 = well over). Judge only "
    "from what is given."
)


class EmailScore(BaseModel):
    reasoning: str  # first, so the scores follow from it
    personalization: int
    specificity: int
    claims_sourced: int
    clarity: int
    clear_ask: int
    length: int


GENERIC_EMAIL = ("Subject: Quick question\n\nHi there,\n\nFlowcode helps brands like yours connect offline and online "
                 "experiences with QR codes. Our customers see great results. Would you be open to a call to learn "
                 "how we could help your business grow?\n\nBest,")


def _words(body: str) -> int:
    return len(body.split("Case study:")[0].split())


def email_eval(run: CompanyRun, llm=None, conn=None) -> dict:
    by_opp = {o.id: o for o in run.opportunities}
    by_sig = {s.id: s for s in run.signals}
    from flowscout.nodes.rep_kit import _rule_misses
    scores, over, emails = [], 0, 0
    rules = {"generic_ask": 0, "contradictory_date": 0, "no_question": 0, "no_pilot": 0, "pricing": 0, "no_date": 0, "extra_questions": 0}
    for k in run.rep_kits:
        o = by_opp.get(k.opportunity_id)
        quotes = [f"- {by_sig[i].source.quote} ({by_sig[i].source.url}, {by_sig[i].source.date})"
                  for i in (o.signal_ids if o else []) if i in by_sig] or ["- none"]
        # runs saved before C have one email: judge it as the economic-buyer email, so before/after compare
        variants = k.emails or [EmailVariant(audience="economic_buyer", to_name=k.contact_name,
                                             subject=k.email_subject, body=k.email_body)]
        for e in variants:
            emails += 1
            over += _words(e.body) > MAX_WORDS
            for miss in _rule_misses(e.subject, e.body):  # Stage B rules, counted in code ($0)
                rules[miss] += 1
            to = f"{e.to_name}, {e.to_title}" if e.to_name else f"{e.to_title or 'unknown'} (role only)"
            user = (f"Company: {run.company.name}\nAudience: {e.audience}\nTo: {to}\n"
                    f"Idea: {o.title if o else k.opportunity_id}\n\nSubject: {e.subject}\n\n{e.body}\n\n"
                    "Source quotes:\n" + "\n".join(quotes))
            if llm is None:  # free mode: code counts only
                continue
            try:
                s = llm.parse(model=JUDGE_MODEL, system=SYSTEM, user=user, schema=EmailScore)
            except Exception:  # noqa: BLE001 - a failed grade is skipped, never fatal
                continue
            scores.append((e, s))
            if conn is not None:  # kept for calibration against your 1-5 grades on /evals/label
                from flowscout.evals import labels as lb
                lb.save_verdict(conn, "sonnet-email", run.meta.run_id,
                                lb.email_key(run.meta.run_id, k.opportunity_id, e.audience),
                                round(sum(getattr(s, d) for d in EMAIL_DIMENSIONS) / len(EMAIL_DIMENSIONS)))
    graded = [s for _, s in scores]
    means = {d: (sum(getattr(s, d) for s in graded) / len(graded) if graded else None) for d in EMAIL_DIMENSIONS}
    kits = len(run.rep_kits)
    return {"emails": emails, "graded": len(graded), "means": means,
            **{f"{r}_share": (n / emails if emails else None) for r, n in rules.items()},
            "over_120_words": over / emails if emails else None,
            "template_share": sum(k.source == "template" for k in run.rep_kits) / kits if kits else None,
            "low": [{"subject": e.subject, "why": s.reasoning[:200]} for e, s in scores if s.personalization <= 2][:3]}


def email_canary(llm) -> dict:
    s = llm.parse(model=JUDGE_MODEL, system=SYSTEM, schema=EmailScore,
                  user=f"Company: any\nAudience: economic_buyer\nTo: unknown (role only)\nIdea: none\n\n{GENERIC_EMAIL}"
                       "\n\nSource quotes:\n- none")
    worst = max(s.personalization, s.specificity)
    return {"personalization": s.personalization, "specificity": s.specificity, "passes": 0 < worst <= 2}
