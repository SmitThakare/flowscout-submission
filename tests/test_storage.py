import sqlite3
from datetime import datetime, timezone

import pytest

from flowscout.models import Company, CompanyRun, RunMeta
from flowscout.storage import (connect, list_reviews, list_runs, load_run,
                               save_review, save_run)


def make_run(run_id="r1", company="Navimow", minute=0):
    return CompanyRun(
        meta=RunMeta(run_id=run_id, company=company, segment="consumer",
                     run_at=datetime(2026, 11, 22, 10, minute, tzinfo=timezone.utc)),
        company=Company(input=company, name=company, domain=None, parent=None, segment="consumer"),
        signals=[], touchpoints=[], opportunities=[],
    )


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    yield c
    c.close()


def test_save_and_load_run(conn):
    run = make_run()
    save_run(conn, run)
    assert load_run(conn, "r1") == run
    save_run(conn, make_run("r2", "Other", 5))
    metas = list_runs(conn)
    assert [m.run_id for m in metas] == ["r2", "r1"]
    assert [m.run_id for m in list_runs(conn, company="Navimow")] == ["r1"]


def test_save_run_twice_raises(conn):
    save_run(conn, make_run())
    with pytest.raises(sqlite3.IntegrityError):
        save_run(conn, make_run())


def test_reviews_roundtrip(conn):
    save_review(conn, "r1", "o1", "approve", "good", "sam")
    save_review(conn, "r2", "o2", "reject", "weak", "sam")
    assert len(list_reviews(conn)) == 2
    rows = list_reviews(conn, "r1")
    assert len(rows) == 1 and rows[0]["verdict"] == "approve" and rows[0]["reviewer"] == "sam"
    with pytest.raises(sqlite3.IntegrityError):
        save_review(conn, "r1", "o1", "maybe", "", "sam")


def test_concurrent_save_review_on_one_connection(conn):
    import threading

    n, errors = 8, []

    def worker(i):
        try:
            save_review(conn, "r1", f"o{i}", "approve", "", f"t{i}")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(r["opportunity_id"] for r in list_reviews(conn, "r1")) == sorted(f"o{i}" for i in range(n))


def test_storage_lock_is_reentrant_rlock():
    import threading

    from flowscout import storage
    assert isinstance(storage.LOCK, type(threading.RLock()))
