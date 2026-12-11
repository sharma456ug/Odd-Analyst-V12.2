"""Leakage-aware expected-goals features from prior completed fixtures only."""
from __future__ import annotations

from typing import Any


def estimate_expected_goals(
    history: list[dict[str, Any]],
    home_team: str,
    away_team: str,
    *,
    min_team_matches: int = 3,
    min_league_matches: int = 10,
    prior_strength: float = 5.0,
) -> dict[str, Any]:
    """Estimate xG using venue-specific rates shrunk toward competition means.

    The caller must provide only completed fixtures earlier than the target kickoff.
    """
    if not home_team or not away_team or home_team == away_team:
        raise ValueError("Distinct home and away team names are required")
    if not 1 <= min_team_matches <= 20 or not 1 <= min_league_matches <= 100:
        raise ValueError("Invalid minimum sample configuration")
    if not 0 <= prior_strength <= 50:
        raise ValueError("prior_strength must be between 0 and 50")

    valid = []
    for row in history:
        try:
            if str(row.get("status", "")).upper() != "FINISHED":
                continue
            h, a = row.get("home_score"), row.get("away_score")
            if h is None or a is None:
                continue
            h, a = int(h), int(a)
            if h < 0 or a < 0:
                continue
            valid.append((str(row["home_team"]), str(row["away_team"]), h, a))
        except (KeyError, TypeError, ValueError):
            continue

    if len(valid) < min_league_matches:
        return {
            "ready": False,
            "reason": "insufficient_competition_history",
            "required_league_matches": min_league_matches,
            "available_league_matches": len(valid),
        }

    league_home = sum(x[2] for x in valid) / len(valid)
    league_away = sum(x[3] for x in valid) / len(valid)
    if league_home <= 0 or league_away <= 0:
        return {"ready": False, "reason": "invalid_competition_goal_baseline"}

    home_at_home = [x for x in valid if x[0] == home_team]
    away_at_away = [x for x in valid if x[1] == away_team]
    if len(home_at_home) < min_team_matches or len(away_at_away) < min_team_matches:
        return {
            "ready": False,
            "reason": "insufficient_team_venue_history",
            "required_team_matches_per_venue": min_team_matches,
            "home_team_home_matches": len(home_at_home),
            "away_team_away_matches": len(away_at_away),
        }

    def smoothed_rate(values: list[int], baseline: float) -> float:
        return (sum(values) + prior_strength * baseline) / (len(values) + prior_strength)

    home_attack = smoothed_rate([x[2] for x in home_at_home], league_home) / league_home
    away_defence = smoothed_rate([x[2] for x in away_at_away], league_home) / league_home
    away_attack = smoothed_rate([x[3] for x in away_at_away], league_away) / league_away
    home_defence = smoothed_rate([x[3] for x in home_at_home], league_away) / league_away

    home_xg = league_home * home_attack * away_defence
    away_xg = league_away * away_attack * home_defence
    # Bound extreme estimates; model API applies its own stricter input checks.
    home_xg = min(6.0, max(0.05, home_xg))
    away_xg = min(6.0, max(0.05, away_xg))

    return {
        "ready": True,
        "method": "venue_split_poisson_rates_with_league_shrinkage",
        "home_xg": home_xg,
        "away_xg": away_xg,
        "sample": {
            "competition_matches": len(valid),
            "home_team_home_matches": len(home_at_home),
            "away_team_away_matches": len(away_at_away),
            "prior_strength": prior_strength,
        },
        "league_baselines": {
            "home_goals_per_match": league_home,
            "away_goals_per_match": league_away,
        },
        "team_strengths": {
            "home_attack": home_attack,
            "home_defence": home_defence,
            "away_attack": away_attack,
            "away_defence": away_defence,
        },
        "limitations": [
            "Uses only the history supplied by the caller; temporal ordering is caller-enforced.",
            "No player availability, lineups, injuries, odds or schedule congestion adjustment.",
            "Not calibrated and not evidence of a profitable betting edge.",
        ],
    }
