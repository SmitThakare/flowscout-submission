"""Parse the active segment from docs/industries.md into a SegmentConfig."""
import re
from pathlib import Path

from pydantic import BaseModel

from flowscout.config import ROOT_DIR

DEFAULT_PATH = ROOT_DIR / "docs" / "industries.md"

_HEADER = re.compile(r"^## ACTIVE SEGMENT:\s*(.+?)\s*$", re.MULTILINE)
_BULLET = re.compile(r"^- \*\*(.+?):\*\*[ \t]*(.*)$", re.MULTILINE)


class SegmentConfig(BaseModel):
    name: str
    covers: list[str]
    seed_companies: list[str]
    discovery_queries: list[str]
    nearest_flowcode_industries: list[str]
    lead_use_case: str
    pain: str
    signals_to_look_for: list[str]
    # dated future events an idea can hang its "why now" on: {name, date, url, pattern}
    triggers: list[dict] = []
    # queries every plan must include, e.g. promotions/cashback/UGC and dealer/O2O pickup: {channel, query}
    must_cover: list[dict] = []
    # curated official rules/events with source URL, date and quote (flowscout/triggers.py); applied per company
    segment_triggers: list = []
    raw_markdown: str


def parse_segment_triggers(value: str) -> list:
    from flowscout.triggers import parse_segment_triggers as parse

    return parse(value)


def _split(value: str) -> list[str]:
    return [p.strip() for p in value.split(",") if p.strip()]


def _triggers(value: str) -> list[dict]:
    """'name | YYYY-MM-DD | source url | regex; ...' -> [{name, date, url, pattern}]; malformed entries are skipped."""
    from datetime import date

    out = []
    for entry in value.split("; "):
        parts = [p.strip() for p in entry.split(" | ")]
        if len(parts) == 4:
            try:
                out.append({"name": parts[0], "date": date.fromisoformat(parts[1]), "url": parts[2],
                            "pattern": parts[3]})
            except ValueError:
                continue
    return out


def _must_cover(value: str) -> list[dict]:
    """'channel | query; ...' -> [{channel, query}]; malformed entries are skipped."""
    out = []
    for entry in value.split("; "):
        parts = [p.strip() for p in entry.split(" | ")]
        if len(parts) == 2 and all(parts):
            out.append({"channel": parts[0], "query": parts[1]})
    return out


def load_active_segment(path: Path = DEFAULT_PATH) -> SegmentConfig:
    text = Path(path).read_text(encoding="utf-8")
    m = _HEADER.search(text)
    if not m:
        raise ValueError("no active segment")
    rest = text[m.end():]
    nxt = re.search(r"^## ", rest, re.MULTILINE)
    section = text[m.start(): m.end() + (nxt.start() if nxt else len(rest))].rstrip() + "\n"

    fields: dict[str, str] = {}
    for label, value in _BULLET.findall(section):
        key = label.split("(")[0].strip().lower()
        fields.setdefault(key, value.strip())

    return SegmentConfig(
        name=m.group(1),
        covers=_split(fields.get("covers", "")),
        seed_companies=_split(fields.get("seed companies", "")),
        discovery_queries=re.findall(r"`([^`]+)`", fields.get("discovery queries", "")),
        nearest_flowcode_industries=_split(fields.get("nearest flowcode industries", "")),
        lead_use_case=fields.get("lead use case", ""),
        pain=fields.get("pain", ""),
        signals_to_look_for=_split(fields.get("signals to look for", "")),
        triggers=_triggers(fields.get("dated triggers", "")),
        must_cover=_must_cover(fields.get("must-cover queries", "")),
        segment_triggers=parse_segment_triggers(fields.get("segment triggers", "")),
        raw_markdown=section,
    )
