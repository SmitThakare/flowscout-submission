from types import SimpleNamespace

import pytest

from flowscout.segments import SegmentConfig


@pytest.fixture
def segment():
    return SegmentConfig(
        name="Test Segment", covers=[], seed_companies=[], discovery_queries=[],
        nearest_flowcode_industries=[], lead_use_case="x", pain="y",
        signals_to_look_for=[], raw_markdown="## ACTIVE SEGMENT: Test Segment\nSEGMENT-MARKER\n",
    )


@pytest.fixture
def make_deps(segment):
    def _make(llm):
        return SimpleNamespace(llm=llm, segment=segment, conn=None, cache=None, catalog=None, offline=True)
    return _make
