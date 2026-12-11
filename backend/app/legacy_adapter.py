"""Read-only compatibility projection for the preserved V12.2 browser engine.

This module never mutates legacy games, localStorage, or prediction history.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.market_store import _event_key


REQUIRED_QUOTES = {
    ("1x2", "home"): "home",
    ("1x2", "draw"): "draw",
    ("1x2", "away"): "away",
    ("over_under_2_5", "over"): "o25",
}


def build_legacy_candidate(
    conn: Any,
    fixture: dict[str, Any],
    *,
    freshness_minutes: int = 15,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Build a legacy-shaped candidate only from a complete fresh same-book set."""
    if not 1 <= freshness_minutes <= 120:
        raise ValueError("freshness_minutes must be between 1 and 120")
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now_utc must be timezone-aware")
    now = now.astimezone(timezone.utc)
    cutoff = now - timedelta(minutes=freshness_minutes)
    kickoff_raw = str(fixture["utc_date"])
    try:
        parsed_kickoff = datetime.fromisoformat(
            kickoff_raw[:-1] + "+00:00" if kickoff_raw.endswith("Z") else kickoff_raw
        )
    except ValueError as exc:
        raise ValueError("fixture kickoff must be an ISO-8601 timestamp") from exc
    if parsed_kickoff.tzinfo is None or parsed_kickoff.utcoffset() is None:
        raise ValueError("fixture kickoff must include a timezone")
    event = {
        "competition": str(fixture["competition_code"]),
        "kickoff_utc": parsed_kickoff.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "home_team": str(fixture["home_team"]),
        "away_team": str(fixture["away_team"]),
    }
    event_key = _event_key(event)
    settings = conn.execute(
        "SELECT active_provider_id FROM bookmaker_settings WHERE id=1"
    ).fetchone()
    if not settings or not settings["active_provider_id"]:
        return {
            "status": "not_ready",
            "candidate": None,
            "event_key": event_key,
            "reason": "no_active_bookmaker_selected",
            "integration_policy": "preview_only_no_legacy_state_mutation",
        }
    active_provider = str(settings["active_provider_id"])
    profile = conn.execute(
        "SELECT enabled FROM bookmaker_profiles WHERE provider_id=?",
        (active_provider,),
    ).fetchone()
    if not profile or not profile["enabled"]:
        return {
            "status": "not_ready",
            "candidate": None,
            "event_key": event_key,
            "active_provider_id": active_provider,
            "reason": "selected_bookmaker_profile_missing_or_disabled",
            "integration_policy": "preview_only_no_legacy_state_mutation",
        }
    rows = conn.execute(
        """SELECT provider_id, market_key, selection_key, decimal_odds,
                  selection_status, observed_at_utc, event_id, source_url
           FROM market_snapshots
           WHERE event_key=?
             AND ((market_key='1x2' AND selection_key IN ('home','draw','away'))
               OR (market_key='over_under_2_5' AND selection_key='over'))
           ORDER BY observed_at_utc DESC, id DESC LIMIT 500""",
        (event_key,),
    ).fetchall()

    latest: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["provider_id"], row["market_key"], row["selection_key"])
        latest.setdefault(key, row)

    # Respect the selected bookmaker exactly. Never silently fall back to another provider.
    providers = [active_provider] if any(key[0] == active_provider for key in latest) else [active_provider]
    rejected = []
    for provider in providers:
        selected = {
            (market, selection): latest.get((provider, market, selection))
            for market, selection in REQUIRED_QUOTES
        }
        missing = [f"{market}:{selection}" for (market, selection), row in selected.items() if row is None]
        if missing:
            rejected.append({"provider_id": provider, "reason": "incomplete_required_markets", "missing": missing})
            continue

        invalid = []
        for key, row in selected.items():
            try:
                stamp = row["observed_at_utc"]
                parsed = datetime.fromisoformat(stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp)
                if parsed.tzinfo is None or parsed.utcoffset() is None:
                    raise ValueError
                parsed = parsed.astimezone(timezone.utc)
                if parsed < cutoff or parsed > now + timedelta(minutes=2):
                    invalid.append(f"{key[0]}:{key[1]}:timestamp")
                if row["selection_status"] != "ACTIVE":
                    invalid.append(f"{key[0]}:{key[1]}:not_active")
                odds = float(row["decimal_odds"])
                if not 1.0 < odds <= 10000:
                    invalid.append(f"{key[0]}:{key[1]}:invalid_odds")
            except (TypeError, ValueError, AttributeError):
                invalid.append(f"{key[0]}:{key[1]}:invalid_observation")
        if invalid:
            rejected.append({"provider_id": provider, "reason": "quotes_not_fresh_active_and_valid", "details": invalid})
            continue

        odds = {
            legacy_key: float(selected[market_selection]["decimal_odds"])
            for market_selection, legacy_key in REQUIRED_QUOTES.items()
        }
        quote_metadata = {
            f"{market}:{selection}": {
                "provider_id": provider,
                "provider_event_id": selected[(market, selection)]["event_id"],
                "observed_at_utc": selected[(market, selection)]["observed_at_utc"],
                "source_url": selected[(market, selection)]["source_url"],
            }
            for market, selection in REQUIRED_QUOTES
        }
        return {
            "status": "candidate_ready",
            "candidate": {
                "id": f"backend:{fixture['match_id']}",
                "home": fixture["home_team"],
                "away": fixture["away_team"],
                "league": fixture["competition_code"],
                "start": fixture["utc_date"],
                "odds": odds,
                "openOdds": {},
            },
            "provenance": {
                "backend_fixture_id": fixture["match_id"],
                "provider_id": provider,
                "active_provider_id": active_provider,
                "event_key": event_key,
                "quote_metadata": quote_metadata,
                "freshness_minutes": freshness_minutes,
                "model_version": "legacy-engine-input-only",
            },
            "integration_policy": "preview_only_no_legacy_state_mutation",
        }

    return {
        "status": "not_ready",
        "candidate": None,
        "event_key": event_key,
        "active_provider_id": active_provider,
        "required_markets": ["1x2:home", "1x2:draw", "1x2:away", "over_under_2_5:over"],
        "rejected_providers": rejected,
        "integration_policy": "preview_only_no_legacy_state_mutation",
    }
