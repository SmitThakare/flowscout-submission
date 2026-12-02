"""Watch mode: keep watched companies up to date for free, and ask before any paid re-run.

- `check` re-reads each watched company's free sources (YouTube feed, newsroom feed, Google News, spokespeople)
  through `free_sources._collect`: no model calls, no search budget, $0.
- The first check of a company records a baseline: only items dated after its saved plan count as new, so adding a
  company never floods the alerts with things the plan already covered.
- Items that are not in the baseline and not already cited in the company's latest saved plan are "new". New items
  open (or join) one pending suggestion per company: "re-research? about $X".
- Nothing paid ever starts from a check. A person approves a suggestion (watch page or CLI); only then does the
  caller-supplied `start` function launch the existing live run.
"""
import sqlite3
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timezone
from types import SimpleNamespace

from flowscout import storage
from flowscout.storage import LOCK

DEFAULT_COST = 4.00  # measured v2 full-profile cost per company (N=2)
KIND_WORDS = {"youtube": ("new video", "new videos"), "newsroom": ("newsroom post", "newsroom posts"),
              "news": ("press article", "press articles"), "people": ("people update", "people updates")}


class WatchError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _latest(conn: sqlite3.Connection, company: str):
    metas = storage.list_runs(conn, company=company)
    return storage.load_run(conn, metas[0].run_id) if metas else None


def add(conn: sqlite3.Connection, query: str) -> dict:
    """Watch a company that has a saved plan (its website comes from that plan)."""
    from flowscout.jobs import _find_saved  # same matching as the replay box: exact name, else whole words

    meta = _find_saved(SimpleNamespace(conn=conn), query)
    if meta is None:
        raise WatchError(f"No saved plan for '{query.strip()}'. Research it first, then watch it.")
    run = storage.load_run(conn, meta.run_id)
    if not run.company.domain:
        raise WatchError(f"The saved plan for {run.company.name} has no website, so there is nothing free to watch.")
    with LOCK, conn:
        conn.execute("INSERT INTO watchlist (company, domain, added_at) VALUES (?,?,?) "
                     "ON CONFLICT(company) DO UPDATE SET domain=excluded.domain",
                     (meta.company, run.company.domain, _now()))
    return {"company": meta.company, "domain": run.company.domain}


def remove(conn: sqlite3.Connection, company: str) -> bool:
    with LOCK, conn:
        return conn.execute("DELETE FROM watchlist WHERE company=?", (company,)).rowcount > 0


def watchlist(conn: sqlite3.Connection) -> list[dict]:
    with LOCK:
        return [dict(r) for r in conn.execute("SELECT * FROM watchlist ORDER BY company").fetchall()]


def items(conn: sqlite3.Connection, company: str, status: str = "new") -> list[dict]:
    with LOCK:
        rows = conn.execute("SELECT * FROM watch_items WHERE company=? AND status=? "
                            "ORDER BY date DESC, first_seen DESC", (company, status)).fetchall()
    return [dict(r) for r in rows]


def suggestions(conn: sqlite3.Connection, status: str | None = "pending") -> list[dict]:
    sql, args = "SELECT * FROM watch_suggestions", ()
    if status:
        sql, args = sql + " WHERE status=?", (status,)
    with LOCK:
        rows = conn.execute(sql + " ORDER BY id DESC", args).fetchall()
    return [dict(r) for r in rows]


def _check_one(conn: sqlite3.Connection, entry: dict, today: date, collect: Callable) -> dict:
    run = _latest(conn, entry["company"])
    if run is None:
        raise WatchError("its saved plan was deleted")
    errors: list[str] = []
    found = [f for f in collect(run.company, today, errors) if (f.get("item") or {}).get("url")]
    baseline = entry["last_checked"] is None
    with LOCK:
        known = {r["url"] for r in conn.execute("SELECT url FROM watch_items WHERE company=?", (entry["company"],))}
    known |= {s.source.url for s in run.signals}
    plan_day = run.meta.run_at.date()
    new: list[dict] = []
    with LOCK, conn:
        for f in found:
            it = f["item"]
            if it["url"] in known:
                continue
            known.add(it["url"])
            # First check: only items dated after the saved plan are news; older and undated ones are the baseline.
            fresh = not baseline or (it.get("date") is not None and it["date"] > plan_day)
            row = {"company": entry["company"], "kind": f["kind"], "url": it["url"],
                   "title": (it.get("title") or "")[:300], "date": it["date"].isoformat() if it.get("date") else None,
                   "first_seen": _now(), "status": "new" if fresh else "baseline"}
            conn.execute("INSERT OR IGNORE INTO watch_items VALUES (:company,:kind,:url,:title,:date,:first_seen,"
                         ":status)", row)
            if fresh:
                new.append(row)
        conn.execute("UPDATE watchlist SET last_checked=? WHERE company=?", (_now(), entry["company"]))
    suggestion = _suggest(conn, entry["company"], run.meta.cost_usd or DEFAULT_COST) if new else None
    return {"company": entry["company"], "baseline": baseline, "new": new, "suggestion": suggestion,
            "error": None, "notes": errors}


def _suggest(conn: sqlite3.Connection, company: str, est_cost: float) -> dict:
    """One pending suggestion per company; later new items join it."""
    count = len(items(conn, company, "new"))
    with LOCK, conn:
        row = conn.execute("SELECT id FROM watch_suggestions WHERE company=? AND status='pending'",
                           (company,)).fetchone()
        if row:
            conn.execute("UPDATE watch_suggestions SET item_count=? WHERE id=?", (count, row["id"]))
            sid = row["id"]
        else:
            sid = conn.execute("INSERT INTO watch_suggestions (company, created_at, item_count, est_cost, status) "
                               "VALUES (?,?,?,?, 'pending')", (company, _now(), count, round(est_cost, 2))).lastrowid
    return get_suggestion(conn, sid)


def check(conn: sqlite3.Connection, today: date | None = None, collect: Callable | None = None) -> list[dict]:
    """Free check of every watched company. Never starts a paid run. One company failing never stops the rest."""
    if collect is None:
        from flowscout.nodes.free_sources import _collect as collect
    today = today or date.today()
    results = []
    for entry in watchlist(conn):
        try:
            results.append(_check_one(conn, entry, today, collect))
        except Exception as exc:  # noqa: BLE001 - report it and move on to the next company
            results.append({"company": entry["company"], "baseline": False, "new": [], "suggestion": None,
                            "error": f"{type(exc).__name__}: {exc}", "notes": []})
    return results


def get_suggestion(conn: sqlite3.Connection, suggestion_id: int) -> dict:
    with LOCK:
        row = conn.execute("SELECT * FROM watch_suggestions WHERE id=?", (suggestion_id,)).fetchone()
    if row is None:
        raise WatchError(f"No suggestion #{suggestion_id}.")
    return dict(row)


def _close(conn: sqlite3.Connection, suggestion_id: int, status: str, job_id: str | None = None) -> dict:
    s = get_suggestion(conn, suggestion_id)
    if s["status"] != "pending":
        raise WatchError(f"Suggestion #{suggestion_id} is not pending (it was {s['status']}).")
    with LOCK, conn:
        conn.execute("UPDATE watch_suggestions SET status=?, decided_at=?, job_id=? WHERE id=?",
                     (status, _now(), job_id, suggestion_id))
        conn.execute("UPDATE watch_items SET status='handled' WHERE company=? AND status='new'", (s["company"],))
    return get_suggestion(conn, suggestion_id)


def dismiss(conn: sqlite3.Connection, suggestion_id: int) -> dict:
    return _close(conn, suggestion_id, "dismissed")


def approve(conn: sqlite3.Connection, suggestion_id: int, start: Callable[[str], str | None]):
    """A person said yes: start the paid re-run through `start(company)` and close the suggestion."""
    s = get_suggestion(conn, suggestion_id)
    if s["status"] != "pending":
        raise WatchError(f"Suggestion #{suggestion_id} is not pending (it was {s['status']}).")
    job_id = start(s["company"])
    _close(conn, suggestion_id, "approved", job_id=str(job_id) if job_id else None)
    return job_id


def describe(conn: sqlite3.Connection, s: dict) -> str:
    """'1 new video, 1 press article' from the suggestion's open items (falls back to the stored count)."""
    counts = Counter(i["kind"] for i in items(conn, s["company"], "new"))
    if not counts:
        return f"{s['item_count']} new item{'s' if s['item_count'] != 1 else ''}"
    return ", ".join(f"{n} {KIND_WORDS.get(k, (k, k))[n != 1]}" for k, n in
                     sorted(counts.items(), key=lambda kv: list(KIND_WORDS).index(kv[0]) if kv[0] in KIND_WORDS else 9))


def alert_text(s: dict, conn: sqlite3.Connection | None = None, base_url: str = "") -> str:
    what = describe(conn, s) if conn is not None else f"{s['item_count']} new items"
    return (f"{s['company']}: {what} since the last plan. Re-research? About ${s['est_cost']:.2f}. "
            f"Approve or dismiss at {base_url}/watch (nothing runs until someone approves).")
