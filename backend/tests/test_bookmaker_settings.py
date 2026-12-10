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


def test_bookmaker_settings_are_switchable_but_scanning_stays_disabled():
    with db() as conn:
        conn.execute("DELETE FROM bookmaker_profiles WHERE provider_id != 'betpawa_ug'")
        conn.execute(
            "UPDATE bookmaker_settings SET active_provider_id='betpawa_ug', markets_enabled=0 WHERE id=1"
        )

    assert client.get("/api/v1/bookmakers").status_code == 401
    initial = client.get("/api/v1/bookmakers", headers=AUTH)
    assert initial.status_code == 200
    assert initial.json()["active_provider_id"] == "betpawa_ug"
    assert initial.json()["scanning_active"] is False

    registered = client.post(
        "/api/v1/bookmakers",
        headers=AUTH,
        json={
            "provider_id": "example_book",
            "display_name": "Example Bookmaker",
            "base_url": "https://bookmaker.example",
        },
    )
    assert registered.status_code == 201

    switched = client.patch(
        "/api/v1/bookmakers",
        headers=AUTH,
        json={"active_provider_id": "example_book", "scan_interval_minutes": 60},
    )
    assert switched.status_code == 200
    assert switched.json()["active_provider_id"] == "example_book"
    assert switched.json()["scanning_active"] is False
    assert next(p for p in switched.json()["providers"] if p["provider_id"] == "example_book")[
        "adapter_status"
    ] == "not_implemented"

    blocked = client.patch(
        "/api/v1/bookmakers",
        headers=AUTH,
        json={"markets_enabled": True},
    )
    assert blocked.status_code == 409
