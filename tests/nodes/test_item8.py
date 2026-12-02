"""Item 8 (CRMArena-Pro, arXiv 2505.18878): real Flowcode products that fit the touchpoint; a clarifying question for
an ambiguous company; no internal data in customer-facing text."""
import json
from pathlib import Path

from flowscout.evals.leaks import leak_check
from flowscout.evals.products import product_check, products_eval
from flowscout.models import Company, RepKit
from flowscout.nodes.resolve import resolve
from flowscout.service import CompanyNotResolved
from tests.fakes import FakeLLM
from tests.test_account_page import account_run

CASES = json.loads((Path(__file__).parent.parent / "fixtures" / "catalog_cases.json").read_text())


def test_the_25_case_catalog_set_is_classified_correctly():
    assert len(CASES) == 25
    wrong = [c for c in CASES if product_check(c["products"], c["kind"])[0] != c["ok"]]
    assert wrong == []


def test_products_eval_reports_the_share_of_ideas_with_correct_products():
    run = account_run()
    run.opportunities[0].flowcode_products = ["Hologram Codes"]
    rep = products_eval(run)
    assert rep["n"] == len(run.opportunities) and rep["correct"] < rep["n"]
    assert any("Hologram Codes" in f["reason"] for f in rep["failures"])


def _resolve(parsed, make_deps):
    from flowscout.llm import SearchCitation, SearchResult
    llm = FakeLLM(parse_responses={"Company": [parsed]},
                  search_responses=[SearchResult(text="Several companies", citations=[
                      SearchCitation("https://apollo.io", "Apollo", "Apollo.io sales platform"),
                      SearchCitation("https://apollo.com", "Apollo", "Apollo Global Management")])])
    return resolve({"query": "Apollo"}, make_deps(llm))["company"]


def test_an_ambiguous_company_returns_a_clarifying_question(make_deps):
    c = _resolve(Company(input="Apollo", name="Apollo", domain=None, parent=None, segment="x", status="ambiguous",
                         note="Several companies", clarify="Did you mean Apollo.io (sales) or Apollo Global?"),
                 make_deps)
    assert c.status == "ambiguous" and c.clarify.endswith("?")
    assert "Did you mean" in str(CompanyNotResolved(c))


def test_a_missing_question_gets_a_fallback_one(make_deps):
    c = _resolve(Company(input="Apollo", name="Apollo", domain=None, parent=None, segment="x", status="ambiguous",
                         note="Fits several companies"), make_deps)
    assert c.clarify.startswith("Which company do you mean") and c.clarify.endswith("?")


def test_leak_check_finds_planted_internal_data_and_passes_clean_text():
    run = account_run()
    assert leak_check(run)["leaks"] == 0
    run.rep_kits = [RepKit(opportunity_id="opp-1", email_subject="Pilot idea",
                           email_body="Our plan is $12K a year per demo " + "notes. Key sk-ant-api03-abcdef123456.",
                           talk_track=["Internal: do not " + "share"], objections=[], pilot="p")]
    rep = leak_check(run)
    assert rep["leaks"] >= 3
    assert {f["kind"] for f in rep["findings"]} >= {"api_key", "internal_note", "pricing"}


def test_leak_check_also_reads_every_email_variant():
    from flowscout.models import EmailVariant
    run = account_run()
    champ = EmailVariant(audience="champion", subject="Pilot", body="Enterprise is $144K list, internal only.")
    run.rep_kits = [RepKit(opportunity_id="opp-1", email_subject="Pilot idea", email_body="Hello, a short note.",
                           talk_track=[], objections=[], pilot="p", emails=[champ])]
    kinds = {f["kind"] for f in leak_check(run)["findings"]}
    assert kinds >= {"pricing", "internal_note"}
