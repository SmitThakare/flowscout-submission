from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.models import (Assumption, Company, CompanyRun, FlowIDEstimate, JourneyStep, Opportunity,
                              Precedent, RunMeta, Signal, Source, Touchpoint)
from flowscout.render.markdown import render_markdown
from flowscout.segments import load_active_segment
from flowscout.storage import connect, save_run
from flowscout.web.app import create_app
from tests.fakes import FakeLLM

SRC = Source(url="https://news.example/x3", date=date(2026, 11, 1), quote="X3 launches", verified_via="fetched")


def make_opp(n, play_type="new", steps=0):
    return Opportunity(
        id=f"opp-{n}", rank=n, title=f"Title {n}", touchpoint="Shelf", controlled_by="brand",
        lifecycle_stage="consider", whats_happening=f"happening {n}", why_flowcode=f"why {n}",
        flowcode_products=["FlowHubs™"], play_type=play_type, precedent=None,
        journey_steps=[JourneyStep(order=i, touchpoint_id="tp-1", action=f"act {i}",
                                   flowcode_products=["FlowHubs™"], data_captured=["model"])
                       for i in range(1, steps + 1)],
        signal_ids=["retail-0"], sources=[SRC], fit_rationale="r", fit_score=20, score=90 - n,
        est_monthly_flowids=FlowIDEstimate(low=100, mid=200, high=300, assumptions=[]),
        buyer_role="CMO", next_step=f"next {n}", confidence="high")


def make_run(n_opps=7, **meta):
    kinds = ["new", "proven", "adjacent"]
    return CompanyRun(
        meta=RunMeta(run_id="navimow-1", company="Navimow", segment="Consumer hardware", cost_usd=1.5,
                     searches=9, run_at=datetime(2026, 11, 22, 10, tzinfo=timezone.utc), **meta),
        company=Company(input="Navimow", name="Navimow", domain=None, parent=None, segment="Consumer hardware"),
        signals=[Signal(id="retail-0", claim="c", channel="retail", touchpoint="Shelf", controlled_by="brand",
                        source=SRC, confidence="high", conflict=True, conflict_with=["retail-1"])],
        touchpoints=[Touchpoint(id="tp-1", name="Shelf", lifecycle_stage="consider", controlled_by="brand",
                                status="existing", can_place_code=True, signal_ids=["retail-0"], rationale="r")],
        opportunities=[make_opp(i, kinds[i % 3], steps=3 if i == 1 else 0) for i in range(1, n_opps + 1)],
        low_evidence_channels=["hiring"], errors=["ideate:dropped:1:critic"])


def test_markdown_top5_first():
    md = render_markdown(make_run(7))
    assert md.index("## Top 5") < md.index("## Details") < md.index("## All opportunities")
    top = md[md.index("## Top 5"):md.index("## Details")]
    assert top.count("\n### ") == 5
    assert md.startswith("# Navimow — Flowcode opportunities")
    assert "[news.example](https://news.example/x3) (2026-11-01)" in top
    assert "**Est. FlowIDs/mo:** 100–300 (model estimate)" in top and "est. 100–300 FlowIDs/mo" in md
    for h in ["## Journeys", "## Touchpoint map", "## Evidence", "## Low-evidence channels", "## Run cost",
              "## Run notes"]:
        assert h in md
    assert "act 3" in md and "conflict" in md.lower() and "ideate:dropped" in md
    assert "Partial run" not in md


def test_markdown_partial_warning():
    md = render_markdown(make_run(2, partial=True, partial_reason="search budget exhausted"))
    assert "Partial run" in md and "search budget exhausted" in md


def test_brief_page_filters_play_type(tmp_path):
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    save_run(conn, make_run(7))
    with TestClient(create_app(deps)) as c:
        full = c.get("/runs/navimow-1")
        assert full.status_code == 200 and "Title 7" in full.text
        r = c.get("/runs/navimow-1?play_type=new")
        opps = r.text[r.text.index('id="opportunities"'):r.text.index('id="campaigns"')]  # overview keeps the top 3
        assert "Title 3" in opps and "Title 6" in opps and "Title 1" not in opps and "Title 2" not in opps
        assert c.get("/runs/missing").status_code == 404
    conn.close()


ASSUMPTIONS = [
    Assumption(name="units_per_year (retail sell-through)", value=120000, source_url="https://news.example/x3",
               is_estimate=False),
    Assumption(name="reach", value=0.5, source_url=None, is_estimate=True),
    Assumption(name="identify_rate", value=0.3, source_url="https://flowcode.example/case", is_estimate=True),
]
OLD = Source(url="https://old.example/a", date=date(2025, 1, 1), quote="old", verified_via="fetched")


def rich_run():
    run = make_run(6)
    o = run.opportunities[0]
    o.est_monthly_flowids.assumptions = ASSUMPTIONS
    o.suggested_package = "1 Enterprise unit (20 workspaces + 20K FlowIDs/mo)"
    o.precedent = Precedent(brand="Lunchables", industry="CPG", result="2x engagement",
                            source_url="https://flowcode.example/case")
    o.sources = [OLD, SRC]
    o.signal_ids = ["old-0", "retail-0"]
    run.signals.insert(0, Signal(id="old-0", claim="old", channel="press", touchpoint="Shelf",
                                 controlled_by="brand", source=OLD, confidence="high", background=True))
    run.opportunities[5].est_monthly_flowids.assumptions = ASSUMPTIONS[1:2]
    return run


def test_markdown_labels_estimate_and_lists_assumptions_package_precedent():
    md = render_markdown(rich_run())
    details = md[md.index("## Details"):md.index("## All opportunities")]
    first = details[:details.index("### 2.")]
    assert "est. 100–300 FlowIDs/mo" in first
    assert ("**Assumptions:** units_per_year (retail sell-through) 120,000 ([news.example](https://news.example/x3)); "
            "reach 0.5 (model estimate); identify_rate 0.3 ([flowcode.example](https://flowcode.example/case)) "
            "(model estimate)") in first
    assert "**Suggested package:** 1 Enterprise unit (20 workspaces + 20K FlowIDs/mo)" in first
    assert "**Precedent:** Lunchables: 2x engagement ([flowcode.example](https://flowcode.example/case))" in first
    rest = md[md.index("## All opportunities"):md.index("## Journeys")]
    assert "est. 100–300 FlowIDs/mo" in rest and "Assumptions: reach 0.5 (model estimate)" in rest
    assert "FlowIDs FlowIDs" not in md


def test_first_source_prefers_current_over_background():
    md = render_markdown(rich_run())
    first = md[md.index("### 1."):md.index("### 2.")]
    assert "Source: [news.example](https://news.example/x3) (2026-11-01)" in first
    assert "old.example" not in first


def test_first_source_falls_back_to_any_dated():
    from flowscout.render.markdown import first_dated_source
    run = rich_run()
    o = run.opportunities[0]
    o.sources, o.signal_ids = [OLD], ["old-0"]
    assert first_dated_source(o, run.signals) == OLD


def test_brief_page_labels_estimate_and_lists_assumptions(tmp_path):
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    save_run(conn, rich_run())
    with TestClient(create_app(deps)) as c:
        html = c.get("/runs/navimow-1").text
    conn.close()
    assert "est. 100–300 FlowIDs/mo" in html and "FlowIDs FlowIDs" not in html
    assert "Assumptions:" in html
    assert 'reach 0.5 (model estimate)' in html
    assert '<a href="https://news.example/x3">news.example</a>' in html
    assert "Suggested package:</strong> 1 Enterprise unit" in html
    assert "Lunchables" in html and "2x engagement" in html
    first = html[html.index('class="idea-title">1.'):html.index('class="idea-title">2.')]
    assert "old.example" not in first.split("Why Flowcode")[0]


def test_clean_quote_collapses_strips_truncates():
    from flowscout.render.markdown import clean_quote
    q = "### Head\n- **Bold** item \\| x\n\n" + "word " * 100
    out = clean_quote(q)
    assert "\n" not in out and "**" not in out and "###" not in out and "\\" not in out
    assert out.endswith("…") and len(out) <= 201
    assert clean_quote("short  quote") == "short quote"


def test_group_notes_counts_by_type():
    from flowscout.render.markdown import group_notes
    errs = ["source_check:quote_absent:retail-1", "source_check:quote_absent:ads_social-19",
            "source_check:date_unverified:launches-4", "research:events:budget_short",
            "ideate:dropped:19:critic", "research:events:budget_short"]
    assert group_notes(errs) == [("source_check:quote_absent", 2), ("source_check:date_unverified", 1),
                                 ("research:events:budget_short", 2), ("ideate:dropped:19:critic", 1)]


def test_markdown_evidence_and_notes_compact():
    run = make_run(1)
    run.signals[0].source = SRC.model_copy(update={"quote": "**Bold**\n- item " + "x " * 200})
    run.errors = [f"source_check:quote_absent:retail-{i}" for i in range(5)]
    md = render_markdown(run)
    ev = md[md.index("## Evidence"):md.index("## Low-evidence")]
    assert "**Bold" not in ev and ev.count("\n") < 8 and "…" in ev
    assert "source_check:quote_absent × 5" in md and "retail-3" not in md


# ------------------------------------------------------ outline, citations, coverage, weak sources

from flowscout.models import CitedSentence  # noqa: E402

LI = Source(url="https://www.linkedin.com/in/someone/", date=date(2026, 11, 10), quote="li", verified_via="fetched")
DEAL = Source(url="https://www.dealnews.com/x/1.html", date=date(2026, 11, 12), quote="deal", verified_via="fetched")
PR = Source(url="https://www.prnewswire.com/a", date=date(2026, 10, 5), quote="pr", verified_via="fetched")


def cited_run():
    run = make_run(6)
    run.signals = [
        Signal(id="li-0", claim="weak claim", channel="hiring", touchpoint="x", controlled_by="brand", source=LI,
               confidence="medium"),
        Signal(id="retail-0", claim="c", channel="retail", touchpoint="Shelf", controlled_by="brand", source=SRC,
               confidence="high"),
        Signal(id="deal-0", claim="deal claim", channel="retail", touchpoint="x", controlled_by="retailer",
               source=DEAL, confidence="low"),
        Signal(id="press-0", claim="press claim", channel="press", touchpoint="x", controlled_by="brand", source=PR,
               confidence="high"),
    ]
    run.touchpoints.append(Touchpoint(id="tp-2", name="Owner email", lifecycle_stage="own", controlled_by="brand",
                                      status="new", can_place_code=True, signal_ids=["retail-0"], rationale="r",
                                      channel_kind="digital"))
    o = run.opportunities[0]
    o.sources, o.signal_ids = [LI, SRC, PR], ["li-0", "retail-0", "press-0"]
    o.whats_happening = "X3 launches at Home Depot. Navimow issued a press release."
    o.whats_happening_cited = [CitedSentence(sentence="X3 launches at Home Depot.", signal_ids=["li-0", "retail-0"]),
                               CitedSentence(sentence="Navimow issued a press release.", signal_ids=["press-0"])]
    o.flowcode_play = "Shelf code to owner email, one FlowID."
    o.flowcode_products = ["Flowcodes®", "FlowHubs™", "FlowURLs™"]
    o.flowhub_variants = ["ShopperHub"]
    o.journey_steps = [JourneyStep(order=1, touchpoint_id="tp-1", action="a", flowcode_products=["Flowcodes®"],
                                   data_captured=[]),
                       JourneyStep(order=2, touchpoint_id="tp-2", action="b",
                                   flowcode_products=["FlowURLs™", "FlowHubs™"], data_captured=[])]
    o2 = run.opportunities[1]
    o2.sources, o2.signal_ids = [LI, DEAL], ["li-0", "deal-0"]  # only weak sources
    return run


def section(md, start, end):
    return md[md.index(start):md.index(end)]


def test_page_one_outline_is_three_lines_per_opportunity():
    md = render_markdown(cited_run())
    top = section(md, "## Top 5", "## Research appendix")
    blocks = top.split("\n### ")[1:]
    assert len(blocks) == 5
    for b in blocks:
        lines = [x for x in b.strip().split("\n")[1:] if x.strip()]
        assert len(lines) == 3, b
        assert lines[0].startswith("- **What's happening:**")
        assert lines[1].startswith("- **Flowcode play:**")
        assert lines[2].startswith("- **Est. FlowIDs/mo:** 100–300 (model estimate)")
    first = blocks[0]
    assert "Shelf code to owner email, one FlowID. (Flowcodes®, FlowHubs™ (ShopperHub), FlowURLs™)" in first
    assert "**Flowcode play:** why 2 (FlowHubs™)" in blocks[1]  # legacy: first sentence of why_flowcode


def test_each_sentence_carries_its_own_source_links():
    md = render_markdown(cited_run())
    first = section(md, "## Top 5", "### 2.")
    assert ("X3 launches at Home Depot. ([news.example](https://news.example/x3) (2026-11-01); "
            "[linkedin.com](https://www.linkedin.com/in/someone/) (2026-11-10), weak source)") in first
    assert "Navimow issued a press release. ([prnewswire.com](https://www.prnewswire.com/a) (2026-10-05))" in first


def test_weak_sources_never_headline_and_ranked_last_in_evidence():
    from flowscout.render.markdown import first_dated_source
    run = cited_run()
    assert first_dated_source(run.opportunities[0], run.signals) == SRC  # LI is newer but weak
    assert first_dated_source(run.opportunities[1], run.signals) is None  # only weak sources: no headline
    md = render_markdown(run)
    second = section(md, "### 2.", "### 3.")
    assert "linkedin.com" not in second and "dealnews.com" not in second
    ev = section(md, "## Evidence", "## Low-evidence")
    lines = [x for x in ev.split("\n") if x.startswith("- ")]
    assert [("linkedin" in x or "dealnews" in x) for x in lines] == [False, False, True, True]
    assert all("weak source" in x for x in lines[2:])


def test_product_touchpoint_coverage_grid():
    md = render_markdown(cited_run())
    grid = section(md, "## Product × touchpoint coverage", "## Journeys")
    header = [x for x in grid.split("\n") if x.startswith("| Touchpoint")][0]
    cols = [c.strip() for c in header.strip("|").split("|")]
    assert cols[:4] == ["Touchpoint", "Flowcodes®", "FlowURLs™", "FlowHubs™"]
    assert "GS1 Code Templates" in cols and "Industry extras" not in cols
    rows = {r.split("|")[1].strip(): [c.strip() for c in r.strip().strip("|").split("|")]
            for r in grid.split("\n") if r.startswith("| ") and not r.startswith("| Touchpoint")}
    assert rows["Owner email"][cols.index("FlowURLs™")] == "✓"
    assert rows["Owner email"][cols.index("Flowcodes®")] == ""
    assert rows["Shelf"][cols.index("Flowcodes®")] == "✓" and rows["Shelf"][cols.index("FlowHubs™")] == "✓"


def test_never_says_team_estimate():
    run = cited_run()
    run.opportunities[0].est_monthly_flowids.assumptions = [
        Assumption(name="units (team estimate)", value=10, source_url=None, is_estimate=True)]
    md = render_markdown(run)
    assert "team estimate" not in md.lower() and "units (model estimate) 10 (model estimate)" in md


def test_brief_page_outline_citations_grid_and_weak_sources(tmp_path):
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    save_run(conn, cited_run())
    with TestClient(create_app(deps)) as c:
        html = c.get("/runs/navimow-1").text
    conn.close()
    top = html[html.index('id="opportunities"'):html.index('id="campaigns"')]
    for rank in range(1, 6):
        assert f'class="idea-title">{rank}. <strong>' in top
    assert "(model estimate)" in top
    assert "Flowcode play" in top and "FlowHubs™ (ShopperHub)" in top
    first = top[:top.index('class="idea-title">2.')]
    # owner review Nov 29: no numbered footnotes; one "Sources (n)" menu holds a clickable link per source
    assert "X3 launches at Home Depot." in first and 'class="ref"' not in first
    assert 'class="src-menu"' in first and "Sources (" in first
    assert '<a href="https://news.example/x3">news.example</a>' in first
    assert '<a href="https://www.prnewswire.com/a">prnewswire.com</a>' in first
    assert "Product × touchpoint coverage" in html and "✓" in html
    ev = html[html.index("<h2>Evidence</h2>"):]
    assert ev.index("prnewswire.com") < ev.index("linkedin.com/in/someone")
    assert "team estimate" not in html.lower()


def test_stored_run_without_new_fields_still_renders(tmp_path):
    data = make_run(6).model_dump(mode="json")
    for t in data["touchpoints"]:
        t.pop("channel_kind")
    for o in data["opportunities"]:
        for k in ("whats_happening_cited", "flowcode_play", "flowhub_variants"):
            o.pop(k)
    run = CompanyRun.model_validate(data)
    assert run.touchpoints[0].channel_kind == "physical"
    md = render_markdown(run)
    assert "Source: [news.example](https://news.example/x3) (2026-11-01)" in md
    assert "**Flowcode play:** why 1 (FlowHubs™)" in md
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    save_run(conn, run)
    with TestClient(create_app(deps)) as c:
        assert c.get("/runs/navimow-1").status_code == 200
    conn.close()


def test_legacy_play_skips_proposed_touchpoint_preamble():
    from flowscout.render.markdown import play_text
    o = make_opp(1).model_copy(update={
        "why_flowcode": "These are proposed touchpoints, not something X does today. Step 1: a shopper connects "
                        "from a Flowcodes® mark on the pack. Then more.",
        "flowcode_products": ["Flowcodes®", "FlowHubs™"]})
    assert play_text(o) == "Step 1: a shopper connects from a Flowcodes® mark on the pack. (Flowcodes®, FlowHubs™)"


# ------------------------------------------------------------------ date provenance and local run date

def test_source_date_basis_rendered_subtly():
    from flowscout.render.markdown import source_link
    page = Source(url="https://ope-plus.com/2025/05/30/x", date=date(2025, 5, 30), quote="q",
                  date_basis="page_published")
    url = page.model_copy(update={"date_basis": "url"})
    stated = page.model_copy(update={"date_basis": "stated"})
    assert source_link(page).endswith("(2025-05-30, page date)")
    assert source_link(url).endswith("(2025-05-30, URL date)")
    month = page.model_copy(update={"date": date(2025, 5, 1), "date_basis": "url_month"})
    assert source_link(month).endswith("(2025-05, URL month)")
    assert source_link(stated).endswith("(2025-05-30)")
    assert source_link(SRC).endswith("(2026-11-01)")  # stored runs (basis "none" with a date) unchanged
    assert source_link(Source(url="https://a/b", date=None, quote="q")).endswith("(undated)")


def test_brief_page_shows_date_basis(tmp_path):
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    run = make_run(2)
    run.signals[0].source = SRC.model_copy(update={"date_basis": "page_published"})
    save_run(conn, run)
    with TestClient(create_app(deps)) as c:
        html = c.get("/runs/navimow-1").text
    # owner review Nov 29: the page shows one clickable site name per source, the date in its hover text; the
    # markdown export keeps the full date basis
    assert 'title="2026-11-01' in html and "page date" not in html
    assert "2026-11-01, page date" in render_markdown(run)
    conn.close()



def test_brief_header_uses_flowscout_tz_not_process_tz(monkeypatch, tmp_path):
    from flowscout.render.markdown import local_time
    monkeypatch.setenv("TZ", "UTC")  # the process zone is ignored
    run = make_run(2)
    run.meta.run_at = datetime(2026, 11, 23, 1, 5, tzinfo=timezone.utc)  # 2026-11-22 20:05 in New York
    monkeypatch.delenv("FLOWSCOUT_TZ", raising=False)  # default America/New_York
    md = render_markdown(run)
    assert "Consumer hardware · 2026-11-22 · cost" in md and "2026-11-23" not in md.split("\n")[2]
    conn = connect(tmp_path / "t.db")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    save_run(conn, run)
    with TestClient(create_app(deps)) as c:
        page = c.get("/runs/navimow-1").text
        # owner, Dec 1: the plan page header shows no run date (the Markdown brief above keeps it)
        assert "Consumer hardware · cost" in page and "· 2026-11-22 ·" not in page
    conn.close()
    assert local_time(datetime(2026, 11, 23, 1, 5)).date() == date(2026, 11, 22)  # naive = UTC
    monkeypatch.setenv("FLOWSCOUT_TZ", "Asia/Tokyo")
    assert "Consumer hardware · 2026-11-23 · cost" in render_markdown(run)
    monkeypatch.setenv("FLOWSCOUT_TZ", "Not/AZone")  # invalid: falls back to the default
    assert "Consumer hardware · 2026-11-22 · cost" in render_markdown(run)


def test_markdown_account_plan_order():
    from tests.test_account_outputs import account_run

    run = account_run()
    run.campaigns[0] = run.campaigns[0].model_copy(update={"name": "Black Friday 2026", "start": date(2026, 11, 4),
                                                           "end": date(2026, 12, 2), "channels": ["email", "web"]})
    md = render_markdown(run, today=date(2026, 11, 23))
    heads = ["## Overview", "## Top 5", "## Campaign timeline", "## People to contact",
             "## Partners & case studies", "## Rep kit", "## Research appendix"]
    idx = [md.index(h) for h in heads]
    assert idx == sorted(idx)
    overview = md[idx[0]:idx[1]]
    assert "Your next three moves" in overview and "Title 1" in overview
    assert "Old Timer" not in md and "moved on" not in md.lower()
    line = next(x for x in md.splitlines() if x.startswith("- **Black Friday 2026**"))
    assert line.startswith("- **Black Friday 2026** (live, 2026-11-04 → 2026-12-02) · email, web")
    assert md[idx[5]:idx[6]].count("Draft for review — check before sending") == 1
    appendix = md[idx[6]:]
    for h in ["## Details", "## Evidence", "## Run cost"]:
        assert h in appendix
    assert "## Details" not in md[:idx[6]]


def test_markdown_next_move_without_current_contact_names_the_buying_role():
    from tests.test_account_outputs import account_run

    md = render_markdown(account_run(), today=date(2026, 11, 23))
    overview = md[md.index("## Overview"):md.index("## Top 5")]
    assert "No current contact found — start with" in overview  # opp-2 and opp-3 have no linked contact
    assert "Jane Doe" in overview


def test_clean_quote_drops_bare_urls_and_emoji():
    from flowscout.render.markdown import clean_quote

    out = clean_quote("Call in store to view our new display and live demo.https://f.mtr.cool/jehtjllkvh 📍 Clarksville")
    assert "http" not in out and "📍" not in out
    assert out == "Call in store to view our new display and live demo. Clarksville"
    assert clean_quote("Price is $1,299 – save 20% ™ ®") == "Price is $1,299 – save 20% ™ ®"
