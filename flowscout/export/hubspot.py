"""HubSpot CRM import file for approved opportunities.

One row per approved opportunity. HubSpot's importer maps the company columns to a Company record and the
deal columns to a Deal on the same row, which associates them. Amount is left blank on purpose: Flowcode's
pricing is not public, so a deal value would be invented. The model's FlowID estimate and suggested package
go in their own columns instead, labelled as estimates.
"""

import csv
import io
import sqlite3
from datetime import date
from pathlib import Path

from flowscout import storage
from flowscout.account import visible_contacts
from flowscout.models import CompanyRun
from flowscout.scoring import is_weak_source

PIPELINE = "Sales Pipeline"
DEAL_STAGE = "Appointment Scheduled"

COLUMNS = [
    "Company name", "Company Domain Name", "Deal Name", "Pipeline", "Deal Stage", "Amount",
    "Deal Description", "Flowcode play", "Flowcode products", "Play type", "Flowscout score",
    "Est. FlowIDs per month (model estimate)", "Suggested package", "Buyer role", "Next step", "Sources",
    "Reviewer note", "Flowscout Run ID", "Flowscout Opportunity ID",
]


def approved_ids(conn: sqlite3.Connection, run_id: str) -> dict[str, str]:
    """Opportunity id -> reviewer note, for opportunities whose latest review is an approval."""
    latest: dict[str, dict] = {}
    for r in storage.list_reviews(conn, run_id):  # ordered by id, so later reviews overwrite earlier ones
        latest[r["opportunity_id"]] = r
    return {oid: r["reason"] or "" for oid, r in latest.items() if r["verdict"] == "approve"}


def hubspot_rows(run: CompanyRun, conn: sqlite3.Connection) -> list[dict[str, str]]:
    approved = approved_ids(conn, run.meta.run_id)
    rows = []
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        if o.id not in approved:
            continue
        est = o.est_monthly_flowids
        sources = "; ".join(f"{s.url} ({s.date.isoformat() if s.date else 'undated'})" for s in o.sources)
        description = (f"What's happening: {o.whats_happening}\n\nWhy Flowcode: {o.why_flowcode}\n\n"
                       f"Next step: {o.next_step}")
        rows.append({
            "Company name": run.company.name,
            "Company Domain Name": run.company.domain or "",
            "Deal Name": f"{run.company.name} — {o.title}",
            "Pipeline": PIPELINE,
            "Deal Stage": DEAL_STAGE,
            "Amount": "",
            "Deal Description": description,
            "Flowcode play": o.flowcode_play,
            "Flowcode products": "; ".join(o.flowcode_products),
            "Play type": o.play_type,
            "Flowscout score": str(o.score),
            "Est. FlowIDs per month (model estimate)": f"{est.low}-{est.high}",
            "Suggested package": o.suggested_package,
            "Buyer role": o.buyer_role,
            "Next step": o.next_step,
            "Sources": sources,
            "Reviewer note": approved[o.id],
            "Flowscout Run ID": run.meta.run_id,
            "Flowscout Opportunity ID": o.id,
        })
    return rows


def to_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS)
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def write_hubspot_csv(run_ids: list[str], conn: sqlite3.Connection, path: Path) -> int:
    """Write approved opportunities from these runs to path; returns the number of rows."""
    rows = [row for rid in run_ids for row in hubspot_rows(storage.load_run(conn, rid), conn)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_csv(rows), encoding="utf-8")
    return len(rows)


CONTACT_COLUMNS = ["First Name", "Last Name", "Job Title", "Company Name", "Source URL", "Associated Deals"]


def contacts_rows(run: CompanyRun, conn: sqlite3.Connection, today: date | None = None) -> list[dict[str, str]]:
    """One row per visible (non-stale) contact linked to an approved opportunity; the deals column names
    those opportunities' deals as hubspot_rows does. Agencies and unlinked contacts are not exported."""
    approved = approved_ids(conn, run.meta.run_id)
    deals = {o.id: f"{run.company.name} — {o.title}" for o in run.opportunities if o.id in approved}
    signals = {s.id: s for s in run.signals}
    rows = []
    for c in visible_contacts(run.contacts, today or date.today()):
        linked = [deals[i] for i in c.opportunity_ids if i in deals]
        if not linked:
            continue
        first, _, last = c.name.rpartition(" ")  # the last token is the last name
        if not first:
            first, last = last, ""
        url = next((signals[i].source.url for i in c.signal_ids
                    if i in signals and not is_weak_source(signals[i].source.url)), "")
        rows.append({"First Name": first, "Last Name": last, "Job Title": c.title,
                     "Company Name": run.company.name, "Source URL": url, "Associated Deals": "; ".join(linked)})
    return rows


def contacts_to_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CONTACT_COLUMNS)
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def write_hubspot_contacts_csv(run_ids: list[str], conn: sqlite3.Connection, path: Path) -> int:
    """Write contacts of approved opportunities from these runs to path; returns the number of rows."""
    rows = [row for rid in run_ids for row in contacts_rows(storage.load_run(conn, rid), conn)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contacts_to_csv(rows), encoding="utf-8")
    return len(rows)
