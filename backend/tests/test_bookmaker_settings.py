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
        assert selected["adapter_status"] == "not_registered"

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


def test_adapter_registry_endpoint_exposes_only_configuration_status():
    with db() as conn:
        conn.execute(
            """INSERT INTO bookmaker_profiles
               (provider_id, display_name, base_url, enabled)
               VALUES ('registry_test_book', 'Registry Test', 'https://registry.example', 1)
               ON CONFLICT(provider_id) DO NOTHING"""
        )
        conn.execute(
            """INSERT INTO bookmaker_adapter_registry
               (provider_id, adapter_version, mapping_version, access_review_status, enabled)
               VALUES ('registry_test_book', '0.1.0', '1', 'pending', 0)
               ON CONFLICT(provider_id) DO UPDATE SET
                 adapter_version='0.1.0', mapping_version='1',
                 access_review_status='pending', enabled=0"""
        )
    response = client.get("/api/v1/bookmakers/adapters", headers=AUTH)
    assert response.status_code == 200
    data = response.json()
    assert data["secret_values_exposed"] is False
    entry = next(p for p in data["providers"] if p["provider_id"] == "registry_test_book")
    assert entry["access_review_status"] == "pending"
    assert entry["enabled"] is False
    assert "password" not in entry
    with db() as conn:
        conn.execute("DELETE FROM bookmaker_adapter_registry WHERE provider_id='registry_test_book'")
        conn.execute("DELETE FROM bookmaker_profiles WHERE provider_id='registry_test_book'")


def test_collection_enable_requires_verified_registry_and_server_approval(monkeypatch):
    provider_id = "approval_gate_book"
    prefix = "BOOKMAKER_APPROVAL_GATE_BOOK"
    with db() as conn:
        previous = conn.execute(
            "SELECT active_provider_id, markets_enabled FROM bookmaker_settings WHERE id=1"
        ).fetchone()
        conn.execute(
            """INSERT INTO bookmaker_profiles
               (provider_id, display_name, base_url, enabled)
               VALUES (?, 'Approval Gate', 'https://approval.example', 1)
               ON CONFLICT(provider_id) DO UPDATE SET enabled=1,
                 base_url='https://approval.example'""",
            (provider_id,),
        )
        conn.execute(
            """INSERT INTO bookmaker_adapter_registry
               (provider_id, adapter_version, mapping_version, access_review_status, enabled)
               VALUES (?, '1.0.0', '1', 'pending', 0)
               ON CONFLICT(provider_id) DO UPDATE SET
                 access_review_status='pending', enabled=0""",
            (provider_id,),
        )
    try:
        monkeypatch.setenv(prefix + "_ACCESS_APPROVED", "true")
        monkeypatch.setenv(prefix + "_ALLOWED_HOSTS", "approval.example")
        pending = client.patch(
            "/api/v1/bookmakers", headers=AUTH,
            json={"active_provider_id": provider_id, "markets_enabled": True},
        )
        assert pending.status_code == 409

        with db() as conn:
            conn.execute(
                """UPDATE bookmaker_adapter_registry
                   SET access_review_status='verified', enabled=1,
                       reviewed_at=CURRENT_TIMESTAMP
                   WHERE provider_id=?""",
                (provider_id,),
            )
        enabled = client.patch(
            "/api/v1/bookmakers", headers=AUTH,
            json={"active_provider_id": provider_id, "markets_enabled": True},
        )
        assert enabled.status_code == 200
        assert enabled.json()["markets_enabled"] is True
    finally:
        with db() as conn:
            if previous:
                conn.execute(
                    "UPDATE bookmaker_settings SET active_provider_id=?, markets_enabled=? WHERE id=1",
                    (previous["active_provider_id"], previous["markets_enabled"]),
                )
            conn.execute(
                "DELETE FROM bookmaker_adapter_registry WHERE provider_id=?", (provider_id,)
            )
            conn.execute(
                "DELETE FROM bookmaker_profiles WHERE provider_id=?", (provider_id,)
            )
