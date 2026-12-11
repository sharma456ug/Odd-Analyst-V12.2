from datetime import datetime, timezone

from app import main, worker


def test_backfill_is_bounded_resumable_and_stores_only_finished(monkeypatch, tmp_path):
    db_path = tmp_path / "history.sqlite3"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(main, "APP_ENV", "test")
    monkeypatch.setattr(main, "TURSO_DATABASE_URL", "")
    monkeypatch.setattr(main, "TURSO_AUTH_TOKEN", "")
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "offline-test-token")
    main.init_db()

    calls = []

    def fake_fetch(token, date_from, date_to):
        calls.append((date_from, date_to))
        base = int(date_from[-2:])
        return [
            {
                "id": 990000 + base,
                "utcDate": f"{date_from}T12:00:00Z",
                "status": "FINISHED",
                "competition": {"code": "TST"},
                "homeTeam": {"name": "Home"},
                "awayTeam": {"name": "Away"},
                "score": {"fullTime": {"home": 2, "away": 1}},
            },
            {
                "id": 991000 + base,
                "utcDate": f"{date_from}T14:00:00Z",
                "status": "SCHEDULED",
                "competition": {"code": "TST"},
                "homeTeam": {"name": "Future Home"},
                "awayTeam": {"name": "Future Away"},
                "score": {"fullTime": {"home": None, "away": None}},
            },
        ]

    monkeypatch.setattr(worker, "fetch_matches", fake_fetch)
    first = worker.backfill_completed_history("2020-01-01", max_windows=1, window_days=7)
    assert first["windows_processed"] == 1
    assert first["status"] == "partial"
    assert first["completed_results_inserted"] == 1
    assert calls == [("2020-01-01", "2020-01-07")]

    second = worker.backfill_completed_history("2020-01-01", max_windows=1, window_days=7)
    assert second["windows_processed"] == 1
    assert calls[-1] == ("2020-01-08", "2020-01-14")

    with main.db() as conn:
        rows = conn.execute(
            "SELECT match_id, status FROM fixtures ORDER BY match_id"
        ).fetchall()
        cursor = conn.execute(
            "SELECT next_date FROM history_backfill_state WHERE id=1"
        ).fetchone()["next_date"]
    assert len(rows) == 2
    assert all(row["status"] == "FINISHED" for row in rows)
    assert cursor == "2020-01-15"


def test_backfill_rejects_unbounded_work(monkeypatch):
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "offline-test-token")
    try:
        worker.backfill_completed_history("2020-01-01", max_windows=6)
    except ValueError as exc:
        assert "max_windows" in str(exc)
    else:
        raise AssertionError("max_windows > 5 must be rejected")


def test_backfill_validates_start_date():
    try:
        worker.backfill_completed_history("not-a-date")
    except ValueError as exc:
        assert "YYYY-MM-DD" in str(exc)
    else:
        raise AssertionError("invalid date must be rejected")
