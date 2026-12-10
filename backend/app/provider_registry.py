"""Explicit in-process registry for reviewed bookmaker adapters.

Adapters are registered by trusted worker startup code, never by API input.
The registry contains adapter instances and version metadata only; credentials
remain in the worker environment and are not part of this module.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class ProviderRegistryError(RuntimeError):
    """Raised when an adapter registration is invalid or ambiguous."""


@dataclass(frozen=True)
class ProviderAdapterRegistration:
    provider_id: str
    adapter_version: str
    mapping_version: str
    adapter: Any


_ADAPTERS: dict[str, ProviderAdapterRegistration] = {}


def register_provider_adapter(
    adapter: Any,
    *,
    adapter_version: str,
    mapping_version: str,
) -> ProviderAdapterRegistration:
    config = getattr(adapter, "config", None)
    provider_id = getattr(config, "provider_id", None)
    start_urls = getattr(adapter, "start_urls", None)
    extract = getattr(adapter, "extract_observations", None)
    if (
        not isinstance(provider_id, str)
        or not provider_id
        or not isinstance(start_urls, tuple)
        or not callable(extract)
        or not adapter_version.strip()
        or not mapping_version.strip()
    ):
        raise ProviderRegistryError("adapter does not satisfy the registration contract")
    if provider_id == "betpawa_ug":
        raise ProviderRegistryError("BetPawa adapter registration is disabled")
    if provider_id in _ADAPTERS:
        raise ProviderRegistryError("provider adapter is already registered")
    registration = ProviderAdapterRegistration(
        provider_id=provider_id,
        adapter_version=adapter_version.strip(),
        mapping_version=mapping_version.strip(),
        adapter=adapter,
    )
    _ADAPTERS[provider_id] = registration
    return registration


def get_provider_adapter(provider_id: str) -> ProviderAdapterRegistration | None:
    return _ADAPTERS.get(provider_id)


def unregister_provider_adapter(provider_id: str) -> None:
    """Remove a registration during controlled worker shutdown or isolated tests."""
    _ADAPTERS.pop(provider_id, None)


def list_provider_adapters() -> tuple[ProviderAdapterRegistration, ...]:
    return tuple(_ADAPTERS[key] for key in sorted(_ADAPTERS))
