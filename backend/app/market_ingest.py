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


class MarketRecordError(ValueError):
    """Raised when an observed market record is incomplete or invalid."""


def normalize_market_observation(
    raw: dict[str, Any], *, provider: str = "betpawa_ug"
) -> dict[str, Any]:
    """Validate and normalize one observed market selection.

    Odds are stored as decimal prices; probabilities are never inferred here.
    Historical observations are append-only and require an observation time.
    """
    if not isinstance(raw, dict):
        raise MarketRecordError("market observation must be an object")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,47}", provider):
        raise MarketRecordError("provider identifier is invalid")

    required = (
        "event_id", "market_key", "selection_key", "competition",
        "kickoff_utc", "home_team", "away_team", "market_name",
        "selection_name", "decimal_odds", "observed_at_utc", "source_url",
    )
    missing = [key for key in required if raw.get(key) in (None, "")]
    if missing:
        raise MarketRecordError("missing required fields: " + ", ".join(missing))

    odds = raw["decimal_odds"]
    if isinstance(odds, bool):
        raise MarketRecordError("decimal_odds must be a finite number greater than 1")
    try:
        odds = float(odds)
    except (TypeError, ValueError) as exc:
        raise MarketRecordError("decimal_odds must be numeric") from exc
    if not math.isfinite(odds) or odds <= 1.0 or odds > 10000:
        raise MarketRecordError("decimal_odds must be finite and between 1 and 10000")

    source = urlparse(str(raw["source_url"]))
    if source.scheme != "https" or not source.hostname or source.username or source.password:
        raise MarketRecordError("source_url must be an HTTPS URL without embedded credentials")
    if len(str(raw["source_url"])) > 1000:
        raise MarketRecordError("source_url is too long")

    observed = str(raw["observed_at_utc"]).replace("Z", "+00:00")
    kickoff = str(raw["kickoff_utc"]).replace("Z", "+00:00")
    try:
        observed_dt = datetime.fromisoformat(observed)
        kickoff_dt = datetime.fromisoformat(kickoff)
    except ValueError as exc:
        raise MarketRecordError("timestamps must be ISO-8601") from exc
    if observed_dt.tzinfo is None or kickoff_dt.tzinfo is None:
        raise MarketRecordError("timestamps must include a timezone")
    observed_utc = observed_dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    kickoff_utc = kickoff_dt.astimezone(timezone.utc).isoformat(timespec="seconds")

    status = str(raw.get("selection_status", "ACTIVE")).strip().upper()
    if status not in {"ACTIVE", "SUSPENDED", "CLOSED", "SETTLED", "UNKNOWN"}:
        status = "UNKNOWN"

    return {
        "provider": provider,
        "event_id": str(raw["event_id"]).strip(),
        "competition": str(raw["competition"]).strip(),
        "kickoff_utc": kickoff_utc,
        "home_team": str(raw["home_team"]).strip(),
        "away_team": str(raw["away_team"]).strip(),
        "event_status": str(raw.get("event_status", "UNKNOWN")).strip().upper(),
        "market_key": str(raw["market_key"]).strip(),
        "market_name": str(raw["market_name"]).strip(),
        "selection_key": str(raw["selection_key"]).strip(),
        "selection_name": str(raw["selection_name"]).strip(),
        "decimal_odds": odds,
        "selection_status": status,
        "observed_at_utc": observed_utc,
        "source_url": str(raw["source_url"]).strip(),
        "source_event_updated_at": raw.get("source_event_updated_at"),
    }
