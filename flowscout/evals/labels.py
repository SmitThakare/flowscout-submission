"""Human labels and saved judge verdicts, for judge calibration (TPR, TNR, Cohen's kappa).

Labels are given on /evals/label (claim–URL pairs: supported or not; buying-committee roles: fits or not). Judges'
verdicts are saved by `make eval`, keyed the same way, so labels added later are scored against them without paying
for the judges again. The latest label or verdict per item wins.
"""
import hashlib
import sqlite3

from flowscout.evals.claims import claims
from flowscout.evals.stats import tpr_tnr_kappa
from flowscout.models import CompanyRun
from flowscout.storage import LOCK


def claim_key(run_id: str, opp_id: str, sentence: str, url: str) -> str:
    return hashlib.sha1(f"{run_id}|{opp_id}|{sentence}|{url}".encode()).hexdigest()[:16]


def save_label(conn: sqlite3.Connection, kind: str, run_id: str, key: str, value: bool) -> None:
    with LOCK, conn:
        conn.execute("INSERT INTO labels (kind, run_id, item_key, value) VALUES (?,?,?,?)",
                     (kind, run_id, key, int(value)))


def labels(conn: sqlite3.Connection, kind: str) -> dict[str, bool]:
    with LOCK:
        rows = conn.execute("SELECT item_key, value FROM labels WHERE kind=? ORDER BY id", (kind,)).fetchall()
    return {r["item_key"]: bool(r["value"]) for r in rows}


def save_verdict(conn: sqlite3.Connection, judge: str, run_id: str, key: str, value: bool) -> None:
    with LOCK, conn:
        conn.execute("INSERT INTO judge_verdicts (judge, run_id, item_key, value) VALUES (?,?,?,?)",
                     (judge, run_id, key, int(value)))


def verdicts(conn: sqlite3.Connection, judge: str) -> dict[str, bool]:
    with LOCK:
        rows = conn.execute("SELECT item_key, value FROM judge_verdicts WHERE judge=? ORDER BY id", (judge,)).fetchall()
    return {r["item_key"]: bool(r["value"]) for r in rows}


def save_grade(conn: sqlite3.Connection, kind: str, run_id: str, key: str, value: int) -> None:
    with LOCK, conn:
        conn.execute("INSERT INTO labels (kind, run_id, item_key, value) VALUES (?,?,?,?)",
                     (kind, run_id, key, int(value)))


def grades(conn: sqlite3.Connection, kind: str) -> dict[str, int]:
    with LOCK:
        rows = conn.execute("SELECT item_key, value FROM labels WHERE kind=? ORDER BY id", (kind,)).fetchall()
    return {r["item_key"]: int(r["value"]) for r in rows}


def verdict_values(conn: sqlite3.Connection, judge: str) -> dict[str, int]:
    with LOCK:
        rows = conn.execute("SELECT item_key, value FROM judge_verdicts WHERE judge=? ORDER BY id", (judge,)).fetchall()
    return {r["item_key"]: int(r["value"]) for r in rows}


def email_key(run_id: str, opp_id: str, audience: str) -> str:
    return hashlib.sha1(f"email|{run_id}|{opp_id}|{audience}".encode()).hexdigest()[:16]


def emails_to_label(run: CompanyRun) -> list[dict]:
    """Every outreach email in rank order (older runs: their one email, as the buyer email)."""
    rank = {o.id: o for o in run.opportunities}
    out = []
    for k in sorted(run.rep_kits, key=lambda k: rank[k.opportunity_id].rank if k.opportunity_id in rank else 99):
        o = rank.get(k.opportunity_id)
        variants = [(e.audience, e.to_name or e.to_title or "", e.subject, e.body) for e in k.emails] or \
            [("economic_buyer", k.contact_name or "", k.email_subject, k.email_body)]
        for audience, to, subject, body in variants:
            out.append({"key": email_key(run.meta.run_id, k.opportunity_id, audience), "run_id": run.meta.run_id,
                        "opp_id": k.opportunity_id, "rank": o.rank if o else None, "title": o.title if o else "",
                        "audience": audience, "to": to, "subject": subject, "body": body})
    return out


def email_agreement(conn: sqlite3.Connection, judge: str = "sonnet-email") -> dict:
    """Your 1-5 email grades vs the email judge's mean score (rounded), on the emails both graded."""
    human, machine = grades(conn, "email_grade"), verdict_values(conn, judge)
    pairs = [(human[k], machine[k]) for k in human if k in machine]
    if not pairs:
        return {"n": 0, "human_mean": None, "judge_mean": None, "mean_abs_diff": None, "within_1": None}
    n = len(pairs)
    return {"n": n, "human_mean": sum(h for h, _ in pairs) / n, "judge_mean": sum(j for _, j in pairs) / n,
            "mean_abs_diff": sum(abs(h - j) for h, j in pairs) / n,
            "within_1": sum(abs(h - j) <= 1 for h, j in pairs) / n}


def calibration(conn: sqlite3.Connection, judge: str, kind: str = "claim") -> dict:
    human, machine = labels(conn, kind), verdicts(conn, judge)
    return tpr_tnr_kappa([(human[k], machine[k]) for k in human if k in machine])


def select_claims(conn: sqlite3.Connection, run_ids: list[str], n: int = 60, judge: str = "minicheck") -> list[dict]:
    """A balanced priority set: half the claims a verifier thinks are supported, half it doesn't, taken round-robin
    across runs so every run (and its mix of sources) is represented."""
    with LOCK:
        rows = conn.execute("SELECT run_id, item_key, value FROM judge_verdicts WHERE judge=? ORDER BY id",
                            (judge,)).fetchall()
    latest = {(r["run_id"], r["item_key"]): bool(r["value"]) for r in rows if r["run_id"] in run_ids}
    pools = {(rid, v): [k for (r, k), val in latest.items() if r == rid and val == v] for rid in run_ids
             for v in (True, False)}
    out: list[dict] = []
    for want in (True, False):
        picked, i = [], 0
        while len(picked) < n // 2 and any(i < len(pools[(rid, want)]) for rid in run_ids):
            for rid in run_ids:
                if i < len(pools[(rid, want)]) and len(picked) < n // 2:
                    picked.append({"run_id": rid, "key": pools[(rid, want)][i], "likely": want})
            i += 1
        out += picked
    return out


def save_label_set(conn: sqlite3.Connection, label_set: dict) -> None:
    import json
    with LOCK, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS label_set (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        conn.execute("DELETE FROM label_set")
        conn.execute("INSERT INTO label_set (body) VALUES (?)", (json.dumps(label_set),))


def load_label_set(conn: sqlite3.Connection) -> dict:
    import json
    with LOCK:
        conn.execute("CREATE TABLE IF NOT EXISTS label_set (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        row = conn.execute("SELECT body FROM label_set ORDER BY id DESC LIMIT 1").fetchone()
    return json.loads(row["body"]) if row else {"claims": [], "ideas": []}


def claims_to_label(run: CompanyRun) -> list[dict]:
    """One claim–URL pair per cited source of each claim (the unit the judges score: its first cited source)."""
    out = []
    for c in claims(run):
        if c.sources:
            s = c.sources[0]
            out.append({"key": claim_key(run.meta.run_id, c.opp_id, c.sentence, s.url), "rank": c.opp_rank,
                        "sentence": c.sentence, "url": s.url, "quote": s.quote})
    return out


def roles_to_label(run: CompanyRun) -> list[dict]:
    out = []
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        for r in o.buying_committee:
            out.append({"key": hashlib.sha1(f"{run.meta.run_id}|{o.id}|{r.role}|{r.title}".encode()).hexdigest()[:16],
                        "rank": o.rank, "idea": o.title, "role": r.role.replace("_", " "), "title": r.title})
    return out
