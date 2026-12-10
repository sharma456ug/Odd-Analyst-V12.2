from app import main


def test_readiness_reports_missing_remote_dependencies_without_values(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "")
    monkeypatch.setattr(main, "TURSO_DATABASE_URL", "")
    monkeypatch.setattr(main, "TURSO_AUTH_TOKEN", "")
    monkeypatch.setattr(main, "WORKER_ENABLED", False)
    monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
    monkeypatch.delenv("SNIPER_SESSION_SECRET", raising=False)
    monkeypatch.delenv("SNIPER_WEB_PASSWORD_HASH", raising=False)
    monkeypatch.delenv("SNIPER_WEB_ORIGIN", raising=False)

    result = main.readiness()

    assert result["api"] == "api_token_missing"
    assert result["database"] == "local_sqlite_development_only"
    assert result["external_data_sources"] == "football_data_token_missing"
    assert result["frontend_integration"] == "browser_session_bridge_implemented_configuration_pending"
    assert result["production_ready"] is False
    assert "TURSO_AUTH_TOKEN" not in str(result)


def test_readiness_reports_configuration_without_claiming_live_verification(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "test-only-api-token")
    monkeypatch.setattr(main, "TURSO_DATABASE_URL", "libsql://test.example")
    monkeypatch.setattr(main, "TURSO_AUTH_TOKEN", "test-only-db-token")
    monkeypatch.setenv("FOOTBALL_DATA_TOKEN", "test-only-football-token")
    monkeypatch.setenv("SNIPER_SESSION_SECRET", "x" * 48)
    monkeypatch.setenv("SNIPER_WEB_PASSWORD_HASH", "pbkdf2_sha256$310000$placeholder")
    monkeypatch.setenv("SNIPER_WEB_ORIGIN", "https://sniper.example")

    result = main.readiness()

    assert result["api"] == "api_token_configured"
    assert result["database"] == "remote_turso_credentials_configured"
    assert result["external_data_sources"] == "football_data_token_configured"
    assert result["frontend_integration"] == "browser_session_bridge_configured_not_host_verified"
    assert result["production_ready"] is False
    assert "test-only-db-token" not in str(result)
    assert "test-only-football-token" not in str(result)
