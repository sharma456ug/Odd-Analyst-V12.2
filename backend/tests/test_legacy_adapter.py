import sqlite3
from datetime import datetime, timezone

import pytest

from app.legacy_adapter import build_legacy_candidate
from app.market_ingest import normalize_market_observation
from app.market_store import ensure_market_schema, persist_market_observations


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    ensure_market_schema(db)
    db.execute("CREATE TABLE bookmaker_settings (id INTEGER PRIMARY KEY, active_provider_id TEXT NOT NULL)")
    db.execute("INSERT INTO bookmaker_settings (id, active_provider_id) VALUES (1, 'book_a')")
    db.execute("CREATE TABLE bookmaker_profiles (provider_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1)")
    db.execute("INSERT INTO bookmaker_profiles (provider_id, enabled) VALUES ('book_a', 1), ('book_b', 1)")
    yield db
    db.close()


def fixture():
    return {
        "match_id": 778899,
        "competition_code": "UGA",
        "utc_date": "2026-12-12T15:00:00Z",
        "home_team": "Kampala FC",
        "away_team": "Entebbe FC",
    }


def quotes(provider="book_a", observed="2026-12-10T10:00:00Z", status="ACTIVE"):
    rows = []
    definitions = [
        ("1x2", "home", "Kampala FC", 2.1),
        ("1x2", "draw", "Draw", 3.4),
        ("1x2", "away", "Entebbe FC", 3.8),
        ("over_under_2_5", "over", "Over 2.5", 1.9),
    ]
    for market, selection, name, odds in definitions:
        rows.append(normalize_market_observation({
            "event_id": "provider-event-778899",
            "competition": "UGA",
            "kickoff_utc": "2026-12-12T15:00:00Z",
            "home_team": "Kampala FC",
            "away_team": "Entebbe FC",
            "event_status": "SCHEDULED",
            "market_key": market,
            "market_name": market,
            "selection_key": selection,
            "selection_name": name,
            "decimal_odds": odds,
            "selection_status": status,
            "observed_at_utc": observed,
            "source_url": "https://bookmaker.example/event/778899",
        }, provider=provider))
    return rows


def test_complete_fresh_same_provider_market_builds_preview_only_legacy_candidate(conn):
    persist_market_observations(conn, quotes())
    result = build_legacy_candidate(
        conn, fixture(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["status"] == "candidate_ready"
    candidate = result["candidate"]
    assert candidate["id"] == "backend:778899"
    assert candidate["odds"] == {
        "home": 2.1, "draw": 3.4, "away": 3.8, "o25": 1.9
    }
    assert result["provenance"]["backend_fixture_id"] == 778899
    assert result["provenance"]["provider_id"] == "book_a"
    assert len(result["provenance"]["quote_metadata"]) == 4
    assert result["integration_policy"] == "preview_only_no_legacy_state_mutation"


def test_missing_required_total_goals_quote_blocks_candidate(conn):
    rows = quotes()
    persist_market_observations(conn, rows[:3])
    result = build_legacy_candidate(
        conn, fixture(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["status"] == "not_ready"
    assert result["candidate"] is None
    assert "over_under_2_5:over" in result["rejected_providers"][0]["missing"]


def test_quotes_from_different_providers_are_never_combined(conn):
    persist_market_observations(conn, quotes("book_a")[:3])
    persist_market_observations(conn, quotes("book_b")[3:])
    result = build_legacy_candidate(
        conn, fixture(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["status"] == "not_ready"


def test_stale_or_suspended_required_quote_blocks_candidate(conn):
    rows = quotes()
    rows[-1] = normalize_market_observation({
        "event_id": "provider-event-778899",
        "competition": "UGA",
        "kickoff_utc": "2026-12-12T15:00:00Z",
        "home_team": "Kampala FC",
        "away_team": "Entebbe FC",
        "event_status": "SCHEDULED",
        "market_key": "over_under_2_5",
        "market_name": "Over Under 2.5",
        "selection_key": "over",
        "selection_name": "Over 2.5",
        "decimal_odds": 1.9,
        "selection_status": "SUSPENDED",
        "observed_at_utc": "2026-12-10T10:00:00Z",
        "source_url": "https://bookmaker.example/event/778899",
    }, provider="book_a")
    persist_market_observations(conn, rows)
    result = build_legacy_candidate(
        conn, fixture(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["status"] == "not_ready"
    assert result["rejected_providers"][0]["reason"] == "quotes_not_fresh_active_and_valid"


def test_naive_clock_is_rejected(conn):
    with pytest.raises(ValueError, match="timezone-aware"):
        build_legacy_candidate(conn, fixture(), now_utc=datetime(2026, 12, 10, 10, 5))


def test_selected_bookmaker_is_used_without_fallback_to_another_provider(conn):
    persist_market_observations(conn, quotes("book_a"))
    persist_market_observations(conn, quotes("book_b"))
    conn.execute("UPDATE bookmaker_settings SET active_provider_id='book_b' WHERE id=1")
    result = build_legacy_candidate(
        conn, fixture(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["status"] == "candidate_ready"
    assert result["provenance"]["provider_id"] == "book_b"
    assert result["provenance"]["active_provider_id"] == "book_b"


def test_incomplete_selected_bookmaker_does_not_fall_back_to_complete_provider(conn):
    persist_market_observations(conn, quotes("book_a"))
    persist_market_observations(conn, quotes("book_b")[:3])
    conn.execute("UPDATE bookmaker_settings SET active_provider_id='book_b' WHERE id=1")
    result = build_legacy_candidate(
        conn, fixture(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["status"] == "not_ready"
    assert result["active_provider_id"] == "book_b"
    assert result["candidate"] is None
    assert result["rejected_providers"][0]["provider_id"] == "book_b"


def test_disabled_selected_provider_blocks_preview_without_fallback(conn):
    persist_market_observations(conn, quotes("book_a"))
    conn.execute("UPDATE bookmaker_profiles SET enabled=0 WHERE provider_id='book_a'")
    result = build_legacy_candidate(
        conn, fixture(),
        now_utc=datetime(2026, 12, 10, 10, 5, tzinfo=timezone.utc),
    )
    assert result["status"] == "not_ready"
    assert result["reason"] == "selected_bookmaker_profile_missing_or_disabled"
    assert result["candidate"] is None
