import sqlite3
from datetime import datetime, timezone

import pytest

from app.market_alignment import align_model_with_market
from app.market_ingest import normalize_market_observation
from app.market_store import ensure_market_schema, persist_market_observations


def observation(selection, odds, observed="2026-12-10T10:00:00Z", status="ACTIVE"):
    names = {"home": "Kampala FC", "draw": "Draw", "away": "Entebbe FC"}
    return normalize_market_observation({
        "event_id": "event-1",
        "competition": "UGANDA PREMIER LEAGUE",
        "kickoff_utc": "2026-12-12T15:00:00Z",
        "home_team": "Kampala FC",
        "away_team": "Entebbe FC",
        "event_status": "SCHEDULED",
        "market_key": "1x2",
        "market_name": "Full Time Result",
        "selection_key": selection,
        "selection_name": names[selection],
        "decimal_odds": odds,
        "selection_status": status,
        "observed_at_utc": observed,
        "source_url": "https://bookmaker.example/event/1",
    }, provider="book_a")


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    ensure_market_schema(db)
    yield db
    db.close()


def fixture():
    return {
        "competition_code": "uganda premier league",
        "utc_date": "2026-12-12T15:00:00Z",
        "home_team": "Kampala FC",
        "away_team": "Entebbe FC",
    }


def model():
    return {"home_win": 0.50, "draw": 0.25, "away_win": 0.25}


def test_complete_fresh_market_is_devigged_and_aligned(conn):
    persist_market_observations(conn, [
        observation("home", 2.0),
        observation("draw", 4.0),
        observation("away", 4.0),
    ])
    result = align_model_with_market(
        conn, fixture(), model(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    provider = result["providers"][0]
    assert provider["status"] == "comparable"
    assert sum(provider["de_vigged_probabilities"].values()) == pytest.approx(1.0)
    assert provider["overround"] == pytest.approx(0.0)
    assert provider["model_minus_market_probability"]["home"] == pytest.approx(0.0)
    assert provider["bet_decision"] == "NO_BET_AUTOMATION"


def test_incomplete_market_is_not_used_for_probability_comparison(conn):
    persist_market_observations(conn, [observation("home", 2.0)])
    result = align_model_with_market(
        conn, fixture(), model(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["providers"][0]["status"] == "incomplete_1x2_market"


def test_stale_market_is_excluded(conn):
    persist_market_observations(conn, [
        observation("home", 2.0, "2026-12-10T09:00:00Z"),
        observation("draw", 4.0, "2026-12-10T09:00:00Z"),
        observation("away", 4.0, "2026-12-10T09:00:00Z"),
    ])
    result = align_model_with_market(
        conn, fixture(), model(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["providers"][0]["status"] == "stale_market"


def test_suspended_selection_excludes_provider(conn):
    persist_market_observations(conn, [
        observation("home", 2.0),
        observation("draw", 4.0, status="SUSPENDED"),
        observation("away", 4.0),
    ])
    result = align_model_with_market(
        conn, fixture(), model(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["providers"][0]["status"] == "suspended_or_closed_selection"


def test_future_dated_market_quotes_are_excluded(conn):
    persist_market_observations(conn, [
        observation("home", 2.0, "2026-12-10T10:08:00Z"),
        observation("draw", 4.0, "2026-12-10T10:08:00Z"),
        observation("away", 4.0, "2026-12-10T10:08:00Z"),
    ])
    result = align_model_with_market(
        conn, fixture(), model(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["providers"][0]["status"] == "future_dated_market_observation"


@pytest.mark.parametrize("probabilities", [
    {"home_win": 0.7, "draw": 0.2, "away_win": 0.2},
    {"home_win": float("nan"), "draw": 0.0, "away_win": 1.0},
    {"home_win": 1.1, "draw": -0.1, "away_win": 0.0},
    {"home_win": "not-a-number", "draw": 0.0, "away_win": 1.0},
])
def test_invalid_model_probabilities_are_rejected(conn, probabilities):
    with pytest.raises(ValueError):
        align_model_with_market(
            conn, fixture(), probabilities,
            now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
        )


def test_naive_now_timestamp_is_rejected(conn):
    with pytest.raises(ValueError, match="timezone-aware"):
        align_model_with_market(
            conn, fixture(), model(),
            now_utc=datetime(2026, 12, 10, 10, 5),
        )
