"""Transparent Dixon-Coles scoreline model.

Inputs are expected-goal estimates supplied by a separately validated feature pipeline.
This module does not fetch odds, place bets, or claim calibrated performance.
"""
from __future__ import annotations

import math
from typing import Any


def _poisson_pmf(rate: float, goals: int) -> float:
    return math.exp(-rate) * (rate ** goals) / math.factorial(goals)


def predict_scoreline(
    home_xg: float,
    away_xg: float,
    *,
    rho: float = 0.0,
    max_goals: int = 10,
) -> dict[str, Any]:
    """Return a normalized truncated score matrix and derived market probabilities."""
    for name, value in (("home_xg", home_xg), ("away_xg", away_xg)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be numeric")
        if not math.isfinite(value) or not 0.05 <= value <= 6.0:
            raise ValueError(f"{name} must be finite and between 0.05 and 6.0")
    if isinstance(rho, bool) or not isinstance(rho, (int, float)):
        raise ValueError("rho must be numeric")
    if not math.isfinite(rho) or not -0.2 <= rho <= 0.2:
        raise ValueError("rho must be finite and between -0.2 and 0.2")
    if isinstance(max_goals, bool) or not isinstance(max_goals, int) or not 6 <= max_goals <= 12:
        raise ValueError("max_goals must be an integer between 6 and 12")

    matrix: list[list[float]] = []
    for home_goals in range(max_goals + 1):
        row = []
        for away_goals in range(max_goals + 1):
            probability = _poisson_pmf(home_xg, home_goals) * _poisson_pmf(away_xg, away_goals)
            if home_goals == 0 and away_goals == 0:
                probability *= 1 - home_xg * away_xg * rho
            elif home_goals == 0 and away_goals == 1:
                probability *= 1 + home_xg * rho
            elif home_goals == 1 and away_goals == 0:
                probability *= 1 + away_xg * rho
            elif home_goals == 1 and away_goals == 1:
                probability *= 1 - rho
            if probability < 0:
                raise ValueError("rho and expected goals produce an invalid low-score adjustment")
            row.append(probability)
        matrix.append(row)

    total = sum(sum(row) for row in matrix)
    if not math.isfinite(total) or total <= 0:
        raise ValueError("score probability matrix could not be normalized")
    matrix = [[p / total for p in row] for row in matrix]

    home_win = draw = away_win = over_2_5 = btts_yes = 0.0
    scorelines = []
    for h, row in enumerate(matrix):
        for a, probability in enumerate(row):
            if h > a:
                home_win += probability
            elif h == a:
                draw += probability
            else:
                away_win += probability
            if h + a >= 3:
                over_2_5 += probability
            if h > 0 and a > 0:
                btts_yes += probability
            scorelines.append({
                "score": f"{h}-{a}",
                "home_goals": h,
                "away_goals": a,
                "probability": probability,
            })

    scorelines.sort(key=lambda item: item["probability"], reverse=True)
    return {
        "model": "dixon_coles",
        "model_version": "0.1.0",
        "inputs": {"home_xg": float(home_xg), "away_xg": float(away_xg), "rho": float(rho)},
        "probabilities": {
            "home_win": home_win,
            "draw": draw,
            "away_win": away_win,
            "over_2_5": over_2_5,
            "under_2_5": 1.0 - over_2_5,
            "btts_yes": btts_yes,
            "btts_no": 1.0 - btts_yes,
        },
        "top_scorelines": scorelines[:5],
        "matrix_max_goals": max_goals,
        "truncated_matrix_mass_before_normalization": total,
        "limitations": [
            "Expected goals are inputs, not learned from fixture data by this module.",
            "Probabilities are normalized over a finite score grid.",
            "No calibration or out-of-sample performance is claimed.",
            "No bookmaker margin, odds value, or stake recommendation is calculated.",
        ],
    }
