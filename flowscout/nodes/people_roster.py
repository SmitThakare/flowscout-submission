"""people_roster (Stage A): the company's people, built once per run after account_intel. No model call.

Public people come from account_intel's contacts (allowed public sources only). Each configured provider (Apollo People
Search, no credits) is asked once per owner role, by company domain + title keywords + seniority; a failing call is
recorded in errors and the run continues with what it has. See flowscout/roster.py for unmasking and confidence.
"""
from datetime import date

from flowscout.roster import build_roster, same_org

MIN_PEOPLE = 5  # fewer from the company's domain: also try its group domain

# owner role -> title keywords (flowscout/owners.py)
APOLLO_QUERIES: list[list[str]] = [
    ["dealer", "channel", "distributor", "retail", "trade marketing", "director of sales"],
    ["e-commerce", "ecommerce", "digital", "online", "growth", "social media"],
    ["events", "brand", "sponsorship", "partnerships", "communications"],
    ["product marketing", "product manager", "product management"],
    ["marketing operations", "crm", "martech"],
    ["general manager", "managing director", "country manager", "marketing director", "head of marketing"],
]
SENIORITIES = ["owner", "founder", "c_suite", "partner", "vp", "head", "director", "manager"]


def earlier_public_people(conn, domain: str | None, today: date) -> list:
    """Public people from earlier saved runs of the same company (same domain): their roster entries, and for runs
    saved before rosters existed, their contacts with an allowed quoted source. Apollo-only people are never carried."""
    if conn is None or not domain:
        return []
    from flowscout import storage
    from flowscout.models import RosterPerson
    from flowscout.people import person_evidence
    out = []
    for meta in storage.list_runs(conn):  # newest first
        try:
            run = storage.load_run(conn, meta.run_id)
        except Exception:  # noqa: BLE001 - an unreadable old run is skipped
            continue
        if (run.company.domain or "").lower() != domain.lower():
            continue
        out += [p for p in run.roster if p.provider != "apollo"]
        by_id = {s.id: s for s in run.signals}
        for c in run.contacts:
            if c.stale or c.partner or c.buying_role == "agency":
                continue
            ev = person_evidence(c, by_id, domain, today)
            if ev is not None:
                out.append(RosterPerson(name=c.name, title=c.title, region=c.region, source_url=ev["url"],
                                        source_date=ev["date"], provider="public", confidence=ev["confidence"],
                                        quote=ev["quote"]))
    seen, uniq = set(), []
    for p in out:
        if p.name.lower() not in seen:
            seen.add(p.name.lower())
            uniq.append(p)
    return uniq


def people_roster(state, deps, today: date | None = None) -> dict:
    today = today or date.today()
    company = state.get("company")
    domain = company.domain if company else None
    errors = list(state.get("errors") or [])
    found, notes = [], []
    provs = (getattr(deps, "people_providers", None) or []) if domain else []
    root = domain.lower().removeprefix("www.").split(".")[0] if domain else ""
    # a group's people are often listed under its group domain (husqvarna.com: 2 people; husqvarnagroup.com: 25)
    for d in [domain] + ([f"{root}group.com"] if root and not root.endswith("group") else []):
        if found and d != domain and len(found) >= MIN_PEOPLE:
            break
        for prov in provs:
            for titles in APOLLO_QUERIES:
                try:
                    found += prov.people(d, titles, SENIORITIES)
                except Exception as e:  # noqa: BLE001 - enrichment is optional
                    notes.append(f"people_roster:{prov.name}:{type(e).__name__}: {str(e)[:120]}")
    seen, apollo = set(), []
    name = company.name if company else None
    for p in found:
        key = (p.name.lower(), p.title.lower())
        if key not in seen and same_org(p.org, name, domain):
            seen.add(key)
            apollo.append(p)
    by_id = {s.id: s for s in state.get("signals") or []}
    roster = build_roster(state.get("contacts") or [], by_id, domain, apollo, today,
                          company=company.name if company else None,
                          known=earlier_public_people(getattr(deps, "conn", None), domain, today))
    out: dict = {"roster": roster}
    if notes:
        out["errors"] = errors + list(dict.fromkeys(notes))
    return out
