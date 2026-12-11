import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

DB_FILE = Path(tempfile.gettempdir()) / "sniper-engine-v123-tests.sqlite3"
if DB_FILE.exists():
    DB_FILE.unlink()
os.environ["SNIPER_API_TOKEN"] = "test-token"
os.environ["APP_ENV"] = "test"
os.environ["SNIPER_DB_PATH"] = str(DB_FILE)
os.environ["SNIPER_WORKER_ENABLED"] = "false"

from app.main import app, db, init_db
from app.worker import normalize_match

init_db()
AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health_is_public_and_minimal(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert "database" not in response.json()


def test_private_endpoints_require_auth(client):
    assert client.get("/api/v1/status").status_code == 401


def test_settings_are_safe_by_default(client):
    response = client.get("/api/v1/settings", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["autopilot_enabled"] is False
    assert response.json()["worker_enabled"] is False


def test_autopilot_cannot_be_enabled_without_worker(client):
    response = client.patch(
        "/api/v1/settings",
        headers=AUTH,
        json={"autopilot_enabled": True},
    )
    assert response.status_code == 409


def test_job_ledger_is_idempotent(client):
    payload = {"idempotency_key": "test-job-0001", "job_type": "collect_fixtures"}
    first = client.post("/api/v1/jobs", headers=AUTH, json=payload)
    second = client.post("/api/v1/jobs", headers=AUTH, json=payload)
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["id"] == second.json()["id"]


def test_invalid_job_type_is_rejected(client):
    response = client.post(
        "/api/v1/jobs",
        headers=AUTH,
        json={"idempotency_key": "test-job-0002", "job_type": "place_bet"},
    )
    assert response.status_code == 422


def test_status_reports_execution_disabled(client):
    response = client.get("/api/v1/status", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["execution"]["real_money_betting"] == "disabled"


def test_fixture_normalization():
    item = {
        "id": 123,
        "utcDate": "2026-12-10T18:00:00Z",
        "status": "SCHEDULED",
        "competition": {"code": "PL"},
        "homeTeam": {"name": "Home FC"},
        "awayTeam": {"name": "Away FC"},
        "score": {"fullTime": {"home": None, "away": None}},
        "lastUpdated": "2026-12-10T06:00:00Z",
    }
    row = normalize_match(item, "2026-12-10T07:00:00+00:00")
    assert row is not None
    assert row[0] == 123
    assert row[1] == "PL"
    assert row[6] is None and row[7] is None


def test_fixture_normalization_rejects_incomplete_payload():
    assert normalize_match({"id": "bad"}, "now") is None


def test_fixture_list_is_authenticated_and_bounded(client):
    from app.main import db
    with db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO fixtures
               (match_id, competition_code, utc_date, status, home_team, away_team,
                home_score, away_score, source_updated_at, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (987654, "PL", "2026-12-11T18:00:00Z", "SCHEDULED",
             "Test Home", "Test Away", None, None, "2026-12-10T00:00:00Z",
             "2026-12-10T00:00:00Z"),
        )
    assert client.get("/api/v1/fixtures").status_code == 401
    response = client.get("/api/v1/fixtures?date_from=2026-12-11&limit=999", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["items"][0]["match_id"] == 987654


def test_fixture_date_filter_rejects_invalid_date(client):
    response = client.get("/api/v1/fixtures?date_from=not-a-date", headers=AUTH)
    assert response.status_code == 400


def test_dashboard_summary_counts_fixtures(client):
    response = client.get("/api/v1/summary", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["fixtures_total"] >= 1


def test_worker_skips_without_provider_call_when_autopilot_off():
    from app.worker import collect_fixtures
    result = collect_fixtures()
    assert result["status"] == "skipped"
    assert "no provider request" in result["reason"]


def test_production_database_fails_closed_without_turso(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "TURSO_DATABASE_URL", "")
    monkeypatch.setattr(main, "TURSO_AUTH_TOKEN", "")
    with pytest.raises(RuntimeError, match="Production requires a remote Turso"):
        main._connect()


def test_partial_turso_credentials_fail_closed(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "APP_ENV", "test")
    monkeypatch.setattr(main, "TURSO_DATABASE_URL", "libsql://example.turso.io")
    monkeypatch.setattr(main, "TURSO_AUTH_TOKEN", "")
    with pytest.raises(RuntimeError, match="Both TURSO_DATABASE_URL"):
        main._connect()


def test_fixture_worker_persists_and_deduplicates_with_mock_provider(monkeypatch):
    from app import main, worker
    from datetime import datetime, timezone

    monkeypatch.setattr(worker, "WORKER_ENABLED", True)
    match_id = 7654321
    fixture = {
        "id": match_id,
        "utcDate": datetime.now(timezone.utc).isoformat(),
        "status": "SCHEDULED",
        "competition": {"code": "PL"},
        "homeTeam": {"name": "Mock Home"},
        "awayTeam": {"name": "Mock Away"},
        "score": {"fullTime": {"home": None, "away": None}},
        "lastUpdated": datetime.now(timezone.utc).isoformat(),
    }
    with main.db() as conn:
        conn.execute("UPDATE system_settings SET autopilot_enabled=1 WHERE id=1")
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "offline-test-token")
    monkeypatch.setattr(worker, "fetch_matches", lambda token, date_from, date_to: [fixture])

    first = worker.collect_fixtures()
    assert first["status"] == "succeeded"
    assert first["inserted"] == 1

    second = worker.collect_fixtures()
    assert second["status"] == "skipped"

    with main.db() as conn:
        stored = conn.execute(
            "SELECT home_team, away_team FROM fixtures WHERE match_id=?", (match_id,)
        ).fetchone()
        conn.execute("UPDATE system_settings SET autopilot_enabled=0 WHERE id=1")
    assert stored["home_team"] == "Mock Home"
    assert stored["away_team"] == "Mock Away"


def test_live_readiness_checks_database_without_claiming_production_ready(client):
    response = client.get("/api/v1/readiness/live", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["database"] == "connected"
    assert body["engine"] == "sqlite"
    assert body["production_database"] is False
    assert body["production_ready"] is False


def test_live_readiness_is_authenticated(client):
    assert client.get("/api/v1/readiness/live").status_code == 401


def test_fixture_worker_stays_disabled_even_if_database_flag_is_stale(monkeypatch):
    from app import main, worker

    monkeypatch.setattr(worker, "WORKER_ENABLED", False)
    with main.db() as conn:
        conn.execute("UPDATE system_settings SET autopilot_enabled=1 WHERE id=1")
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "must-not-be-used")

    def forbidden_provider_call(*args, **kwargs):
        raise AssertionError("provider must not be called while worker is disabled")

    monkeypatch.setattr(worker, "fetch_matches", forbidden_provider_call)
    result = worker.collect_fixtures()

    assert result["status"] == "skipped"
    assert "worker is disabled" in result["reason"]
    assert "no provider request" in result["reason"]
    with main.db() as conn:
        conn.execute("UPDATE system_settings SET autopilot_enabled=0 WHERE id=1")


def test_fixture_worker_does_not_reclaim_an_already_running_hourly_job(monkeypatch):
    from app import main, worker
    from datetime import datetime, timezone

    monkeypatch.setattr(worker, "WORKER_ENABLED", True)
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "must-not-be-used")
    now = datetime.now(timezone.utc)
    key = f"fixture-sync:{now.strftime('%Y%m%d%H')}"
    with main.db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO job_ledger
               (idempotency_key, job_type, state, detail)
               VALUES (?, 'collect_fixtures', 'running', 'claimed by another worker')""",
            (key,),
        )

    def forbidden_provider_call(*args, **kwargs):
        raise AssertionError("an already-running job must not call the provider again")

    monkeypatch.setattr(worker, "fetch_matches", forbidden_provider_call)
    result = worker.collect_fixtures()

    assert result["status"] == "skipped"
    assert "already claimed" in result["reason"] or "claim could not be verified" in result["reason"]
    with main.db() as conn:
        conn.execute("DELETE FROM job_ledger WHERE idempotency_key=?", (key,))



def test_job_ledger_retention_preserves_active_jobs():
    prefix = "retention-regression-"
    active_key = prefix + "old-active"
    with db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO job_ledger
               (idempotency_key, job_type, state, detail)
               VALUES (?, 'collect_fixtures', 'running', 'must be retained')""",
            (active_key,),
        )
        for index in range(5001):
            conn.execute(
                """INSERT OR REPLACE INTO job_ledger
                   (idempotency_key, job_type, state, detail)
                   VALUES (?, 'collect_fixtures', 'succeeded', 'terminal history')""",
                (f"{prefix}terminal-{index}",),
            )

    init_db()

    with db() as conn:
        active = conn.execute(
            "SELECT state FROM job_ledger WHERE idempotency_key=?", (active_key,)
        ).fetchone()
        terminal_count = conn.execute(
            """SELECT COUNT(*) AS n FROM job_ledger
               WHERE idempotency_key LIKE ? AND state IN ('succeeded','failed','skipped')""",
            (prefix + "terminal-%",),
        ).fetchone()["n"]

    assert active is not None
    assert active["state"] == "running"
    assert terminal_count == 5000



def test_job_claim_does_not_steal_a_fresh_running_lease():
    from app import main, worker

    with main.db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO job_ledger
               (idempotency_key, job_type, state, attempts, detail)
               VALUES ('lease-fresh-test', 'collect_fixtures', 'running', 1, 'active')"""
        )
        row = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='lease-fresh-test'"
        ).fetchone()
        claimed, reason, attempt_no = worker.claim_job(conn, row["id"], "second worker")
        stored = conn.execute(
            "SELECT state, attempts FROM job_ledger WHERE id=?", (row["id"],)
        ).fetchone()
        conn.execute("DELETE FROM incidents WHERE job_id=?", (row["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (row["id"],))

    assert claimed is False
    assert "lease has not expired" in reason
    assert stored["state"] == "running"
    assert stored["attempts"] == 1


def test_job_claim_recovers_stale_lease_with_bounded_attempt_increment():
    from app import main, worker

    with main.db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO job_ledger
               (idempotency_key, job_type, state, attempts, updated_at, detail)
               VALUES ('lease-stale-test', 'collect_fixtures', 'running', 1,
                       datetime('now', '-11 minutes'), 'worker crashed')"""
        )
        row = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='lease-stale-test'"
        ).fetchone()
        claimed, reason, attempt_no = worker.claim_job(conn, row["id"], "recovered lease")
        stored = conn.execute(
            "SELECT state, attempts FROM job_ledger WHERE id=?", (row["id"],)
        ).fetchone()
        conn.execute("DELETE FROM incidents WHERE job_id=?", (row["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (row["id"],))

    assert claimed is True
    assert reason is None
    assert stored["state"] == "running"
    assert stored["attempts"] == 2


def test_stale_job_at_retry_limit_is_closed_without_reclaim():
    from app import main, worker

    with main.db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO job_ledger
               (idempotency_key, job_type, state, attempts, updated_at, detail)
               VALUES ('lease-exhausted-test', 'collect_fixtures', 'running', 3,
                       datetime('now', '-11 minutes'), 'worker crashed repeatedly')"""
        )
        row = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='lease-exhausted-test'"
        ).fetchone()
        claimed, reason, attempt_no = worker.claim_job(conn, row["id"], "must not run")
        stored = conn.execute(
            "SELECT state, attempts, detail FROM job_ledger WHERE id=?", (row["id"],)
        ).fetchone()
        conn.execute("DELETE FROM incidents WHERE job_id=?", (row["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (row["id"],))

    assert claimed is False
    assert reason == "maximum worker attempts exhausted"
    assert stored["state"] == "failed"
    assert stored["attempts"] == 3
    assert "maximum worker attempts exhausted" in stored["detail"]


def test_job_attempt_schema_and_authenticated_history_endpoint(client):
    with db() as conn:
        conn.execute(
            """INSERT INTO job_ledger (idempotency_key, job_type, state, detail)
               VALUES ('attempt-api-test', 'collect_fixtures', 'failed', 'latest failure')"""
        )
        job = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='attempt-api-test'"
        ).fetchone()
        conn.execute(
            """INSERT INTO job_attempts
               (job_id, attempt_no, state, detail, finished_at)
               VALUES (?, 2, 'failed', 'second attempt failed', CURRENT_TIMESTAMP)""",
            (job["id"],),
        )
        conn.execute(
            """INSERT INTO job_attempts
               (job_id, attempt_no, state, detail, finished_at)
               VALUES (?, 1, 'failed', 'first attempt failed', CURRENT_TIMESTAMP)""",
            (job["id"],),
        )

    assert client.get(f"/api/v1/jobs/{job['id']}/attempts").status_code == 401
    response = client.get(f"/api/v1/jobs/{job['id']}/attempts", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert [item["attempt_no"] for item in body["items"]] == [1, 2]
    assert body["items"][0]["detail"] == "first attempt failed"
    jobs = client.get("/api/v1/jobs?limit=100", headers=AUTH)
    assert jobs.status_code == 200
    listed = next(item for item in jobs.json()["items"] if item["id"] == job["id"])
    assert listed["attempt_count"] == 2
    assert client.get("/api/v1/jobs/999999/attempts", headers=AUTH).status_code == 404
    with db() as conn:
        conn.execute("DELETE FROM job_attempts WHERE job_id=?", (job["id"],))
        conn.execute("DELETE FROM incidents WHERE job_id=?", (job["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (job["id"],))


def test_claim_creates_attempt_and_stale_reclaim_closes_previous_attempt():
    from app import main, worker

    with main.db() as conn:
        conn.execute(
            """INSERT INTO job_ledger
               (idempotency_key, job_type, state, attempts, detail)
               VALUES ('attempt-reclaim-test', 'collect_fixtures', 'queued', 0, 'queued')"""
        )
        row = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='attempt-reclaim-test'"
        ).fetchone()
        claimed, reason, attempt_no = worker.claim_job(conn, row["id"], "first run")
        assert claimed is True and reason is None and attempt_no == 1

        first = conn.execute(
            "SELECT state, attempt_no FROM job_attempts WHERE job_id=?",
            (row["id"],),
        ).fetchall()
        assert len(first) == 1
        assert first[0]["state"] == "running"

        conn.execute(
            "UPDATE job_ledger SET updated_at=datetime('now', '-11 minutes') WHERE id=?",
            (row["id"],),
        )
        claimed, reason, attempt_no = worker.claim_job(conn, row["id"], "retry after stale lease")
        assert claimed is True and reason is None and attempt_no == 2

        attempts = conn.execute(
            """SELECT attempt_no, state, detail FROM job_attempts
               WHERE job_id=? ORDER BY attempt_no""",
            (row["id"],),
        ).fetchall()
        conn.execute("DELETE FROM job_attempts WHERE job_id=?", (row["id"],))
        conn.execute("DELETE FROM incidents WHERE job_id=?", (row["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (row["id"],))

    assert [(item["attempt_no"], item["state"]) for item in attempts] == [
        (1, "failed"), (2, "running")
    ]
    assert "lease expired" in attempts[0]["detail"].lower()


def test_retry_exhaustion_closes_last_running_attempt():
    from app import main, worker

    with main.db() as conn:
        conn.execute(
            """INSERT INTO job_ledger
               (idempotency_key, job_type, state, attempts, updated_at, detail)
               VALUES ('attempt-exhausted-history', 'collect_fixtures', 'running', 3,
                       datetime('now', '-11 minutes'), 'worker crashed repeatedly')"""
        )
        row = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='attempt-exhausted-history'"
        ).fetchone()
        conn.execute(
            """INSERT INTO job_attempts (job_id, attempt_no, state, detail)
               VALUES (?, 3, 'running', 'third attempt')""",
            (row["id"],),
        )
        claimed, reason, attempt_no = worker.claim_job(conn, row["id"], "must not run")
        attempt = conn.execute(
            "SELECT state, detail, finished_at FROM job_attempts WHERE job_id=? AND attempt_no=3",
            (row["id"],),
        ).fetchone()
        conn.execute("DELETE FROM job_attempts WHERE job_id=?", (row["id"],))
        conn.execute("DELETE FROM incidents WHERE job_id=?", (row["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (row["id"],))

    assert claimed is False
    assert reason == "maximum worker attempts exhausted"
    assert attempt_no is None
    assert attempt["state"] == "failed"
    assert attempt["finished_at"] is not None
    assert "maximum worker attempts exhausted" in attempt["detail"]


def test_worker_retry_preserves_failure_then_records_success(monkeypatch):
    from app import main, worker
    from datetime import datetime, timezone

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2030, 1, 1, 12, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(worker, "datetime", FixedDateTime)
    monkeypatch.setattr(worker, "WORKER_ENABLED", True)
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "offline-test-token")
    with main.db() as conn:
        conn.execute("UPDATE system_settings SET autopilot_enabled=1 WHERE id=1")

    def failed_provider(*args, **kwargs):
        raise RuntimeError("mock provider outage")

    monkeypatch.setattr(worker, "fetch_matches", failed_provider)
    with pytest.raises(RuntimeError, match="mock provider outage"):
        worker.collect_fixtures()

    monkeypatch.setattr(worker, "fetch_matches", lambda *args, **kwargs: [])
    result = worker.collect_fixtures()
    assert result["status"] == "succeeded"

    with main.db() as conn:
        key = "fixture-sync:2030010112"
        job = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key=?", (key,)
        ).fetchone()
        attempts = conn.execute(
            """SELECT attempt_no, state, detail, finished_at FROM job_attempts
               WHERE job_id=? ORDER BY attempt_no""",
            (job["id"],),
        ).fetchall()
        incidents = conn.execute(
            "SELECT reason, status, attempt_no FROM incidents WHERE job_id=?", (job["id"],)
        ).fetchall()
        conn.execute("DELETE FROM incidents WHERE job_id=?", (job["id"],))
        conn.execute("DELETE FROM job_attempts WHERE job_id=?", (job["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (job["id"],))
        conn.execute("UPDATE system_settings SET autopilot_enabled=0 WHERE id=1")

    assert [(row["attempt_no"], row["state"]) for row in attempts] == [
        (1, "failed"), (2, "succeeded")
    ]
    assert "mock provider outage" in attempts[0]["detail"]
    assert attempts[0]["finished_at"] is not None
    assert attempts[1]["finished_at"] is not None
    assert [(item["reason"], item["status"], item["attempt_no"]) for item in incidents] == [
        ("worker_execution_failed", "resolved", 1)
    ]


def test_worker_error_details_redact_configured_secrets(monkeypatch):
    from app.worker import _safe_error_detail

    secret = "football-token-do-not-leak"
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", secret)
    detail = _safe_error_detail(RuntimeError(f"request failed with {secret}"))
    assert secret not in detail
    assert "[REDACTED]" in detail
    assert "request failed" in detail


def test_incidents_api_auth_filters_ordering_and_deduplication(client):
    from app import main
    from app.incidents import record_incident

    with main.db() as conn:
        conn.execute(
            """INSERT INTO job_ledger (idempotency_key, job_type, state)
               VALUES ('incident-api-test', 'collect_fixtures', 'failed')"""
        )
        job = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='incident-api-test'"
        ).fetchone()
        for _ in range(2):
            record_incident(
                conn, job_id=job["id"], attempt_no=1, reason="worker_execution_failed",
                severity="error", summary="Test worker failure", detail="sanitized test detail",
            )
        record_incident(
            conn, job_id=job["id"], attempt_no=2, reason="retry_exhausted",
            severity="critical", summary="Retries exhausted", detail="test",
        )

    assert client.get("/api/v1/incidents").status_code == 401
    response = client.get(
        f"/api/v1/incidents?job_id={job['id']}&severity=critical&status=open&limit=500",
        headers=AUTH,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert body["items"][0]["reason"] == "retry_exhausted"
    assert body["items"][0]["job_id"] == job["id"]
    assert body["items"][0]["attempt_no"] == 2

    all_items = client.get(f"/api/v1/incidents?job_id={job['id']}&limit=100", headers=AUTH)
    assert all_items.status_code == 200
    assert [item["attempt_no"] for item in all_items.json()["items"]] == [2, 1]
    assert all_items.json()["items"][1]["occurrence_count"] == 2
    assert client.get("/api/v1/incidents?severity=bogus", headers=AUTH).status_code == 422
    assert client.get("/api/v1/incidents?status=bogus", headers=AUTH).status_code == 422

    with main.db() as conn:
        conn.execute("DELETE FROM incidents WHERE job_id=?", (job["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (job["id"],))


def test_stale_lease_and_retry_exhaustion_create_linked_incidents():
    from app import main, worker

    with main.db() as conn:
        conn.execute(
            """INSERT INTO job_ledger
               (idempotency_key, job_type, state, attempts, updated_at)
               VALUES ('incident-stale-test', 'collect_fixtures', 'running', 1,
                       datetime('now', '-11 minutes'))"""
        )
        stale = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='incident-stale-test'"
        ).fetchone()
        conn.execute(
            """INSERT INTO job_attempts (job_id, attempt_no, state, detail)
               VALUES (?, 1, 'running', 'stale')""", (stale["id"],)
        )
        claimed, reason, attempt = worker.claim_job(conn, stale["id"], "reclaimed")
        assert claimed and reason is None and attempt == 2
        stale_incident = conn.execute(
            "SELECT job_id, attempt_no, reason, status FROM incidents WHERE job_id=?",
            (stale["id"],),
        ).fetchone()
        assert stale_incident["job_id"] == stale["id"]
        assert stale_incident["attempt_no"] == 1
        assert stale_incident["reason"] == "stale_lease_recovered"
        assert stale_incident["status"] == "open"

        conn.execute(
            """INSERT INTO job_ledger
               (idempotency_key, job_type, state, attempts, updated_at)
               VALUES ('incident-exhausted-test', 'collect_fixtures', 'running', 3,
                       datetime('now', '-11 minutes'))"""
        )
        exhausted = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='incident-exhausted-test'"
        ).fetchone()
        conn.execute(
            """INSERT INTO job_attempts (job_id, attempt_no, state, detail)
               VALUES (?, 3, 'running', 'third attempt')""", (exhausted["id"],)
        )
        claimed, reason, attempt = worker.claim_job(conn, exhausted["id"], "must not claim")
        assert not claimed and reason == "maximum worker attempts exhausted"
        exhausted_incident = conn.execute(
            "SELECT job_id, attempt_no, reason, severity FROM incidents WHERE job_id=?",
            (exhausted["id"],),
        ).fetchone()
        assert exhausted_incident["job_id"] == exhausted["id"]
        assert exhausted_incident["attempt_no"] == 3
        assert exhausted_incident["reason"] == "retry_exhausted"
        assert exhausted_incident["severity"] == "critical"

        conn.execute("DELETE FROM incidents WHERE job_id IN (?, ?)", (stale["id"], exhausted["id"]))
        conn.execute("DELETE FROM job_attempts WHERE job_id IN (?, ?)", (stale["id"], exhausted["id"]))
        conn.execute("DELETE FROM job_ledger WHERE id IN (?, ?)", (stale["id"], exhausted["id"]))


def test_worker_failure_incident_is_resolved_after_successful_retry(monkeypatch):
    from app import main, worker
    from datetime import datetime, timezone

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2030, 1, 2, 12, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(worker, "datetime", FixedDateTime)
    monkeypatch.setattr(worker, "WORKER_ENABLED", True)
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "offline-test-token")
    with main.db() as conn:
        conn.execute("UPDATE system_settings SET autopilot_enabled=1 WHERE id=1")

    monkeypatch.setattr(
        worker, "fetch_matches",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("controlled provider failure")),
    )
    with pytest.raises(RuntimeError, match="controlled provider failure"):
        worker.collect_fixtures()

    monkeypatch.setattr(worker, "fetch_matches", lambda *args, **kwargs: [])
    assert worker.collect_fixtures()["status"] == "succeeded"

    with main.db() as conn:
        job = conn.execute(
            "SELECT id FROM job_ledger WHERE idempotency_key='fixture-sync:2030010212'"
        ).fetchone()
        incident = conn.execute(
            """SELECT job_id, attempt_no, reason, severity, status, resolution_detail
               FROM incidents WHERE job_id=?""", (job["id"],)
        ).fetchone()
        assert incident["job_id"] == job["id"]
        assert incident["attempt_no"] == 1
        assert incident["reason"] == "worker_execution_failed"
        assert incident["severity"] == "error"
        assert incident["status"] == "resolved"
        assert "completed successfully" in incident["resolution_detail"]
        conn.execute("DELETE FROM incidents WHERE job_id=?", (job["id"],))
        conn.execute("DELETE FROM job_attempts WHERE job_id=?", (job["id"],))
        conn.execute("DELETE FROM incidents WHERE job_id=?", (job["id"],))
        conn.execute("DELETE FROM job_ledger WHERE id=?", (job["id"],))
        conn.execute("UPDATE system_settings SET autopilot_enabled=0 WHERE id=1")
