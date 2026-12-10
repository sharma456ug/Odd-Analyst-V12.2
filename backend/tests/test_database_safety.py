import pytest

from app import main


def test_test_environment_refuses_remote_turso(monkeypatch):
    monkeypatch.setattr(main, "APP_ENV", "test")
    monkeypatch.setattr(main, "TURSO_DATABASE_URL", "libsql://production.example")
    monkeypatch.setattr(main, "TURSO_AUTH_TOKEN", "test-only-placeholder")

    with pytest.raises(RuntimeError, match="remote Turso connections are prohibited"):
        main._connect()
