import pytest

from app import main, worker


def test_grading_scores_completed_predictions_once(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "grading.sqlite3")
    monkeypatch.setattr(main, "APP_ENV", "test")
    monkeypatch.setattr(main, "TURSO_DATABASE_URL", "")
    monkeypatch.setattr(main, "TURSO_AUTH_TOKEN", "")
    main.init_db()

    with main.db() as conn:
        conn.execute(
            """INSERT INTO fixtures
               (match_id, competition_code, utc_date, status, home_team, away_team,
                home_score, away_score, source_updated_at, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (777001, "TST", "2026-01-01T12:00:00Z", "FINISHED",
             "Home", "Away", 2, 0, "source", "fetch"),
        )
        conn.execute(
            """INSERT INTO prediction_records
               (fixture_id, model_version, p_home, p_draw, p_away)
               VALUES (?, ?, ?, ?, ?)""",
            (777001, "0.1.0", 0.7, 0.2, 0.1),
        )

    first = worker.grade_completed_predictions()
    second = worker.grade_completed_predictions()
    assert first["graded_count"] == 1
    assert first["items"][0]["outcome"] == "HOME"
    assert first["items"][0]["brier_score"] == pytest.approx(
        ((0.7 - 1) ** 2 + (0.2 - 0) ** 2 + (0.1 - 0) ** 2) / 3
    )
    assert second["graded_count"] == 0

    with main.db() as conn:
        record = conn.execute(
            "SELECT actual_outcome, brier_score, graded_at FROM prediction_records WHERE fixture_id=?",
            (777001,),
        ).fetchone()
    assert record["actual_outcome"] == "HOME"
    assert record["graded_at"] is not None


def test_grading_limit_is_bounded():
    try:
        worker.grade_completed_predictions(limit=501)
    except ValueError as exc:
        assert "between 1 and 500" in str(exc)
    else:
        raise AssertionError("oversized grading batch must be rejected")
