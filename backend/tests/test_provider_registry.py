from dataclasses import dataclass

import pytest

from app.playwright_provider import PlaywrightProviderConfig
from app.provider_registry import (
    ProviderRegistryError,
    get_provider_adapter,
    list_provider_adapters,
    register_provider_adapter,
    unregister_provider_adapter,
)


@dataclass
class Adapter:
    config: PlaywrightProviderConfig
    start_urls: tuple[str, ...] = ("https://odds.example/markets",)

    async def extract_observations(self, page):
        return []


def test_register_and_resolve_adapter_with_explicit_versions():
    adapter = Adapter(PlaywrightProviderConfig(
        provider_id="licensed_bookmaker",
        allowed_hosts=("odds.example",),
        access_permitted=True,
    ))
    try:
        item = register_provider_adapter(
            adapter, adapter_version="1.2.0", mapping_version="2026-12"
        )
        assert item.adapter is adapter
        assert get_provider_adapter("licensed_bookmaker") == item
        assert item.adapter_version == "1.2.0"
        assert item.mapping_version == "2026-12"
        assert item in list_provider_adapters()
    finally:
        unregister_provider_adapter("licensed_bookmaker")


def test_registry_rejects_duplicate_provider_and_betpawa():
    adapter = Adapter(PlaywrightProviderConfig(
        provider_id="licensed_bookmaker",
        allowed_hosts=("odds.example",),
        access_permitted=True,
    ))
    try:
        register_provider_adapter(adapter, adapter_version="1", mapping_version="1")
        with pytest.raises(ProviderRegistryError, match="already registered"):
            register_provider_adapter(adapter, adapter_version="2", mapping_version="2")
    finally:
        unregister_provider_adapter("licensed_bookmaker")

    betpawa = Adapter(PlaywrightProviderConfig(
        provider_id="betpawa_ug",
        allowed_hosts=("www.betpawa.ug",),
        access_permitted=False,
    ))
    with pytest.raises(ProviderRegistryError, match="disabled"):
        register_provider_adapter(betpawa, adapter_version="1", mapping_version="1")


def test_registry_rejects_incomplete_adapter_contract():
    class InvalidAdapter:
        config = PlaywrightProviderConfig(
            provider_id="invalid_book",
            allowed_hosts=("odds.example",),
            access_permitted=True,
        )
        start_urls = ["https://odds.example/markets"]

        async def extract_observations(self, page):
            return []

    with pytest.raises(ProviderRegistryError, match="contract"):
        register_provider_adapter(
            InvalidAdapter(), adapter_version="1", mapping_version="1"
        )
