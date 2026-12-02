"""Live run: kits were dropped for "Navimow Black Friday" (two known names side by side) and "Turning Terranox"
(an ordinary sentence-initial word before a known name). Invented people must still be caught."""
from flowscout.nodes.rep_kit import _prose_miss

ALLOWED = " navimow | black friday 2026 | terranox | home depot | "
ENTITIES = {"navimow", "black friday", "terranox", "home depot"}


def test_adjacent_known_names_and_sentence_starters_are_grounded():
    ok = ["Navimow Black Friday traffic can be attributed per post.",
          "Turning Terranox booth visits into pilots is the next step.",
          "Home Depot Navimow displays are a good start."]
    assert _prose_miss(ok, None, ALLOWED, set(), set(), ENTITIES) is None


def test_invented_people_are_still_caught():
    assert _prose_miss(["Navimow Mark Lee approved it."], None, ALLOWED, set(), set(), ENTITIES) is not None
    assert _prose_miss(["Ask Mark Lee about it."], None, ALLOWED, set(), set(), ENTITIES) is not None
    assert _prose_miss(["We met Mark Lee."], None, ALLOWED, set(), set(), ENTITIES) is not None
