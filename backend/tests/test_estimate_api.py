import os
import tempfile
from pathlib import Path

os.environ.setdefault("SNIPER_API_TOKEN", "test-token")
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault(
    "SNIPER_DB_PATH",
    str(Path(tempfile.gettempdir()) / "sniper-engine-v123-tests.sqlite3"),
)

from fastapi.testclient import TestClient
from app.main import app, db, init_db

init_db()
client = TestClient(app)
AUTH = {"Authorization": "Bearer test-token"}


def insert_fixture(match_id, competition, kickoff, status, home, away, hg=None, ag=None):
    with db() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO fixtures
               (match_id, competition_code, utc_date, status, home_team, away_team,
                home_score, away_score, source_updated_at, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (match_id, competition, kickoff, status, home, away, hg, ag, kickoff, kickoff),
        )


def test_estimate_endpoint_returns_not_ready_without_history():
    insert_fixture(880001, "EST", "2026-12-20T12:00:00Z", "SCHEDULED", "NoHistoryA", "NoHistoryB")
    response = client.post("/api/v1/fixtures/880001/estimate", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["estimate"]["ready"] is False
    assert body["probability_analysis"] is None


def test_estimate_endpoint_uses_only_prior_completed_same_competition_matches():
    # Ten league matches, including three home appearances by Home FC and three away
    # appearances by Away FC. The later scheduled fixture must not enter its own history.
    for i in range(10):
        home = "Home FC" if i < 3 else f"Host{i}"
        away = "Away FC" if 3 <= i < 6 else f"Visitor{i}"
        insert_fixture(881000 + i, "EST2", f"2026-12-{i + 1:02d}T12:00:00Z",
                       "FINISHED", home, away, 2 if i % 2 == 0 else 1, 1)
    insert_fixture(881100, "EST2", "2026-12-20T12:00:00Z",
                   "SCHEDULED", "Home FC", "Away FC")
    response = client.post("/api/v1/fixtures/881100/estimate", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["estimate"]["ready"] is True
    assert body["probability_analysis"]["model"] == "dixon_coles"
    assert body["estimate"]["sample"]["competition_matches"] == 10


def test_estimate_endpoint_requires_auth_and_known_fixture():
    assert client.post("/api/v1/fixtures/881100/estimate").status_code == 401
    assert client.post("/api/v1/fixtures/999999/estimate", headers=AUTH).status_code == 404



def test_predict_endpoint_stores_one_prediction_per_fixture_and_model():
    for i in range(10):
        home = "Predict Home" if i < 3 else f"PredictHost{i}"
        away = "Predict Away" if 3 <= i < 6 else f"PredictVisitor{i}"
        insert_fixture(
            882000 + i, "EST3", f"2026-11-{i + 1:02d}T12:00:00Z",
            "FINISHED", home, away, 2 if i % 2 == 0 else 1, 1,
        )
    insert_fixture(
        882100, "EST3", "2026-12-20T12:00:00Z",
        "SCHEDULED", "Predict Home", "Predict Away",
    )
    first = client.post("/api/v1/fixtures/882100/predict", headers=AUTH)
    second = client.post("/api/v1/fixtures/882100/predict", headers=AUTH)
    assert first.status_code == 200
    assert first.json()["status"] == "stored"
    assert second.json()["prediction"]["id"] == first.json()["prediction"]["id"]
    assert first.json()["prediction"]["model_version"] == "0.1.0"


def test_performance_endpoint_is_authenticated_and_explicit_about_calibration():
    assert client.get("/api/v1/performance").status_code == 401
    response = client.get("/api/v1/performance", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["metric"] == "multiclass_brier_score"
    assert "not_established" in response.json()["calibration_claim"]



def test_walk_forward_endpoint_is_authenticated_and_bounded():
    assert client.get("/api/v1/evaluate?competition_code=EST3").status_code == 401
    bad = client.get("/api/v1/evaluate?competition_code=EST3&limit=201", headers=AUTH)
    assert bad.status_code == 400
    response = client.get("/api/v1/evaluate?competition_code=NO_DATA&limit=10", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["evaluation"]["status"] == "insufficient_data"
