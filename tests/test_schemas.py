"""Every schema passed to llm.parse must survive the SDK's strict structured-output transform.

The SDK turns a `dict[str, X]` field into `{"type": "object", "properties": {}, "additionalProperties": false}`,
which only admits `{}`. This test finds every `*.parse(..., schema=Name)` call in flowscout and fails on
any object node with no properties or a free-form map.
"""
import ast
import importlib
from pathlib import Path

import pytest
from anthropic.lib._parse._transform import to_json_output_format

PKG = Path(__file__).resolve().parent.parent / "flowscout"


def _schema_refs() -> list[tuple[str, str]]:
    refs = []
    for path in sorted(PKG.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "parse"):
                continue
            for kw in node.keywords:
                if kw.arg == "schema" and isinstance(kw.value, ast.Name):
                    mod = ".".join(path.relative_to(PKG.parent).with_suffix("").parts)
                    refs.append((mod, kw.value.id))
    return refs


REFS = _schema_refs()


def _bad_nodes(node, path="$") -> list[str]:
    bad = []
    if isinstance(node, dict):
        if node.get("type") == "object" and not node.get("properties"):
            bad.append(f"{path}: object with no properties")
        if isinstance(node.get("additionalProperties"), dict) or node.get("additionalProperties") is True:
            bad.append(f"{path}: free-form map (additionalProperties)")
        for k, v in node.items():
            bad += _bad_nodes(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            bad += _bad_nodes(v, f"{path}[{i}]")
    return bad


def test_found_every_parse_call():
    names = {n for _, n in REFS}
    expected = {"QueryPlan", "Company", "ExtractedSignals", "SupportVerdict", "Conflicts", "TouchpointMap",
                "Ideas", "Verdicts", "Draft", "Statements", "Entailment", "RubricScore", "Case",
                "PlaysDraft", "ReleasesDraft", "PageDraft", "ProfileDraft", "AccountDraft", "RepKitSet"}
    assert expected <= names


@pytest.mark.parametrize("mod,name", REFS, ids=[f"{m}:{n}" for m, n in REFS])
def test_schema_is_strict_output_safe(mod, name):
    schema = getattr(importlib.import_module(mod), name)
    raw = schema.model_json_schema()
    transformed = to_json_output_format(schema)["schema"]
    problems = _bad_nodes(raw) + _bad_nodes(transformed)
    assert problems == [], f"{name}: {problems}"
