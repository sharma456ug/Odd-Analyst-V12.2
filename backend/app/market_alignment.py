"""Join model probabilities to fresh, complete bookmaker 1X2 quotes.

This is analysis-only. It does not recommend stakes or execute wagers.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.market_store import _event_key


OUTCOME_KEYS = ("home", "draw", "away")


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
    if any(key not in model_probabilities for key in ("home_win", "draw", "away_win")):
        raise ValueError("model probabilities must include home_win, draw and away_win")

    event = {
        "competition": str(fixture["competition_code"]),
        "kickoff_utc": str(fixture["utc_date"]),
        "home_team": str(fixture["home_team"]),
        "away_team": str(fixture["away_team"]),
    }
    # Normalize kickoff to the same UTC representation used by market ingestion.
    kickoff = event["kickoff_utc"]
    if kickoff.endswith("Z"):
        kickoff = kickoff[:-1] + "+00:00"
    parsed_kickoff = datetime.fromisoformat(kickoff)
    if parsed_kickoff.tzinfo is None:
        raise ValueError("fixture kickoff must include a timezone")
    event["kickoff_utc"] = parsed_kickoff.astimezone(timezone.utc).isoformat(timespec="seconds")
    event_key = _event_key(event)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now_utc must be timezone-aware")
    cutoff = (now.astimezone(timezone.utc) - timedelta(minutes=freshness_minutes)).isoformat(timespec="seconds")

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

    model_map = {
        "home": float(model_probabilities["home_win"]),
        "draw": float(model_probabilities["draw"]),
        "away": float(model_probabilities["away_win"]),
    }
    providers = []
    for provider, quotes in sorted(by_provider.items()):
        if set(quotes) != set(OUTCOME_KEYS):
            providers.append({
                "provider_id": provider,
                "status": "incomplete_1x2_market",
                "available_selections": sorted(quotes),
            })
            continue
        timestamps = [quotes[key]["observed_at_utc"] for key in OUTCOME_KEYS]
        if any(value < cutoff for value in timestamps):
            providers.append({
                "provider_id": provider,
                "status": "stale_market",
                "oldest_quote_utc": min(timestamps),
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
        if overround <= 0:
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
            "Model probabilities are not established as calibrated.",
            "Probability deltas are analytical diagnostics, not a betting recommendation.",
        ],
    }
