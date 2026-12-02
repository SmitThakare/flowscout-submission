"""The "Papers & results" page: the 9 research items (8 papers + 1 practitioner practice), each with its paper link,
a short description, what was built, the before -> after result and what it means; cost and the caveat on top.
Numbers come from docs/evals/report.md (Nov 27 judge pass)."""
import re
from markupsafe import escape as html_escape

from fastapi.testclient import TestClient

from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.segments import load_active_segment
from flowscout.storage import connect
from flowscout.web.app import create_app
from flowscout.web.papers import PAPERS
from tests.fakes import FakeLLM


def _get(tmp_path, path):
    deps = Deps(llm=FakeLLM(), conn=connect(tmp_path / "t.db"), cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    with TestClient(create_app(deps)) as c:
        return c.get(path)


def test_ten_items_each_with_link_result_and_meaning():
    assert len(PAPERS) == 10  # 9 research items + the shipping gate (our addition)
    for p in PAPERS:
        assert p["title"] and p["built"] and p["result"] and p["means"] and p["about"]
    assert sum(1 for p in PAPERS if p["url"].startswith("https://arxiv.org/abs/")) == 8
    assert "not a paper" in PAPERS[-2]["venue"].lower() and "our addition" in PAPERS[-1]["title"].lower()


def test_page_lists_before_final_and_shipped_with_the_header(tmp_path):
    r = _get(tmp_path, "/papers")
    assert r.status_code == 200
    html = r.text
    top = html.split('<ol class="papers">')[0]
    # Owner, Nov 30: the top caption is exactly these two lines (the segment-trigger line was removed)
    for line in ('Measured on Segway Navimow: 3 final runs; each card shows the best run (averages and v1 comparison '
                 'in Full results). "Shipped" = claims that passed the 4-check gate.',
                 "Judge: a different Claude model (not independent); its scores vary up to ~8 points between passes. "
                 "Cost: about $4.50 and 13 minutes per company."):
        assert html_escape(line) in top, line
    assert "Before: 3 runs (v1)" not in top and "Segment triggers" not in top
    for s in ("6 of 6", "Shipping gate (our addition)", "https://arxiv.org/abs/2607.12257", "What it means"):
        assert s in html, s
    assert html.count('class="shipped"') == 4  # cards 1-4 show the shipped value
    assert "verified-only plan" in html  # card 6's trade-off line


def _cards_and_full(html):
    i = html.index('id="full-results"')
    return html[html.index('<ol class="papers">'):i], html[i:]


def test_cards_show_the_best_single_final_run_and_full_results_keep_the_rest(tmp_path):
    """Owner, Nov 30: each card headline is the best final run (lowest for overstated and errors), labelled; the
    before -> after arrows, means and ranges live only under Full results, linked from the top."""
    html = _get(tmp_path, "/papers").text
    cards, full = _cards_and_full(html)
    best = [p["result"] for p in PAPERS]
    assert best == ["89%", "79%", "71%", "11%", "0%", "90%", "4.0 / 5 · 3.6 / 5", "100% · 6 of 6 · 0",
                    "5 confirmed · 14 likely", "100%"]
    assert [p.get("shipped") for p in PAPERS[:4]] == ["100%", "100%", "75%", "0%"]
    assert "Actionability" in PAPERS[6]["metric"] and "Feasibility" in PAPERS[6]["metric"]
    # one label per card, right under the headline and above Shipped; none below Shipped
    assert cards.count("best of 3 runs") == 10 + 1  # one per card, plus card 6's trade-off
    assert len(re.findall(r'</b><span class="src best-of">best of 3 runs', cards)) == 10
    assert not re.search(r'class="shipped">[^<]*</span><span class="src best-of">', cards)
    assert "Trade-off" in cards and "80%" in cards
    for gone in ("→", "–"):  # no arrows or ranges on the cards
        assert gone not in cards, gone
    assert not re.search(r"\b(mean|average)\b", cards, re.I)  # no averages either
    for kept in ("78% → 83%", "71–87%", "46% → 67%", "57% → 70%", "65% (57–75%)", "22% → 12%", "3% → 1%",
                 "88% → 87%", "78% (75–80%)", "3.50 → 3.54", "3.79 → 3.88", "4–5 · 14", "83% → 100%",
                 "35% (26–48%)"):
        assert kept in full, kept
    assert 'href="#full-results"' in html.split('<ol class="papers">')[0]
    assert "Judge" in html.split('<ol class="papers">')[0] and "8 points" in html.split('<ol class="papers">')[0]


def test_nav_links_the_papers_page(tmp_path):
    assert 'href="/papers"' in _get(tmp_path, "/").text


def test_every_paper_has_a_visible_link_and_item_7_links_both_papers(tmp_path):
    html = _get(tmp_path, "/papers").text
    assert html.count('class="paper-link"') >= 9
    for arxiv in ("2607.12257", "2605.06635", "2404.10774", "2309.11495", "2608.24306", "2601.08536",
                  "2601.12338", "2506.20803", "2505.18878"):
        assert f'href="https://arxiv.org/abs/{arxiv}"' in html and f"arXiv {arxiv}" in html, arxiv


def test_retrieval_is_a_full_width_band_under_the_intro(tmp_path):
    """Owner, Nov 30: the panel sits under the intro (no empty column beside a tall box), two sources side by side."""
    top = _get(tmp_path, "/papers").text.split('<ol class="papers">')[0]
    assert '<section class="retrieval-band" aria-label="How retrieval works">' in top
    assert top.index("paper-caveat") < top.index('class="retrieval-band"')  # intro, then the band
    assert top.count('class="r-col"') == 2 and "papers-intro" not in top
    for s in ("How retrieval works", "Why no vector database", "flowcode.com", "checked in code"):
        assert s in top, s


def test_each_source_is_a_pipeline_and_three_key_facts(tmp_path):
    from flowscout.web.papers import RETRIEVAL
    top = _get(tmp_path, "/papers").text.split('<ol class="papers">')[0]
    assert [r["name"] for r in RETRIEVAL] == ["Flowcode knowledge", "Company facts"]
    assert all(len(r["steps"]) == 4 and len(r["facts"]) == 3 for r in RETRIEVAL)
    assert top.count('class="r-step"') == 8 and top.count('class="r-arrow"') == 6
    assert top.count('class="r-fact"') == 6
    for value in ("12,000", "100%", "23", "1,500", "4 of 4"):
        assert f"{value}</b>" in top or f"{value} " in top, value
    assert '<p class="r-lead">Every fact a rep reads is retrieved' in top and '<p class="r-foot">' in top
