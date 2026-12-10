from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest

from app.playwright_provider import PlaywrightProviderConfig, ProviderAccessError
from app.provider_registry import register_provider_adapter, unregister_provider_adapter
from app.market_worker import (
    MarketWorkerError, _validate_adapter, collect_provider_once,
    validate_registry_approval, validate_worker_registration,
)

def raw_observation(**overrides):
    item = {
        "event_id": "evt-1",
        "competition": "UGA",
        "kickoff_utc": "2026-12-20T15:00:00Z",
        "home_team": "Kampala FC",
        "away_team": "Entebbe FC",
        "event_status": "SCHEDULED",
        "market_key": "1x2",
        "market_name": "Full Time Result",
        "selection_key": "home",
        "selection_name": "Home",
        "decimal_odds": 2.1,
        "selection_status": "ACTIVE",
        "observed_at_utc": "2026-12-10T10:00:00Z",
        "source_url": "https://odds.example/markets",
    }
    item.update(overrides)
    return item


@dataclass
class FakePage:
    index: int


class FakeSession:
    opened = []

    def __init__(self, config):
        self.config = config

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return None

    async def open(self, url):
        page = FakePage(len(self.opened))
        self.opened.append((url, page))
        return page


class FakeAdapter:
    def __init__(self, *, urls=("https://odds.example/markets",), extractor=None, config=None):
        self.config = config or PlaywrightProviderConfig(
            provider_id="licensed_bookmaker",
            allowed_hosts=("odds.example",),
            access_permitted=True,
            max_pages=2,
        )
        self.start_urls = urls
        self.extractor = extractor or (lambda page: [raw_observation()])

    async def extract_observations(self, page):
        return self.extractor(page)


def test_worker_collects_and_normalizes_one_provider_batch():
    FakeSession.opened = []
    adapter = FakeAdapter()
    items = asyncio.run(collect_provider_once(
        adapter, base_url="https://odds.example", session_factory=FakeSession
    ))
    assert len(items) == 1
    assert items[0]["provider"] == "licensed_bookmaker"
    assert items[0]["decimal_odds"] == 2.1
    assert FakeSession.opened[0][0] == "https://odds.example/markets"


def test_worker_rejects_base_host_outside_allowlist_before_browser_start():
    adapter = FakeAdapter()
    with pytest.raises(MarketWorkerError):
        _validate_adapter(adapter, "https://different.example")


def test_worker_rejects_unapproved_adapter():
    adapter = FakeAdapter(config=PlaywrightProviderConfig(
        provider_id="licensed_bookmaker",
        allowed_hosts=("odds.example",),
        access_permitted=False,
    ))
    with pytest.raises(MarketWorkerError):
        _validate_adapter(adapter, "https://odds.example")


def test_worker_rejects_invalid_observation_without_returning_partial_batch():
    def extractor(page):
        return [raw_observation(), raw_observation(decimal_odds=1.0)]
    adapter = FakeAdapter(extractor=extractor)
    with pytest.raises(MarketWorkerError, match="observation rejected"):
        asyncio.run(collect_provider_once(
            adapter, base_url="https://odds.example", session_factory=FakeSession
        ))


def test_worker_enforces_per_run_observation_cap():
    adapter = FakeAdapter(extractor=lambda page: [raw_observation()] * 251)
    with pytest.raises(MarketWorkerError, match="per-run limit"):
        asyncio.run(collect_provider_once(
            adapter, base_url="https://odds.example", session_factory=FakeSession
        ))


def test_worker_rejects_betpawa_adapter_at_shared_playwright_guard():
    adapter = FakeAdapter(config=PlaywrightProviderConfig(
        provider_id="betpawa_ug",
        allowed_hosts=("www.betpawa.ug",),
        access_permitted=True,
    ))
    with pytest.raises(MarketWorkerError):
        _validate_adapter(adapter, "https://www.betpawa.ug")


def test_registry_requires_verified_enabled_adapter_and_server_approval():
    config = PlaywrightProviderConfig(
        provider_id="licensed_bookmaker",
        allowed_hosts=("odds.example",),
        access_permitted=True,
    )
    row = {
        "access_review_status": "verified",
        "enabled": 1,
    }
    env = {
        "BOOKMAKER_LICENSED_BOOKMAKER_ACCESS_APPROVED": "true",
        "BOOKMAKER_LICENSED_BOOKMAKER_ALLOWED_HOSTS": "odds.example",
    }
    validate_registry_approval(
        "licensed_bookmaker", "https://odds.example", config, row, env
    )


def test_registry_rejects_missing_or_pending_approval_and_host_mismatch():
    config = PlaywrightProviderConfig(
        provider_id="licensed_bookmaker",
        allowed_hosts=("odds.example",),
        access_permitted=True,
    )
    env = {
        "BOOKMAKER_LICENSED_BOOKMAKER_ACCESS_APPROVED": "true",
        "BOOKMAKER_LICENSED_BOOKMAKER_ALLOWED_HOSTS": "different.example",
    }
    with pytest.raises(MarketWorkerError, match="not registered"):
        validate_registry_approval(
            "licensed_bookmaker", "https://odds.example", config, None, env
        )
    with pytest.raises(MarketWorkerError, match="not verified"):
        validate_registry_approval(
            "licensed_bookmaker", "https://odds.example", config,
            {"access_review_status": "pending", "enabled": 0}, env
        )
    with pytest.raises(MarketWorkerError, match="host allowlist"):
        validate_registry_approval(
            "licensed_bookmaker", "https://odds.example", config,
            {"access_review_status": "verified", "enabled": 1}, env
        )


def test_registry_requires_explicit_environment_approval():
    config = PlaywrightProviderConfig(
        provider_id="licensed_bookmaker",
        allowed_hosts=("odds.example",),
        access_permitted=True,
    )
    with pytest.raises(MarketWorkerError, match="approval is missing"):
        validate_registry_approval(
            "licensed_bookmaker", "https://odds.example", config,
            {"access_review_status": "verified", "enabled": 1},
            {"BOOKMAKER_LICENSED_BOOKMAKER_ALLOWED_HOSTS": "odds.example"},
        )


def test_worker_requires_registered_adapter_and_exact_reviewed_versions():
    adapter = FakeAdapter()
    with pytest.raises(MarketWorkerError, match="not registered in this worker"):
        validate_worker_registration(
            "licensed_bookmaker", adapter,
            {"adapter_version": "1.0", "mapping_version": "1"},
        )
    register_provider_adapter(
        adapter, adapter_version="1.0", mapping_version="1"
    )
    try:
        validate_worker_registration(
            "licensed_bookmaker", adapter,
            {"adapter_version": "1.0", "mapping_version": "1"},
        )
        with pytest.raises(MarketWorkerError, match="versions do not match"):
            validate_worker_registration(
                "licensed_bookmaker", adapter,
                {"adapter_version": "2.0", "mapping_version": "1"},
            )
        with pytest.raises(MarketWorkerError, match="versions do not match"):
            validate_worker_registration(
                "licensed_bookmaker", adapter,
                {"adapter_version": "1.0", "mapping_version": "2"},
            )
    finally:
        unregister_provider_adapter("licensed_bookmaker")
