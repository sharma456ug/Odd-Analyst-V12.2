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
from app.main import app, init_db

init_db()
AUTH = {"Authorization": "Bearer test-token"}


def test_analysis_endpoint_requires_auth():
    response = TestClient(app).post(
        "/api/v1/analyze", json={"home_xg": 1.4, "away_xg": 1.1}
    )
    assert response.status_code == 401


def test_analysis_endpoint_returns_probability_outputs():
    response = TestClient(app).post(
        "/api/v1/analyze",
        headers=AUTH,
        json={"home_xg": 1.4, "away_xg": 1.1, "rho": -0.06},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["model"] == "dixon_coles"
    assert abs(
        body["probabilities"]["home_win"]
        + body["probabilities"]["draw"]
        + body["probabilities"]["away_win"] - 1
    ) < 1e-9
    assert len(body["top_scorelines"]) == 5
    assert "No calibration" in body["limitations"][2]


def test_analysis_endpoint_rejects_out_of_range_inputs():
    response = TestClient(app).post(
        "/api/v1/analyze",
        headers=AUTH,
        json={"home_xg": 12, "away_xg": 1},
    )
    assert response.status_code == 422


def test_analysis_endpoint_rejects_unknown_fields():
    response = TestClient(app).post(
        "/api/v1/analyze",
        headers=AUTH,
        json={"home_xg": 1.4, "away_xg": 1.1, "stake": 1000},
    )
    assert response.status_code == 422


def test_analysis_endpoint_rejects_invalid_low_score_adjustment():
    response = TestClient(app).post(
        "/api/v1/analyze",
        headers=AUTH,
        json={"home_xg": 6, "away_xg": 6, "rho": 0.2},
    )
    assert response.status_code == 422
