"""Join model probabilities to fresh, complete bookmaker 1X2 quotes.

This is analysis-only. It does not recommend stakes or execute wagers.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from app.market_store import _event_key


OUTCOME_KEYS = ("home", "draw", "away")
MODEL_KEYS = ("home_win", "draw", "away_win")
FUTURE_CLOCK_SKEW = timedelta(minutes=2)


def _parse_utc(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _validate_model_probabilities(values: dict[str, float]) -> dict[str, float]:
    if not isinstance(values, dict) or any(key not in values for key in MODEL_KEYS):
        raise ValueError("model probabilities must include home_win, draw and away_win")
    normalized: dict[str, float] = {}
    for key in MODEL_KEYS:
        try:
            value = float(values[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must be a finite probability") from exc
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"{key} must be a finite probability between 0 and 1")
        normalized[key] = value
    if not math.isclose(sum(normalized.values()), 1.0, rel_tol=0.0, abs_tol=1e-6):
        raise ValueError("model probabilities must sum to 1")
    return {
        "home": normalized["home_win"],
        "draw": normalized["draw"],
        "away": normalized["away_win"],
    }


def align_model_with_market(
    conn: Any,
    fixture: dict[str, Any],
    model_probabilities: dict[str, float],
    *,
    freshness_minutes: int = 15,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Calculate de-vigged 1X2 market probabilities and model deltas.

    Only complete, active, fresh three-way quote sets are eligible. No fuzzy
    event matching or incomplete-market probability inference is performed.
    """
    if not 1 <= freshness_minutes <= 120:
        raise ValueError("freshness_minutes must be between 1 and 120")
    model_map = _validate_model_probabilities(model_probabilities)

    event = {
        "competition": str(fixture["competition_code"]),
        "kickoff_utc": str(fixture["utc_date"]),
        "home_team": str(fixture["home_team"]),
        "away_team": str(fixture["away_team"]),
    }
    # Normalize kickoff to the same UTC representation used by market ingestion.
    parsed_kickoff = _parse_utc(event["kickoff_utc"], "fixture kickoff")
    event["kickoff_utc"] = parsed_kickoff.isoformat(timespec="seconds")
    event_key = _event_key(event)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now_utc must be timezone-aware")
    now = now.astimezone(timezone.utc)
    cutoff = now - timedelta(minutes=freshness_minutes)
    future_limit = now + FUTURE_CLOCK_SKEW

    rows = conn.execute(
        """SELECT provider_id, selection_key, decimal_odds, selection_status,
                  observed_at_utc, event_id, source_url
           FROM market_snapshots
           WHERE event_key=? AND market_key='1x2'
             AND selection_key IN ('home','draw','away')
           ORDER BY observed_at_utc DESC, id DESC LIMIT 300""",
        (event_key,),
    ).fetchall()

    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        latest.setdefault(row["provider_id"] + "|" + row["selection_key"], row)

    by_provider: dict[str, dict[str, Any]] = {}
    for row in latest.values():
        provider = row["provider_id"]
        by_provider.setdefault(provider, {})[row["selection_key"]] = row

    providers = []
    for provider, quotes in sorted(by_provider.items()):
        if set(quotes) != set(OUTCOME_KEYS):
            providers.append({
                "provider_id": provider,
                "status": "incomplete_1x2_market",
                "available_selections": sorted(quotes),
            })
            continue

        observed_times = {
            key: _parse_utc(quotes[key]["observed_at_utc"], "market observation")
            for key in OUTCOME_KEYS
        }
        if any(value > future_limit for value in observed_times.values()):
            providers.append({
                "provider_id": provider,
                "status": "future_dated_market_observation",
                "clock_skew_tolerance_seconds": int(FUTURE_CLOCK_SKEW.total_seconds()),
            })
            continue
        if any(value < cutoff for value in observed_times.values()):
            providers.append({
                "provider_id": provider,
                "status": "stale_market",
                "oldest_quote_utc": min(observed_times.values()).isoformat(timespec="seconds"),
                "freshness_minutes": freshness_minutes,
            })
            continue
        if any(quotes[key]["selection_status"] != "ACTIVE" for key in OUTCOME_KEYS):
            providers.append({
                "provider_id": provider,
                "status": "suspended_or_closed_selection",
            })
            continue

        odds = {key: float(quotes[key]["decimal_odds"]) for key in OUTCOME_KEYS}
        implied = {key: 1.0 / odds[key] for key in OUTCOME_KEYS}
        overround = sum(implied.values())
        if not math.isfinite(overround) or overround <= 0:
            providers.append({"provider_id": provider, "status": "invalid_market_prices"})
            continue
        fair = {key: implied[key] / overround for key in OUTCOME_KEYS}
        providers.append({
            "provider_id": provider,
            "status": "comparable",
            "event_ids": {key: quotes[key]["event_id"] for key in OUTCOME_KEYS},
            "quotes": {
                key: {
                    "decimal_odds": odds[key],
                    "observed_at_utc": quotes[key]["observed_at_utc"],
                    "source_url": quotes[key]["source_url"],
                } for key in OUTCOME_KEYS
            },
            "raw_implied_probabilities": implied,
            "overround": overround - 1.0,
            "de_vigged_probabilities": fair,
            "model_minus_market_probability": {
                key: model_map[key] - fair[key] for key in OUTCOME_KEYS
            },
            "analysis_only": True,
            "bet_decision": "NO_BET_AUTOMATION",
        })

    return {
        "event_key": event_key,
        "market_key": "1x2",
        "freshness_minutes": freshness_minutes,
        "model_probabilities": model_map,
        "providers": providers,
        "matching_rule": "exact normalized competition, kickoff, home/away teams and canonical 1x2 selection keys",
        "limitations": [
            "Requires all three active 1X2 selections from the same provider.",
            "Uses only fresh observations within the configured age limit.",
            "Future-dated observations beyond two minutes of clock skew are excluded.",
            "Model probabilities are not established as calibrated.",
            "Probability deltas are analytical diagnostics, not a betting recommendation.",
        ],
    }
