"""Provider-neutral, read-only market observation normalization.

This module deliberately does not automate bookmaker pages. A permitted browser
adapter must extract page data and pass it here after site-access review.
"""
from __future__ import annotations

import math
import re
from urllib.parse import urlparse
from datetime import datetime, timezone
from typing import Any

from app.provider_market_mapping import MarketMappingError, map_provider_market


class MarketRecordError(ValueError):
    """Raised when an observed market record is incomplete or invalid."""


_TEXT_LIMITS = {
    "event_id": 128,
    "competition": 120,
    "home_team": 120,
    "away_team": 120,
    "market_key": 64,
    "market_name": 120,
    "selection_key": 64,
    "selection_name": 120,
}


def _required_text(raw: dict[str, Any], key: str, max_length: int) -> str:
    value = raw.get(key)
    if not isinstance(value, str):
        raise MarketRecordError(f"{key} must be a string")
    value = value.strip()
    if not value:
        raise MarketRecordError(f"{key} must not be empty")
    if len(value) > max_length:
        raise MarketRecordError(f"{key} exceeds {max_length} characters")
    if any(ord(char) < 32 for char in value):
        raise MarketRecordError(f"{key} contains control characters")
    return value


def _timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MarketRecordError(f"{field} must be an ISO-8601 timestamp")
    value = value.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise MarketRecordError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise MarketRecordError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def normalize_market_observation(
    raw: dict[str, Any], *, provider: str = "betpawa_ug"
) -> dict[str, Any]:
    """Validate and normalize one observed market selection.

    Odds are stored as decimal prices; probabilities are never inferred here.
    Historical observations are append-only and require an observation time.
    """
    if not isinstance(raw, dict):
        raise MarketRecordError("market observation must be an object")
    if not isinstance(provider, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,47}", provider):
        raise MarketRecordError("provider identifier is invalid")

    normalized_raw = dict(raw)
    mapping_version = raw.get("mapping_version")
    if "provider_market_name" in raw or "provider_selection_name" in raw:
        if "provider_market_name" not in raw or "provider_selection_name" not in raw:
            raise MarketRecordError("provider market and selection labels must be supplied together")
        try:
            mapped = map_provider_market(
                raw["provider_market_name"],
                raw["provider_selection_name"],
                line=raw.get("market_line"),
            )
        except MarketMappingError as exc:
            raise MarketRecordError(str(exc)) from exc
        normalized_raw["market_key"] = mapped["market_key"]
        normalized_raw["selection_key"] = mapped["selection_key"]
        normalized_raw["market_name"] = raw["provider_market_name"]
        normalized_raw["selection_name"] = raw["provider_selection_name"]
        mapping_version = mapped["mapping_version"]

    fields = {
        key: _required_text(normalized_raw, key, limit)
        for key, limit in _TEXT_LIMITS.items()
    }
    kickoff_utc = _timestamp(raw.get("kickoff_utc"), "kickoff_utc")
    observed_utc = _timestamp(raw.get("observed_at_utc"), "observed_at_utc")

    odds = raw.get("decimal_odds")
    if isinstance(odds, bool):
        raise MarketRecordError("decimal_odds must be a finite number greater than 1")
    try:
        odds = float(odds)
    except (TypeError, ValueError) as exc:
        raise MarketRecordError("decimal_odds must be numeric") from exc
    if not math.isfinite(odds) or odds <= 1.0 or odds > 10000:
        raise MarketRecordError("decimal_odds must be finite and between 1 and 10000")

    source_url = raw.get("source_url")
    if not isinstance(source_url, str):
        raise MarketRecordError("source_url must be a string")
    source_url = source_url.strip()
    if len(source_url) > 1000:
        raise MarketRecordError("source_url is too long")
    source = urlparse(source_url)
    try:
        valid_port = source.port in (None, 443)
    except ValueError:
        valid_port = False
    if (
        source.scheme != "https" or not source.hostname or source.username
        or source.password or not valid_port
    ):
        raise MarketRecordError("source_url must be a public HTTPS URL without credentials or a custom port")

    status = str(raw.get("selection_status", "ACTIVE")).strip().upper()
    if status not in {"ACTIVE", "SUSPENDED", "CLOSED", "SETTLED", "UNKNOWN"}:
        status = "UNKNOWN"
    event_status = str(raw.get("event_status", "UNKNOWN")).strip().upper()
    if not event_status or len(event_status) > 32:
        event_status = "UNKNOWN"

    return {
        "provider": provider,
        "event_id": fields["event_id"],
        "competition": fields["competition"],
        "kickoff_utc": kickoff_utc,
        "home_team": fields["home_team"],
        "away_team": fields["away_team"],
        "event_status": event_status,
        "market_key": fields["market_key"],
        "market_name": fields["market_name"],
        "selection_key": fields["selection_key"],
        "selection_name": fields["selection_name"],
        "decimal_odds": odds,
        "selection_status": status,
        "observed_at_utc": observed_utc,
        "source_url": source_url,
        "source_event_updated_at": raw.get("source_event_updated_at"),
        "mapping_version": mapping_version,
    }
