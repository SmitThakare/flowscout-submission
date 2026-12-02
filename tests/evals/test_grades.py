"""0-3 grades and reason codes on reviews: a migration that keeps old rows, validation, and the review form."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from flowscout import service, storage
from flowscout.cache import PageCache
from flowscout.deps import Deps
from flowscout.segments import load_active_segment
from flowscout.web.app import create_app
from tests.fakes import FakeLLM
from tests.test_account_page import account_run

OLD_REVIEWS = """CREATE TABLE reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, opportunity_id TEXT NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('approve','reject')),
  reason TEXT NOT NULL DEFAULT '', reviewer TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));"""


def test_connect_migrates_an_old_reviews_table_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript(OLD_REVIEWS)
    raw.execute("INSERT INTO reviews (run_id, opportunity_id, verdict) VALUES ('r', 'o1', 'approve')")
    raw.commit()
    raw.close()
    conn = storage.connect(path)
    conn2 = storage.connect(path)  # connecting again is a no-op
    [row] = storage.list_reviews(conn2)
    assert row["verdict"] == "approve" and row["grade"] is None and row["reason_code"] is None
    conn.close()
    conn2.close()


@pytest.fixture
def deps(tmp_path):
    conn = storage.connect(tmp_path / "t.db")
    storage.save_run(conn, account_run())
    yield Deps(llm=FakeLLM(), conn=conn, cache=PageCache(tmp_path / "c"), catalog=None, segment=load_active_segment())
    conn.close()


def test_review_with_a_grade_and_reason_code_is_saved_and_validated(deps):
    opp = account_run().opportunities[0].id
    service.review_opportunity("navimow-1", opp, "approve", "", "smit", deps, grade=3, reason_code="good")
    service.review_opportunity("navimow-1", opp, "reject", "", "smit", deps)  # grade stays optional
    rows = storage.list_reviews(deps.conn, "navimow-1")
    assert [(r["grade"], r["reason_code"]) for r in rows] == [(3, "good"), (None, None)]
    with pytest.raises(ValueError, match="grade"):
        service.review_opportunity("navimow-1", opp, "approve", "", "x", deps, grade=4)
    with pytest.raises(ValueError, match="reason"):
        service.review_opportunity("navimow-1", opp, "approve", "", "x", deps, grade=2, reason_code="vibes")


def test_review_form_offers_grades_and_reason_codes_and_saves_them(deps):
    opp = account_run().opportunities[0].id
    with TestClient(create_app(deps)) as c:
        page = c.get("/runs/navimow-1").text
        assert 'name="grade"' in page and 'value="not_current"' in page
        r = c.post(f"/runs/navimow-1/opportunities/{opp}/review",
                   content="verdict=reject&grade=1&reason_code=not_current&reviewer=smit",
                   headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
        assert r.status_code == 303
        bad = c.post(f"/runs/navimow-1/opportunities/{opp}/review", content="verdict=reject&grade=9",
                     headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
        assert bad.status_code == 400
    assert storage.list_reviews(deps.conn)[-1]["grade"] == 1
