"""The README lists the 9 papers behind the design, the same ones as the Papers page, each with its arXiv link."""
import re
from pathlib import Path

from flowscout.web.papers import PAPERS

README = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")


def test_readme_lists_the_nine_papers_with_links():
    section = README.split("## Research basis", 1)[1].split("\n## ", 1)[0]
    ids = re.findall(r"https://arxiv\.org/abs/(\d{4}\.\d{5})", section)
    expected = [a for p in PAPERS for a in p["arxiv"]]
    assert len(expected) == 9 and sorted(ids) == sorted(expected)
    assert section.count("\n| ") - 1 == 9  # one table row per paper, after the header row
