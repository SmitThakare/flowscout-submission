from pathlib import Path

import pytest

from flowscout.segments import load_active_segment


def test_active_segment_name():
    assert load_active_segment().name == "Home Robotics & Connected Durables"


def test_seed_companies():
    cfg = load_active_segment()
    assert cfg.seed_companies[0] == "Segway Navimow"
    assert len(cfg.seed_companies) == 10
    assert "SharkNinja" in cfg.seed_companies


def test_nearest_industries():
    assert load_active_segment().nearest_flowcode_industries == ["Tech & Telco", "Retail & CPG"]


def test_discovery_queries_strip_backticks():
    cfg = load_active_segment()
    assert "robot lawn mower brands {year}" in cfg.discovery_queries
    assert len(cfg.discovery_queries) == 5


def test_other_fields():
    cfg = load_active_segment()
    assert cfg.covers[0] == "robot lawn mowers"
    assert cfg.lead_use_case.startswith("pre-purchase / retail")
    assert cfg.pain.startswith("sold through retailers")
    assert "trade shows" in cfg.signals_to_look_for
    assert "OTHER SEGMENTS" not in cfg.raw_markdown
    assert cfg.raw_markdown.startswith("## ACTIVE SEGMENT:")


def test_missing_active_segment_raises(tmp_path: Path):
    p = tmp_path / "industries.md"
    p.write_text("# Industries\n## OTHER SEGMENTS\n- x\n")
    with pytest.raises(ValueError, match="no active segment"):
        load_active_segment(p)
