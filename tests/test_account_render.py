"""Render-time status, staleness at render, model-note focus, HubSpot name split."""
from datetime import date

from flowscout.export.hubspot import contacts_rows
from flowscout.models import Campaign, Contact
from flowscout.render.markdown import render_markdown
from flowscout.storage import connect, save_review, save_run
from tests.test_account_outputs import account_run


def test_markdown_recomputes_campaign_status_from_today():
    run = account_run()  # stored status "live", pitch window "plan by 2027-09-21"
    assert "live" in render_markdown(run, today=date(2026, 11, 23))
    later = render_markdown(run, today=date(2027, 6, 1))
    line = next(x for x in later.splitlines() if "Black Friday 2026 sale" in x and x.startswith("- "))
    assert "past" in line and "live" not in line and "plan by" not in line


def test_start_only_campaign_renders_end_not_stated():
    run = account_run()
    run.campaigns = [Campaign(id="camp-1", name="Spring line", kind="launch", start=date(2026, 10, 1),
                              signal_ids=["retail-0"], status="live")]
    md = render_markdown(run, today=date(2026, 11, 23))
    assert "started 2026-10-01, end not stated" in md and "unknown" in md


def test_contact_aging_past_24_months_is_hidden_at_render():
    run = account_run()
    run.contacts[0] = run.contacts[0].model_copy(update={"last_seen": date(2025, 1, 15)})  # stale flag False
    assert "Jane Doe" in render_markdown(run, today=date(2026, 6, 1))
    assert "Jane Doe" in render_markdown(run, today=date(2026, 11, 23))  # 22 months: shown
    assert "Jane Doe" not in render_markdown(run, today=date(2027, 2, 1))


def test_focus_is_a_labelled_model_note():
    run = account_run()
    run.contacts[0] = run.contacts[0].model_copy(update={"focus": "robotic mowers"})
    assert "focus (model note): robotic mowers" in render_markdown(run, today=date(2026, 11, 23))


def test_hubspot_name_split_and_render_time_staleness(tmp_path):
    conn = connect(tmp_path / "t.db")
    run = account_run()
    run.contacts = [Contact(name="Jane A. Doe", title="Marketing Director", org="Navimow", signal_ids=["retail-0"],
                            last_seen=date(2026, 10, 1), opportunity_ids=["opp-1"]),
                    Contact(name="Cher", title="CMO", org="Navimow", signal_ids=["retail-0"],
                            last_seen=date(2026, 10, 1), opportunity_ids=["opp-1"])]
    save_run(conn, run)
    save_review(conn, "navimow-1", "opp-1", "approve", "", "smit")
    rows = contacts_rows(run, conn, today=date(2026, 11, 23))
    assert [(r["First Name"], r["Last Name"]) for r in rows] == [("Jane A.", "Doe"), ("Cher", "")]
    assert contacts_rows(run, conn, today=date(2029, 1, 1)) == []  # aged out
