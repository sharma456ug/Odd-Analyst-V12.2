import pytest

from app.features import estimate_expected_goals


def sample_history():
    rows = []
    for i in range(12):
        rows.append({
            "status": "FINISHED",
            "home_team": "Alpha" if i < 4 else f"Team{i}",
            "away_team": "Beta" if i < 4 else f"Other{i}",
            "home_score": 2 if i % 2 == 0 else 1,
            "away_score": 1 if i % 3 else 0,
        })
    for i in range(4):
        rows.append({
            "status": "FINISHED", "home_team": f"Rival{i}", "away_team": "Beta",
            "home_score": 1, "away_score": 1 if i % 2 else 2,
        })
    return rows


def test_estimator_returns_expected_goals_with_sufficient_history():
    result = estimate_expected_goals(sample_history(), "Alpha", "Beta")
    assert result["ready"] is True
    assert 0.05 <= result["home_xg"] <= 6
    assert 0.05 <= result["away_xg"] <= 6
    assert result["sample"]["home_team_home_matches"] == 4
    assert result["sample"]["away_team_away_matches"] == 4


def test_estimator_refuses_small_league_sample():
    result = estimate_expected_goals(sample_history()[:5], "Alpha", "Beta")
    assert result["ready"] is False
    assert result["reason"] == "insufficient_competition_history"


def test_estimator_refuses_small_team_venue_sample():
    history = sample_history()
    result = estimate_expected_goals(history, "Missing Home", "Beta")
    assert result["ready"] is False
    assert result["reason"] == "insufficient_team_venue_history"


def test_estimator_ignores_unfinished_or_invalid_scores():
    history = sample_history() + [{
        "status": "SCHEDULED", "home_team": "Alpha", "away_team": "Beta",
        "home_score": 99, "away_score": 99,
    }]
    result = estimate_expected_goals(history, "Alpha", "Beta")
    assert result["ready"] is True
    assert result["sample"]["competition_matches"] == 16


def test_estimator_rejects_same_team():
    with pytest.raises(ValueError):
        estimate_expected_goals(sample_history(), "Alpha", "Alpha")
