"""Binary report rubric (item 6): 20 yes/no checks in DeepResearch Bench II's three dimensions (arXiv 2601.08536).
The checks live in docs/evals/rubric.md; the judge (Sonnet) reasons before each yes/no; missing answers fail."""
import re
from datetime import date

from pydantic import BaseModel

from flowscout.config import JUDGE_MODEL, ROOT_DIR
from flowscout.models import CompanyRun
from flowscout.render.markdown import render_markdown

RUBRIC_PATH = ROOT_DIR / "docs" / "evals" / "rubric.md"
_LINE = re.compile(r"^- \[(\w+)\] (\w+): (.+)$", re.M)

SYSTEM = ("You audit a sales account plan against a checklist. For every check, write one or two sentences of "
          "reasoning that point at what the brief does or does not show, then pass (true) or fail (false). Judge only "
          "from the brief. A check the brief doesn't clearly satisfy fails.")


class RubricItemResult(BaseModel):
    id: str
    reasoning: str
    passed: bool


class RubricResult(BaseModel):
    items: list[RubricItemResult]


def load_rubric(path=RUBRIC_PATH) -> list[tuple[str, str, str]]:
    return _LINE.findall(path.read_text(encoding="utf-8"))


def rubric_eval(run: CompanyRun, llm, today: date | None = None) -> dict:
    items = load_rubric()
    checklist = "\n".join(f"{i}: {text}" for _, i, text in items)
    res = llm.parse(model=JUDGE_MODEL, system=SYSTEM, schema=RubricResult,
                    user=f"Checklist:\n{checklist}\n\nAccount plan:\n{render_markdown(run, today=today)}")
    got = {r.id: r for r in res.items}
    by_group: dict[str, dict] = {}
    failures = []
    for group, i, text in items:
        g = by_group.setdefault(group, {"passed": 0, "total": 0})
        g["total"] += 1
        r = got.get(i)
        if r and r.passed:
            g["passed"] += 1
        else:
            failures.append({"id": i, "check": text, "reasoning": r.reasoning if r else "no answer from the judge"})
    for g in by_group.values():
        g["rate"] = g["passed"] / g["total"]
    passed = sum(g["passed"] for g in by_group.values())
    return {"by_group": by_group, "passed": passed, "total": len(items), "rate": passed / len(items),
            "failures": failures}
