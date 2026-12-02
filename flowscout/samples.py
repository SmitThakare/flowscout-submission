"""Shareable samples: a saved run written as .json and .md with every email address and phone number replaced, source
quotes included (a dealer page may print a shop email). Everything else is the run as saved."""
import json
import re
from pathlib import Path

from flowscout.models import CompanyRun
from flowscout.render.markdown import render_markdown

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<![\w.])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)|\d{2,4})[ .-]\d{3,4}[ .-]?\d{3,4}(?!\w|\.\d)")


_INTL = re.compile(r"(?<![\w.])\+\d{1,3}(?:[ .-]?\(?\d{1,4}\)?){3,8}(?!\w|\.\d)")  # +49 9 11 86 06 88 60


def redact(text: str) -> str:
    text = _EMAIL.sub("[email removed]", text)
    return _PHONE.sub("[phone removed]", _INTL.sub("[phone removed]", text))


def _walk(x):
    if isinstance(x, str):
        return redact(x)
    if isinstance(x, list):
        return [_walk(v) for v in x]
    if isinstance(x, dict):
        return {k: (v if k in ("url", "source_url", "run_id", "date", "run_at") else _walk(v)) for k, v in x.items()}
    return x


def write_sample(run: CompanyRun, out_dir: Path, name: str) -> tuple[Path, Path]:
    clean = CompanyRun.model_validate(_walk(json.loads(run.model_dump_json())))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    j, md = out_dir / f"{name}.json", out_dir / f"{name}.md"
    j.write_text(clean.model_dump_json(indent=2), encoding="utf-8")
    md.write_text(render_markdown(clean), encoding="utf-8")
    return j, md
