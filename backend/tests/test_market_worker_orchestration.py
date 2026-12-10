"""Isolated orchestration tests for the dedicated market worker."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from app import main, market_worker
from app.playwright_provider import PlaywrightProviderConfig
from app.provider_registry import register_provider_adapter, unregister_provider_adapter


PROVIDER = "licensed_bookmaker"


class Adapter:
    def __init__(self, *, version="1.0", mapping="1"):
        self.config = PlaywrightProviderConfig(
            provider_id=PROVIDER,
            allowed_hosts=("odds.example",),
            access_permitted=True,
            max_pages=1,
        )
        self.start_urls = ("https://odds.example/markets",)

    async def extract_observations(self, page):
        return []


@pytest.fixture
def worker_database(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "APP_ENV", "test")
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "worker.sqlite3")
    monkeypatch.setattr(main, "TURSO_DATABASE_URL", "")
    monkeypatch.setattr(main, "TURSO_AUTH_TOKEN", "")
    monkeypatch.setenv("BOOKMAKER_LICENSED_BOOKMAKER_ACCESS_APPROVED", "true")
    monkeypatch.setenv("BOOKMAKER_LICENSED_BOOKMAKER_ALLOWED_HOSTS", "odds.example")
    main.init_db()
    with main.db() as conn:
        conn.execute(
            """INSERT INTO bookmaker_profiles
               (provider_id, display_name, base_url, enabled)
               VALUES (?, ?, ?, 1)""",
            (PROVIDER, "Licensed Bookmaker", "https://odds.example"),
        )
        conn.execute(
            """INSERT INTO bookmaker_adapter_registry
               (provider_id, adapter_version, mapping_version,
                access_review_status, enabled, reviewed_at)
               VALUES (?, '1.0', '1', 'verified', 1, CURRENT_TIMESTAMP)""",
            (PROVIDER,),
        )
        conn.execute(
            """UPDATE bookmaker_settings
               SET active_provider_id=?, markets_enabled=1, scan_interval_minutes=15
               WHERE id=1""",
            (PROVIDER,),
        )
    adapter = Adapter()
    register_provider_adapter(adapter, adapter_version="1.0", mapping_version="1")
    yield adapter
    unregister_provider_adapter(PROVIDER)


def ledger_rows():
    with main.db() as conn:
        return conn.execute(
            "SELECT idempotency_key, state, detail FROM job_ledger "
            "WHERE job_type='market_collection' ORDER BY id"
        ).fetchall()


def test_disabled_collection_skips_without_starting_collection(worker_database, monkeypatch):
    with main.db() as conn:
        conn.execute("UPDATE bookmaker_settings SET markets_enabled=0 WHERE id=1")

    def unexpected(_adapter, **_kwargs):
        raise AssertionError("collection must not be called while disabled")

    monkeypatch.setattr(market_worker, "collect_provider_once", unexpected)
    result = market_worker.run_provider_collection(worker_database)
    assert result == {"status": "skipped", "reason": "market collection is OFF"}
    assert ledger_rows() == []


def test_wrong_active_provider_never_falls_back(worker_database, monkeypatch):
    with main.db() as conn:
        conn.execute(
            "UPDATE bookmaker_settings SET active_provider_id='another_bookmaker' WHERE id=1"
        )

    def unexpected(_adapter, **_kwargs):
        raise AssertionError("wrong provider must not collect")

    monkeypatch.setattr(market_worker, "collect_provider_once", unexpected)
    result = market_worker.run_provider_collection(worker_database)
    assert result["status"] == "skipped"
    assert result["selected_provider_id"] == "another_bookmaker"
    assert ledger_rows() == []


@pytest.mark.parametrize(
    ("review_status", "enabled"),
    [("pending", 0), ("verified", 0), ("blocked", 1)],
)
def test_unapproved_or_disabled_registry_blocks_collection(
    worker_database, monkeypatch, review_status, enabled
):
    with main.db() as conn:
        conn.execute(
            """UPDATE bookmaker_adapter_registry
               SET access_review_status=?, enabled=? WHERE provider_id=?""",
            (review_status, enabled, PROVIDER),
        )

    def unexpected(_adapter, **_kwargs):
        raise AssertionError("unapproved registry must not collect")

    monkeypatch.setattr(market_worker, "collect_provider_once", unexpected)
    result = market_worker.run_provider_collection(worker_database)
    assert result["status"] == "blocked"
    assert ledger_rows() == []


def test_adapter_version_mismatch_blocks_collection(worker_database, monkeypatch):
    with main.db() as conn:
        conn.execute(
            "UPDATE bookmaker_adapter_registry SET mapping_version='old' WHERE provider_id=?",
            (PROVIDER,),
        )

    def unexpected(_adapter, **_kwargs):
        raise AssertionError("version mismatch must not collect")

    monkeypatch.setattr(market_worker, "collect_provider_once", unexpected)
    result = market_worker.run_provider_collection(worker_database)
    assert result["status"] == "blocked"
    assert "versions do not match" in result["reason"]
    assert ledger_rows() == []


def test_success_is_persisted_and_same_interval_is_idempotent(
    worker_database, monkeypatch
):
    calls = []

    async def collect(_adapter, *, base_url):
        calls.append(base_url)
        return []

    monkeypatch.setattr(market_worker, "collect_provider_once", collect)
    first = market_worker.run_provider_collection(worker_database)
    second = market_worker.run_provider_collection(worker_database)

    assert first["status"] == "succeeded"
    assert first["accepted"] == 0
    assert second == {
        "status": "skipped",
        "reason": "this provider interval already succeeded",
    }
    assert calls == ["https://odds.example"]


def test_stale_running_job_is_reclaimed(worker_database, monkeypatch):
    interval = 15
    bucket = int(datetime.now(timezone.utc).timestamp()) // (interval * 60)
    key = f"market-sync:{PROVIDER}:{bucket}"
    stale = (datetime.now(timezone.utc) - timedelta(minutes=11)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    with main.db() as conn:
        conn.execute(
            """INSERT INTO job_ledger
               (idempotency_key, job_type, state, updated_at, detail)
               VALUES (?, 'market_collection', 'running', ?, 'stale test claim')""",
            (key, stale),
        )

    async def collect(_adapter, *, base_url):
        return []

    monkeypatch.setattr(market_worker, "collect_provider_once", collect)
    result = market_worker.run_provider_collection(worker_database)
    assert result["status"] == "succeeded"
    rows = ledger_rows()
    assert len(rows) == 1
    assert rows[0]["state"] == "succeeded"


def test_collection_failure_is_recorded_in_job_ledger(worker_database, monkeypatch):
    async def fail(_adapter, *, base_url):
        raise RuntimeError("simulated provider timeout")

    monkeypatch.setattr(market_worker, "collect_provider_once", fail)
    with pytest.raises(RuntimeError, match="simulated provider timeout"):
        market_worker.run_provider_collection(worker_database)

    rows = ledger_rows()
    assert len(rows) == 1
    assert rows[0]["state"] == "failed"
    assert "simulated provider timeout" in rows[0]["detail"]
