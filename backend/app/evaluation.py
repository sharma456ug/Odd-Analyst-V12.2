"""Chronological, leakage-aware evaluation of the current 1X2 model."""
from __future__ import annotations

import math
from typing import Any

from app.features import estimate_expected_goals
from app.model import predict_scoreline


def evaluate_walk_forward(
    fixtures: list[dict[str, Any]],
    *,
    evaluation_limit: int = 200,
    min_team_matches: int = 3,
    min_league_matches: int = 10,
) -> dict[str, Any]:
    """Evaluate newest fixtures using only earlier completed matches."""
    if isinstance(evaluation_limit, bool) or not isinstance(evaluation_limit, int):
        raise ValueError("evaluation_limit must be an integer")
    if not 1 <= evaluation_limit <= 200:
        raise ValueError("evaluation_limit must be between 1 and 200")

    completed = []
    for row in fixtures:
        try:
            if str(row.get("status", "")).upper() != "FINISHED":
                continue
            if row.get("home_score") is None or row.get("away_score") is None:
                continue
            if not row.get("utc_date") or not row.get("home_team") or not row.get("away_team"):
                continue
            completed.append(row)
        except AttributeError:
            continue
    completed.sort(key=lambda row: str(row["utc_date"]))

    if len(completed) <= min_league_matches:
        return {
            "status": "insufficient_data",
            "reason": "not_enough_completed_fixtures",
            "available": len(completed),
            "minimum_required": min_league_matches + 1,
        }

    start = max(min_league_matches, len(completed) - evaluation_limit)
    history: list[dict[str, Any]] = completed[:start]
    evaluated = []
    skipped = 0

    for target in completed[start:]:
        estimate = estimate_expected_goals(
            history, target["home_team"], target["away_team"],
            min_team_matches=min_team_matches,
            min_league_matches=min_league_matches,
        )
        if not estimate["ready"]:
            skipped += 1
            history.append(target)
            continue
        prediction = predict_scoreline(estimate["home_xg"], estimate["away_xg"])
        p = prediction["probabilities"]
        if target["home_score"] > target["away_score"]:
            outcome = "HOME"
        elif target["home_score"] < target["away_score"]:
            outcome = "AWAY"
        else:
            outcome = "DRAW"
        actual = {
            "HOME": (1.0, 0.0, 0.0),
            "DRAW": (0.0, 1.0, 0.0),
            "AWAY": (0.0, 0.0, 1.0),
        }[outcome]
        predicted = (p["home_win"], p["draw"], p["away_win"])
        brier = sum((a - q) ** 2 for a, q in zip(actual, predicted)) / 3.0
        actual_probability = {
            "HOME": p["home_win"],
            "DRAW": p["draw"],
            "AWAY": p["away_win"],
        }[outcome]
        evaluated.append({
            "fixture_date": target["utc_date"],
            "home_team": target["home_team"],
            "away_team": target["away_team"],
            "actual_outcome": outcome,
            "brier_score": brier,
            "log_loss": -math.log(max(1e-15, actual_probability)),
        })
        # Add the actual result only after this fixture has been evaluated.
        history.append(target)

    if not evaluated:
        return {
            "status": "insufficient_data",
            "reason": "team_venue_history_thresholds_not_met",
            "available": len(completed),
            "skipped": skipped,
            "evaluated": 0,
        }

    return {
        "status": "evaluated",
        "method": "chronological_walk_forward",
        "model": "dixon_coles",
        "model_version": "0.1.0",
        "fixtures_available": len(completed),
        "evaluation_requested": min(evaluation_limit, len(completed) - start),
        "evaluated": len(evaluated),
        "skipped_insufficient_history": skipped,
        "mean_brier": sum(x["brier_score"] for x in evaluated) / len(evaluated),
        "mean_log_loss": sum(x["log_loss"] for x in evaluated) / len(evaluated),
        "results": evaluated,
        "limitations": [
            "Only completed fixtures supplied by the caller are evaluated.",
            "Only the current simple expected-goals estimator is evaluated.",
            "This is historical validation, not a guarantee of future performance.",
            "Small samples are noisy and do not establish profitability.",
        ],
    }
