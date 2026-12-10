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

from app.main import app, init_db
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
