from app.evaluation import evaluate_walk_forward


def build_history():
    rows = []
    teams = ["A", "B", "C", "D", "E", "F"]
    match_id = 0
    for round_no in range(12):
        for i in range(0, len(teams), 2):
            home = teams[(i + round_no) % len(teams)]
            away = teams[(i + round_no + 1) % len(teams)]
            if home == away:
                continue
            match_id += 1
            rows.append({
                "status": "FINISHED",
                "utc_date": f"2025-{(match_id - 1) // 28 + 1:02d}-{(match_id - 1) % 28 + 1:02d}T12:00:00Z",
                "home_team": home,
                "away_team": away,
                "home_score": 2 if match_id % 3 else 0,
                "away_score": 1 if match_id % 2 else 0,
            })
    return rows


def test_walk_forward_returns_metrics_without_future_data_shortcut():
    result = evaluate_walk_forward(build_history(), evaluation_limit=10)
    assert result["status"] == "evaluated"
    assert result["method"] == "chronological_walk_forward"
    assert result["evaluated"] > 0
    assert 0 <= result["mean_brier"] <= 1
    assert result["mean_log_loss"] >= 0


def test_walk_forward_refuses_small_dataset():
    result = evaluate_walk_forward(build_history()[:5])
    assert result["status"] == "insufficient_data"


def test_walk_forward_rejects_oversized_evaluation():
    try:
        evaluate_walk_forward(build_history(), evaluation_limit=201)
    except ValueError as exc:
        assert "between 1 and 200" in str(exc)
    else:
        raise AssertionError("oversized evaluation must be rejected")
