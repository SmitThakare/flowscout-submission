import sqlite3
import threading
from pathlib import Path

from flowscout.config import DB_PATH
from flowscout.models import CompanyRun, RunMeta

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, company TEXT NOT NULL, segment TEXT NOT NULL,
  run_at TEXT NOT NULL, meta_json TEXT NOT NULL, run_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, opportunity_id TEXT NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('approve','reject')),
  reason TEXT NOT NULL DEFAULT '', reviewer TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE TABLE IF NOT EXISTS catalog_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, built_at TEXT NOT NULL, catalog_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS labels (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, run_id TEXT NOT NULL, item_key TEXT NOT NULL,
  value INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE TABLE IF NOT EXISTS judge_verdicts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, judge TEXT NOT NULL, run_id TEXT NOT NULL, item_key TEXT NOT NULL,
  value INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE TABLE IF NOT EXISTS watchlist (
  company TEXT PRIMARY KEY, domain TEXT NOT NULL, added_at TEXT NOT NULL, last_checked TEXT);
CREATE TABLE IF NOT EXISTS watch_items (
  company TEXT NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', date TEXT,
  first_seen TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('baseline','new','handled')),
  PRIMARY KEY (company, kind, url));
CREATE TABLE IF NOT EXISTS watch_suggestions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, company TEXT NOT NULL, created_at TEXT NOT NULL,
  item_count INTEGER NOT NULL, est_cost REAL NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','approved','dismissed')), decided_at TEXT, job_id TEXT);
"""

# One connection is shared across threads (web threadpool, research workers).
# sqlite3 transactions are per-connection, so every function that touches a
# connection holds this lock to keep each statement/transaction atomic.
LOCK = threading.RLock()


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Cross-thread use is allowed; callers must hold LOCK (all functions below do).
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with LOCK:
        conn.executescript(SCHEMA)
        _migrate(conn)
    return conn


# Columns added after the first release: (table, column, declaration). Added in place; old rows get NULL.
MIGRATIONS = [
    ("reviews", "grade", "INTEGER CHECK (grade BETWEEN 0 AND 3)"),  # 0-3 relevance grade for nDCG
    ("reviews", "reason_code", "TEXT"),
]


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, decl in MIGRATIONS:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            with conn:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def save_run(conn: sqlite3.Connection, run: CompanyRun) -> None:
    m = run.meta
    with LOCK, conn:
        conn.execute(
            "INSERT INTO runs (run_id, company, segment, run_at, meta_json, run_json) "
            "VALUES (?,?,?,?,?,?)",
            (m.run_id, m.company, m.segment, m.run_at.isoformat(),
             m.model_dump_json(), run.model_dump_json()))


def update_run(conn: sqlite3.Connection, run: CompanyRun) -> None:
    """Replace a saved run in place (same run_id, so reviews stay attached). Unknown run_id raises KeyError."""
    m = run.meta
    with LOCK, conn:
        cur = conn.execute("UPDATE runs SET meta_json=?, run_json=? WHERE run_id=?",
                           (m.model_dump_json(), run.model_dump_json(), m.run_id))
    if cur.rowcount == 0:
        raise KeyError(m.run_id)


def load_run(conn: sqlite3.Connection, run_id: str) -> CompanyRun:
    with LOCK:
        row = conn.execute("SELECT run_json FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(run_id)
    return CompanyRun.model_validate_json(row["run_json"])


def list_runs(conn: sqlite3.Connection, company: str | None = None) -> list[RunMeta]:
    sql, args = "SELECT meta_json FROM runs", ()
    if company is not None:
        sql, args = sql + " WHERE company=?", (company,)
    with LOCK:
        rows = conn.execute(sql + " ORDER BY run_at DESC, rowid DESC", args).fetchall()
    return [RunMeta.model_validate_json(r["meta_json"]) for r in rows]


def save_review(conn: sqlite3.Connection, run_id: str, opportunity_id: str,
                verdict: str, reason: str, reviewer: str, grade: int | None = None,
                reason_code: str | None = None) -> None:
    with LOCK, conn:
        conn.execute(
            "INSERT INTO reviews (run_id, opportunity_id, verdict, reason, reviewer, grade, reason_code) "
            "VALUES (?,?,?,?,?,?,?)", (run_id, opportunity_id, verdict, reason, reviewer, grade, reason_code))


def list_reviews(conn: sqlite3.Connection, run_id: str | None = None) -> list[dict]:
    sql, args = "SELECT * FROM reviews", ()
    if run_id is not None:
        sql, args = sql + " WHERE run_id=?", (run_id,)
    with LOCK:
        rows = conn.execute(sql + " ORDER BY id", args).fetchall()
    return [dict(r) for r in rows]


def save_catalog_version(conn: sqlite3.Connection, built_at: str, catalog_json: str) -> None:
    with LOCK, conn:
        conn.execute("INSERT INTO catalog_versions (built_at, catalog_json) VALUES (?,?)",
                     (built_at, catalog_json))
