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


def test_bookmaker_settings_are_switchable_without_enabling_or_overwriting_collection():
    provider_id = "test_example_book"
    with db() as conn:
        previous_settings = conn.execute(
            "SELECT active_provider_id, markets_enabled, scan_interval_minutes "
            "FROM bookmaker_settings WHERE id=1"
        ).fetchone()
        previous_profile = conn.execute(
            "SELECT provider_id, display_name, base_url, enabled "
            "FROM bookmaker_profiles WHERE provider_id=?",
            (provider_id,),
        ).fetchone()

    try:
        with db() as conn:
            conn.execute(
                "UPDATE bookmaker_settings SET active_provider_id='betpawa_ug', "
                "markets_enabled=1, scan_interval_minutes=30 WHERE id=1"
            )

        assert client.get("/api/v1/bookmakers").status_code == 401
        initial = client.get("/api/v1/bookmakers", headers=AUTH)
        assert initial.status_code == 200
        assert initial.json()["active_provider_id"] == "betpawa_ug"
        assert initial.json()["scanning_active"] is False
        betpawa = next(p for p in initial.json()["providers"] if p["provider_id"] == "betpawa_ug")
        assert betpawa["adapter_status"] == "blocked_by_published_terms"
        assert betpawa["access_status"] == "automated_access_prohibited"
        assert betpawa["secrets"] == {}

        registered = client.post(
            "/api/v1/bookmakers",
            headers=AUTH,
            json={
                "provider_id": provider_id,
                "display_name": "Example Bookmaker",
                "base_url": "https://bookmaker.example",
            },
        )
        assert registered.status_code == 201

        switched = client.patch(
            "/api/v1/bookmakers",
            headers=AUTH,
            json={"active_provider_id": provider_id, "scan_interval_minutes": 60},
        )
        assert switched.status_code == 200
        assert switched.json()["active_provider_id"] == provider_id
        # A provider switch must not silently rewrite the independent collection flag.
        assert switched.json()["markets_enabled"] is True
        assert switched.json()["scanning_active"] is False
        selected = next(p for p in switched.json()["providers"] if p["provider_id"] == provider_id)
        assert selected["selected"] is True
        assert selected["adapter_status"] == "not_implemented"

        disabled = client.patch(
            "/api/v1/bookmakers",
            headers=AUTH,
            json={"active_provider_id": "not_registered"},
        )
        assert disabled.status_code == 422

        blocked = client.patch(
            "/api/v1/bookmakers",
            headers=AUTH,
            json={"markets_enabled": True},
        )
        assert blocked.status_code == 409
    finally:
        with db() as conn:
            if previous_settings:
                conn.execute(
                    "UPDATE bookmaker_settings SET active_provider_id=?, markets_enabled=?, "
                    "scan_interval_minutes=? WHERE id=1",
                    (
                        previous_settings["active_provider_id"],
                        previous_settings["markets_enabled"],
                        previous_settings["scan_interval_minutes"],
                    ),
                )
            if previous_profile:
                conn.execute(
                    "UPDATE bookmaker_profiles SET display_name=?, base_url=?, enabled=? "
                    "WHERE provider_id=?",
                    (
                        previous_profile["display_name"],
                        previous_profile["base_url"],
                        previous_profile["enabled"],
                        provider_id,
                    ),
                )
            else:
                conn.execute(
                    "DELETE FROM bookmaker_profiles WHERE provider_id=?",
                    (provider_id,),
                )
