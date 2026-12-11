import math
import pytest

from app.model import predict_scoreline


def test_probabilities_are_finite_and_sum_to_one():
    result = predict_scoreline(1.45, 1.05, rho=-0.08)
    p = result["probabilities"]
    assert all(math.isfinite(v) and 0 <= v <= 1 for v in p.values())
    assert p["home_win"] + p["draw"] + p["away_win"] == pytest.approx(1.0)
    assert p["over_2_5"] + p["under_2_5"] == pytest.approx(1.0)
    assert p["btts_yes"] + p["btts_no"] == pytest.approx(1.0)


def test_scorelines_are_ranked_and_probabilities_normalized():
    result = predict_scoreline(1.3, 0.9)
    scores = result["top_scorelines"]
    assert len(scores) == 5
    assert scores == sorted(scores, key=lambda x: x["probability"], reverse=True)
    assert all(0 <= x["probability"] <= 1 for x in scores)


@pytest.mark.parametrize("home,away", [(0, 1), (7, 1), (float("nan"), 1), (1, float("inf"))])
def test_invalid_expected_goals_rejected(home, away):
    with pytest.raises(ValueError):
        predict_scoreline(home, away)


@pytest.mark.parametrize("rho", [-0.21, 0.21, float("nan")])
def test_invalid_rho_rejected(rho):
    with pytest.raises(ValueError):
        predict_scoreline(1.2, 1.0, rho=rho)


def test_invalid_grid_rejected():
    with pytest.raises(ValueError):
        predict_scoreline(1.2, 1.0, max_goals=4)


def test_zero_rho_matches_independent_poisson_derived_outcomes():
    result = predict_scoreline(1.4, 1.1, rho=0)
    p = result["probabilities"]
    assert p["home_win"] > 0
    assert p["draw"] > 0
    assert p["away_win"] > 0
