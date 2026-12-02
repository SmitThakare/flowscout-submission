"""Account plan in the Markdown brief, the HubSpot contacts CSV (CLI + web) and stored-run compatibility."""
import csv
import json
from datetime import date

from fastapi.testclient import TestClient

from flowscout import cli
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.export.hubspot import CONTACT_COLUMNS, contacts_rows, write_hubspot_contacts_csv
from flowscout.models import Campaign, CompanyRun, Contact, Objection, Partner, RepKit
from flowscout.render.markdown import render_markdown
from flowscout.segments import load_active_segment
from flowscout.storage import connect, load_run, save_review, save_run
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_render import make_run


def account_run():
    run = make_run(3)
    run.company.domain = "navimow.com"
    run.signals[0].source.url = "https://news.example/x3"
    run.campaigns = [
        Campaign(id="camp-1", name="Black Friday 2026 sale", kind="sale", start=date(2026, 11, 20),
                 end=date(2026, 11, 30), channels=["retail"], signal_ids=["retail-0"], status="live",
                 pitch_window="plan by 2027-09-21")]
    run.contacts = [
        Contact(name="Jane Doe", title="Marketing Director", org="Navimow", region="North America",
                buying_role="marketing", signal_ids=["retail-0"], relevance="Owns the X3 launch",
                last_seen=date(2026, 10, 1), opportunity_ids=["opp-1"]),
        Contact(name="Old Timer", title="Head of Channel", org="Navimow", buying_role="channel_retail",
                signal_ids=["retail-0"], last_seen=date(2024, 1, 1), stale=True, opportunity_ids=["opp-1"]),
        Contact(name="Sam Lee", title="Account Director", org="Agency Co", buying_role="agency",
                signal_ids=["retail-0"], last_seen=date(2026, 9, 1), partner="Agency Co"),
        Contact(name="Unlinked Una", title="CMO", org="Navimow", buying_role="executive",
                signal_ids=["retail-0"], last_seen=date(2026, 9, 1)),
    ]
    run.partners = [Partner(name="Agency Co", role="agency", what_they_did="Built the booth",
                            signal_ids=["retail-0"], alternate_entry=True, contact_names=["Sam Lee"])]
    run.rep_kits = [RepKit(opportunity_id="opp-1", contact_name="Jane Doe", email_subject="X3 shelf idea",
                           email_body="Hi Jane, short note.", talk_track=["one", "two", "three"],
                           objections=[Objection(objection="Too costly", answer="Pilot one store"),
                                       Objection(objection="No time", answer="We set it up")],
                           pilot="Pilot one store set.")]
    return run


def test_markdown_sections_in_spec_order_and_hide_stale_contacts():
    run = account_run()
    md = render_markdown(run, today=date(2026, 11, 23))
    heads = ["## Overview", "## Top 5", "## Campaign timeline", "## People to contact", "## Partners & case studies",
             "## Rep kit", "## Research appendix", "## Details", "## Evidence"]
    assert [md.index(h) for h in heads] == sorted(md.index(h) for h in heads)
    assert "Black Friday 2026 sale" in md and "plan by" not in md  # one-off: no recurrence, no pitch window
    assert "live" in render_markdown(run, today=date(2026, 11, 23))
    assert "Jane Doe" in md and "Marketing Director" in md and "Owns the X3 launch" in md
    assert "model note" in md.lower()
    assert "Old Timer" not in md and "moved on" not in md.lower()  # stale: hidden, no label
    assert "Sam Lee" in md and "Agency Co" in md and "alternate entry" in md.lower()
    assert "Subject: X3 shelf idea" in md and "Pilot one store" in md and "Too costly" in md


def test_markdown_without_account_data_has_no_empty_sections():
    md = render_markdown(make_run(3))
    for h in ["## Campaign timeline", "## People to contact", "## Partners & case studies", "## Rep kit"]:
        assert h not in md


def test_stored_runs_without_account_fields_still_load():
    data = json.loads(make_run(2).model_dump_json())
    for k in ["campaigns", "contacts", "partners", "rep_kits"]:
        data.pop(k)
    run = CompanyRun.model_validate(data)
    assert run.campaigns == run.contacts == run.partners == run.rep_kits == []


def _conn(tmp_path):
    conn = connect(tmp_path / "t.db")
    run = account_run()
    save_run(conn, run)
    return conn, run


def test_contacts_rows_only_visible_contacts_linked_to_approved_opportunities(tmp_path):
    conn, run = _conn(tmp_path)
    assert contacts_rows(run, conn) == []  # nothing approved yet
    save_review(conn, "navimow-1", "opp-1", "approve", "", "smit")
    rows = contacts_rows(load_run(conn, "navimow-1"), conn)
    assert [r["First Name"] for r in rows] == ["Jane"]  # stale, agency and unlinked contacts are not exported
    r = rows[0]
    assert list(r) == CONTACT_COLUMNS == ["First Name", "Last Name", "Job Title", "Company Name", "Source URL",
                                          "Associated Deals"]
    assert (r["Last Name"], r["Job Title"], r["Company Name"]) == ("Doe", "Marketing Director", "Navimow")
    assert r["Source URL"] == "https://news.example/x3"
    assert r["Associated Deals"] == f"Navimow — {run.opportunities[0].title}"


def test_write_contacts_csv_and_cli_writes_it_beside_the_deals_file(tmp_path, monkeypatch):
    conn, _ = _conn(tmp_path)
    save_review(conn, "navimow-1", "opp-1", "approve", "", "smit")
    out = tmp_path / "hubspot_contacts.csv"
    assert write_hubspot_contacts_csv(["navimow-1"], conn, out) == 1
    with out.open(newline="") as f:
        assert next(csv.DictReader(f))["First Name"] == "Jane"

    from flowscout import service
    monkeypatch.setattr(service, "default_deps", lambda offline=False: Deps(
        llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None, segment=load_active_segment()))
    import flowscout.config as config
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    assert cli.main(["export", "hubspot"]) == 0
    assert (tmp_path / "outputs" / "hubspot_import.csv").exists()
    assert (tmp_path / "outputs" / "hubspot_contacts.csv").exists()


def test_web_contacts_download(tmp_path):
    conn, _ = _conn(tmp_path)
    save_review(conn, "navimow-1", "opp-1", "approve", "", "smit")
    deps = Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None,
                segment=load_active_segment())
    with TestClient(create_app(deps)) as c:
        r = c.get("/runs/navimow-1/hubspot-contacts.csv")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert "Jane" in r.text and "Old Timer" not in r.text
        assert c.get("/runs/missing/hubspot-contacts.csv").status_code == 404
