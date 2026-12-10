import os
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

DB_FILE = Path(tempfile.gettempdir()) / "sniper-engine-v123-tests.sqlite3"
if DB_FILE.exists():
    DB_FILE.unlink()
os.environ["SNIPER_API_TOKEN"] = "test-token"
os.environ["APP_ENV"] = "test"
os.environ["SNIPER_DB_PATH"] = str(DB_FILE)
os.environ["SNIPER_WORKER_ENABLED"] = "false"

from app.main import app

client = TestClient(app)
AUTH = {"Authorization": "Bearer test-token"}


def test_health_is_public_and_minimal():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert "database" not in response.json()


def test_private_endpoints_require_auth():
    assert client.get("/api/v1/status").status_code == 401


def test_settings_are_safe_by_default():
    response = client.get("/api/v1/settings", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["autopilot_enabled"] is False
    assert response.json()["worker_enabled"] is False


def test_autopilot_cannot_be_enabled_without_worker():
    response = client.patch(
        "/api/v1/settings",
        headers=AUTH,
        json={"autopilot_enabled": True},
    )
    assert response.status_code == 409


def test_job_ledger_is_idempotent():
    payload = {"idempotency_key": "test-job-0001", "job_type": "collect_fixtures"}
    first = client.post("/api/v1/jobs", headers=AUTH, json=payload)
    second = client.post("/api/v1/jobs", headers=AUTH, json=payload)
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["id"] == second.json()["id"]


def test_invalid_job_type_is_rejected():
    response = client.post(
        "/api/v1/jobs",
        headers=AUTH,
        json={"idempotency_key": "test-job-0002", "job_type": "place_bet"},
    )
    assert response.status_code == 422


def test_status_reports_execution_disabled():
    response = client.get("/api/v1/status", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["execution"]["real_money_betting"] == "disabled"
