"""B metrics in `make eval`: % of roles with a verified person, % likely, and % of attached people whose quote was
found on the page."""
from flowscout.committee import assign_committee
from flowscout.evals.full import full_eval, render_report
from tests.evals.test_claims import TODAY, cache_with_pages, cited_run
from tests.test_committee import ANA, ROLES, contact, sig


def test_people_metrics_are_reported(tmp_path):
    run = cited_run()
    pr = sig("pr", "https://www.prnewswire.com/news-releases/a", ANA)
    run.signals = list(run.signals) + [pr]
    run.opportunities[0].buying_committee = assign_committee(
        ROLES, [contact("Ana Ruiz", "Senior Channel Marketing Manager, Europe", "pr")], {"pr": pr}, "navimow.com",
        "", TODAY)
    res = full_eval({"after": [run]}, cache_with_pages(tmp_path), llm=None, verifier=None, conn=None, today=TODAY)
    m = res["groups"]["after"]["metrics"]
    assert m["committee_verified"]["mean"] == 0.25
    assert m["committee_likely"]["mean"] == 0
    assert m["people_quote_on_page"]["mean"] == 1.0
    md = render_report(res)
    assert "Roles with a likely person" in md and "People whose quote is on the page" in md
