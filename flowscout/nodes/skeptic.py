"""skeptic (item 4): Chain-of-Verification over each idea's "What's happening", then calibration rules.

Dhuliawala et al., "Chain-of-Verification Reduces Hallucination in Large Language Models" (arXiv 2309.11495, 2023):
the model "first (i) drafts an initial response; then (ii) plans verification questions to fact-check its draft",
answers them independently, and generates a verified response; CoVe "decreases hallucinations" across tasks.

Here the draft is journeys_and_match's cited sentences. (ii) Haiku plans verification questions per sentence; (iii) a
second call answers them from the cited evidence alone, never seeing the draft (CoVe's "factored" variant, so the
draft's errors can't leak into the answers); (iv) a third call keeps, revises or drops each sentence. An idea never
loses its last sentence. Calibration rules (code): a sentence backed only by search snippets says where it comes from
("According to techradar.com, ..."); a past event written as upcoming, or a FlowID number not labelled as an estimate,
is flagged to the revision step. Any failure leaves the ideas exactly as journeys_and_match wrote them.
"""
import re
from datetime import date
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel

from flowscout.config import CHEAP_MODEL
from flowscout.models import CitedSentence

_FORWARD = re.compile(r"\b(will|upcoming|is set to|are set to|is scheduled|scheduled to|plans? to|next)\b", re.I)
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]
_MONTH_YEAR = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{4})\b", re.I)
_YEAR = re.compile(r"(?<![\d$€£])(20\d{2})(?!\d)")
_FLOWIDS = re.compile(r"\d[\d,.]*\s*(k\s*)?FlowIDs?", re.I)


class Questions(BaseModel):
    sentence_index: int
    questions: list[str]


class VerificationPlan(BaseModel):
    items: list[Questions]


class Answer(BaseModel):
    question: str
    answer: str
    evidence_says: Literal["yes", "no", "partly", "not stated"]


class VerificationAnswers(BaseModel):
    answers: list[Answer]


class Revision(BaseModel):
    sentence_index: int
    reasoning: str
    verdict: Literal["keep", "revise", "drop"]
    revised: str = ""


class Revisions(BaseModel):
    items: list[Revision]


PLAN_SYSTEM = ("You fact-check a sales brief. For each numbered sentence, write 1-3 short verification questions that "
               "would expose an overstatement: did it happen or is it planned, when, which product, which number, "
               "which company. Questions must be answerable from source documents.")
ANSWER_SYSTEM = ("Answer each question using ONLY the evidence given. Say 'not stated' when the evidence does not say. "
                 "Do not guess.")
REVISE_SYSTEM = ("You verify a draft against question-and-answer checks done on its sources. For each numbered sentence "
                 "reason first, then: keep (fully supported), revise (rewrite it to say exactly what the evidence "
                 "says: planned not launched, past not upcoming, estimates labelled as estimates), or drop "
                 "(nothing in the evidence supports it). Revisions keep the sentence short and factual.")


def past_as_upcoming(sentence: str, today: date) -> bool:
    """Forward-looking words about a date that has already passed ("will exhibit at CES in January 2026")."""
    if not _FORWARD.search(sentence):
        return False
    for month, year in _MONTH_YEAR.findall(sentence):
        if (int(year), _MONTHS.index(month.lower()) + 1) < (today.year, today.month):
            return True
    return any(int(y) < today.year for y in _YEAR.findall(sentence))


def unlabelled_estimate(sentence: str) -> bool:
    return bool(_FLOWIDS.search(sentence)) and "estimat" not in sentence.lower()


def _host(url: str) -> str:
    return (urlparse(url).hostname or url).removeprefix("www.")


def _attributed(sentence: str, host: str, company: str) -> str:
    if sentence.lower().startswith("according to"):
        return sentence
    first = sentence.split(" ", 1)[0]
    keep_case = first.startswith(company.split()[0]) or first.isupper() or any(ch.isdigit() for ch in first)
    body = sentence if keep_case else sentence[:1].lower() + sentence[1:]
    return f"According to {host}, {body}"


def _evidence(signal_ids: list[str], by_id: dict) -> str:
    lines = []
    for sid in dict.fromkeys(signal_ids):
        s = by_id.get(sid)
        if s:
            text = s.source.excerpt or s.source.quote
            lines.append(f"[{sid}] {s.claim} | {text} | {s.source.url}")
    return "\n".join(lines) or "(no evidence)"


def _verify_opportunity(o, company, by_id, deps, today, stats):
    cited = list(o.whats_happening_cited)
    numbered = "\n".join(f"{i}. {c.sentence}" for i, c in enumerate(cited))
    flags = {i: [f for f, hit in (("past event written as upcoming", past_as_upcoming(c.sentence, today)),
                                  ("FlowID number not labelled as an estimate", unlabelled_estimate(c.sentence)))
                 if hit] for i, c in enumerate(cited)}
    stats["flagged"] += sum(1 for f in flags.values() if f)
    plan = deps.llm.parse(model=CHEAP_MODEL, schema=VerificationPlan, system=PLAN_SYSTEM,
                          user=f"Company: {company.name}\nToday: {today}\nSentences:\n{numbered}")
    questions = [q for item in plan.items for q in item.questions]
    all_ids = [sid for c in cited for sid in c.signal_ids] + list(o.signal_ids)
    answers = deps.llm.parse(model=CHEAP_MODEL, schema=VerificationAnswers, system=ANSWER_SYSTEM,
                             user="Questions:\n" + "\n".join(f"- {q}" for q in questions)
                                  + f"\n\nToday: {today}\nEvidence:\n{_evidence(all_ids, by_id)}")
    qa = "\n".join(f"Q: {a.question}\nA: {a.answer} ({a.evidence_says})" for a in answers.answers)
    flag_text = "\n".join(f"{i}: {', '.join(f)}" for i, f in flags.items() if f) or "none"
    revs = deps.llm.parse(model=CHEAP_MODEL, schema=Revisions, system=REVISE_SYSTEM,
                          user=f"Today: {today}\nDraft sentences:\n{numbered}\n\nChecks:\n{qa}\n\nRule flags:\n{flag_text}")
    by_index = {r.sentence_index: r for r in revs.items}
    out: list[CitedSentence] = []
    for i, c in enumerate(cited):
        r = by_index.get(i)
        if r and r.verdict == "drop" and len(cited) - stats["_dropped_here"] > 1:
            stats["_dropped_here"] += 1
            stats["dropped"] += 1
            continue
        text = c.sentence
        if r and r.verdict == "revise" and r.revised.strip():
            text = r.revised.strip()
            stats["revised"] += 1
        out.append(CitedSentence(sentence=text, signal_ids=c.signal_ids))
    return out


def skeptic(state, deps, today: date | None = None) -> dict:
    today = today or date.today()
    company = state.get("company")
    opps = list(state.get("opportunities") or [])
    errors = list(state.get("errors") or [])
    by_id = {s.id: s for s in state.get("signals") or []}
    stats = {"sentences": 0, "revised": 0, "dropped": 0, "hedged": 0, "flagged": 0}
    result = []
    from flowscout.config import CHEAP_SKEPTIC_TOP, profile
    checked = ({o.id for o in sorted(opps, key=lambda o: -o.fit_score)[:CHEAP_SKEPTIC_TOP]}
               if profile() == "cheap" else {o.id for o in opps})  # cheap: the top ideas by fit only
    for o in opps:
        if not o.whats_happening_cited or company is None or o.id not in checked:
            result.append(o)
            continue
        stats["sentences"] += len(o.whats_happening_cited)
        stats["_dropped_here"] = 0
        try:
            cited = _verify_opportunity(o, company, by_id, deps, today, stats)
        except Exception as exc:  # noqa: BLE001 - a failed check never loses an idea
            errors.append(f"skeptic:{o.id}: {exc}")
            cited = list(o.whats_happening_cited)
        hedged = []
        for c in cited:  # calibration: a snippet-only sentence says which site it comes from
            srcs = [by_id[sid].source for sid in c.signal_ids if sid in by_id]
            if srcs and all(s.verified_via == "search_citation" for s in srcs):
                new = _attributed(c.sentence, _host(srcs[0].url), company.name)
                stats["hedged"] += new != c.sentence
                c = CitedSentence(sentence=new, signal_ids=c.signal_ids)
            hedged.append(c)
        result.append(o.model_copy(update={"whats_happening_cited": hedged,
                                           "whats_happening": " ".join(c.sentence for c in hedged)}))
    stats.pop("_dropped_here", None)
    return {"opportunities": result, "generated_opportunities": [o.model_copy(deep=True) for o in opps],
            "skeptic_stats": stats, "errors": errors}
