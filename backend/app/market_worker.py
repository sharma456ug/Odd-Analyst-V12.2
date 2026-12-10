"""Dedicated, bounded Playwright market-collection worker.

The worker is inert unless market collection is enabled, the selected provider is
registered, and a reviewed adapter explicitly declares permitted access. No
provider-specific selectors or credentials belong in this module.
"""
from __future__ import annotations

import asyncio
import inspect
import os
from datetime import datetime, timezone
from typing import Any, Protocol
from urllib.parse import urlparse

from app.main import db, init_db
from app.market_ingest import MarketRecordError, normalize_market_observation
from app.market_store import ensure_market_schema, persist_market_observations
from app.playwright_provider import PlaywrightProviderConfig, PlaywrightReadOnlySession
from app.provider_registry import get_provider_adapter

MAX_OBSERVATIONS_PER_RUN = 250


class MarketProviderAdapter(Protocol):
    """Contract implemented by a reviewed provider-specific adapter."""
    config: PlaywrightProviderConfig
    start_urls: tuple[str, ...]

    async def extract_observations(self, page: Any) -> list[dict[str, Any]]:
        """Extract source-attributed observations from the current page."""
        ...


class MarketWorkerError(RuntimeError):
    """Raised when a provider collection cycle cannot safely proceed."""


def validate_registry_approval(
    provider_id: str,
    base_url: str,
    config: PlaywrightProviderConfig,
    registry_row: Any,
    environ: dict[str, str] | None = None,
) -> None:
    """Require a persisted verified adapter and matching server-side approval."""
    env = os.environ if environ is None else environ
    if not registry_row:
        raise MarketWorkerError("provider adapter is not registered")
    if registry_row["access_review_status"] != "verified" or not registry_row["enabled"]:
        raise MarketWorkerError("provider adapter is not verified and enabled")
    prefix = "BOOKMAKER_" + "".join(
        char if char.isalnum() else "_" for char in provider_id.upper()
    )
    if env.get(prefix + "_ACCESS_APPROVED", "false").lower() != "true":
        raise MarketWorkerError("server-side provider access approval is missing")
    configured_hosts = {
        host.strip().lower()
        for host in env.get(prefix + "_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    }
    adapter_hosts = {host.lower() for host in config.allowed_hosts}
    parsed = urlparse(base_url)
    if not configured_hosts or configured_hosts != adapter_hosts:
        raise MarketWorkerError("server-side host allowlist does not match the adapter")
    if not parsed.hostname or parsed.hostname.lower() not in configured_hosts:
        raise MarketWorkerError("registered provider host is not approved")


def validate_worker_registration(
    provider_id: str,
    adapter: MarketProviderAdapter,
    registry_row: Any,
) -> None:
    """Require the exact in-process adapter and versions approved in the DB."""
    registration = get_provider_adapter(provider_id)
    if not registration or registration.adapter is not adapter:
        raise MarketWorkerError("adapter is not registered in this worker process")
    if not registry_row:
        raise MarketWorkerError("provider adapter is not registered in the database")
    if (
        registration.adapter_version != registry_row["adapter_version"]
        or registration.mapping_version != registry_row["mapping_version"]
    ):
        raise MarketWorkerError("worker adapter versions do not match the reviewed registry")


def _validate_adapter(adapter: MarketProviderAdapter, base_url: str) -> None:
    config = adapter.config
    if not config.access_permitted:
        raise MarketWorkerError("provider access has not been approved")
    if not adapter.start_urls or len(adapter.start_urls) > config.max_pages:
        raise MarketWorkerError("adapter start_urls must fit within the configured page budget")
    parsed_base = urlparse(base_url)
    try:
        valid_base_port = parsed_base.port in (None, 443)
    except ValueError:
        valid_base_port = False
    if (
        parsed_base.scheme != "https" or not parsed_base.hostname
        or parsed_base.username or parsed_base.password or not valid_base_port
    ):
        raise MarketWorkerError("registered provider base URL is invalid")
    if parsed_base.hostname.lower() not in {host.lower() for host in config.allowed_hosts}:
        raise MarketWorkerError("registered provider host is not in the adapter allowlist")
    for url in adapter.start_urls:
        try:
            PlaywrightReadOnlySession(config).validate_target(url)
        except Exception as exc:
            raise MarketWorkerError(
                f"adapter URL rejected: {type(exc).__name__}"
            ) from exc


async def collect_provider_once(
    adapter: MarketProviderAdapter,
    *,
    base_url: str,
    session_factory: Any = PlaywrightReadOnlySession,
) -> list[dict[str, Any]]:
    """Fetch one bounded cycle and normalize the complete batch before persistence."""
    _validate_adapter(adapter, base_url)
    normalized: list[dict[str, Any]] = []
    async with session_factory(adapter.config) as session:
        for url in adapter.start_urls:
            page = await session.open(url)
            extracted = adapter.extract_observations(page)
            if inspect.isawaitable(extracted):
                extracted = await extracted
            if not isinstance(extracted, list):
                raise MarketWorkerError("adapter must return a list of observations")
            if len(normalized) + len(extracted) > MAX_OBSERVATIONS_PER_RUN:
                raise MarketWorkerError("observation batch exceeds the per-run limit")
            for raw in extracted:
                try:
                    normalized.append(
                        normalize_market_observation(raw, provider=adapter.config.provider_id)
                    )
                except MarketRecordError as exc:
                    raise MarketWorkerError(
                        f"provider observation rejected: {exc}"
                    ) from exc
    return normalized


def run_provider_collection(adapter: MarketProviderAdapter) -> dict[str, Any]:
    """Run at most one selected-provider collection cycle; disabled by default."""
    init_db()
    with db() as conn:
        settings = conn.execute(
            "SELECT active_provider_id, markets_enabled, scan_interval_minutes "
            "FROM bookmaker_settings WHERE id=1"
        ).fetchone()
        if not settings or not settings["markets_enabled"]:
            return {"status": "skipped", "reason": "market collection is OFF"}
        provider_id = settings["active_provider_id"]
        if provider_id != adapter.config.provider_id:
            return {
                "status": "skipped",
                "reason": "adapter does not match the selected bookmaker",
                "selected_provider_id": provider_id,
            }
        profile = conn.execute(
            "SELECT base_url, enabled FROM bookmaker_profiles WHERE provider_id=?",
            (provider_id,),
        ).fetchone()
        if not profile or not profile["enabled"]:
            return {"status": "skipped", "reason": "selected bookmaker is not enabled"}
        registry = conn.execute(
            """SELECT adapter_version, mapping_version, access_review_status, enabled
               FROM bookmaker_adapter_registry WHERE provider_id=?""",
            (provider_id,),
        ).fetchone()
        if provider_id == "betpawa_ug":
            return {
                "status": "blocked",
                "reason": "BetPawa automated browser access requires written authorization",
            }
        try:
            validate_worker_registration(provider_id, adapter, registry)
        except MarketWorkerError as exc:
            return {"status": "blocked", "reason": str(exc)}
        if not adapter.config.access_permitted:
            return {"status": "blocked", "reason": "provider access has not been approved"}
        try:
            validate_registry_approval(
                provider_id, profile["base_url"], adapter.config, registry
            )
        except MarketWorkerError as exc:
            return {"status": "blocked", "reason": str(exc)}
        interval = max(15, min(int(settings["scan_interval_minutes"]), 360))
        now = datetime.now(timezone.utc)
        bucket = int(now.timestamp()) // (interval * 60)
        idempotency_key = f"market-sync:{provider_id}:{bucket}"
        conn.execute(
            """INSERT OR IGNORE INTO job_ledger
               (idempotency_key, job_type, state, detail)
               VALUES (?, 'market_collection', 'queued', 'Bounded Playwright market sync')""",
            (idempotency_key,),
        )
        job = conn.execute(
            "SELECT id, state FROM job_ledger WHERE idempotency_key=?",
            (idempotency_key,),
        ).fetchone()
        if job["state"] == "succeeded":
            return {"status": "skipped", "reason": "this provider interval already succeeded"}
        claimed = conn.execute(
            """UPDATE job_ledger
               SET state='running', updated_at=CURRENT_TIMESTAMP, detail=?
               WHERE id=? AND (state IN ('queued', 'failed')
                   OR (state='running' AND updated_at < datetime('now', '-10 minutes')))""",
            (f"Collecting provider={provider_id}", job["id"]),
        )
        if claimed.rowcount != 1:
            return {"status": "skipped", "reason": "collection interval is already running"}
        base_url = profile["base_url"]

    try:
        observations = asyncio.run(
            collect_provider_once(adapter, base_url=base_url)
        )
        with db() as conn:
            ensure_market_schema(conn)
            configured_cap = int(os.getenv("SNIPER_MAX_MARKET_SNAPSHOTS", "100000"))
            cap = max(1, min(configured_cap, 100000))
            result = persist_market_observations(conn, observations, max_rows=cap) if observations else {
                "accepted": 0, "new_rows": 0, "duplicates": 0,
                "retained": 0, "removed_for_capacity": 0,
            }
            conn.execute(
                """UPDATE job_ledger
                   SET state='succeeded', updated_at=CURRENT_TIMESTAMP, detail=?
                   WHERE id=?""",
                (f"provider={provider_id} accepted={result['accepted']} "
                 f"new={result['new_rows']} duplicates={result['duplicates']}", job["id"]),
            )
        return {
            "status": "succeeded",
            "provider_id": provider_id,
            **result,
            "analysis_only": True,
            "automated_betting": False,
        }
    except Exception as exc:
        with db() as conn:
            conn.execute(
                """UPDATE job_ledger
                   SET state='failed', updated_at=CURRENT_TIMESTAMP, detail=?
                   WHERE id=?""",
                (f"{type(exc).__name__}: {str(exc)[:700]}", job["id"]),
            )
        raise


if __name__ == "__main__":
    raise SystemExit(
        "No provider adapter is configured. Collection remains disabled; "
        "invoke run_provider_collection(adapter) from an approved worker entrypoint."
    )
