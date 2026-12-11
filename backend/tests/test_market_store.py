from pathlib import Path
import sqlite3
import pytest

from app.market_ingest import normalize_market_observation
from app.market_store import ensure_market_schema, persist_market_observations, compare_latest_market_prices


def sample(provider="betpawa_ug", odds=2.1, observed="2026-12-10T10:00:00+00:00"):
    return normalize_market_observation({
        "event_id": "evt-" + provider,
        "competition": "Uganda Premier League",
        "kickoff_utc": "2026-12-12T15:00:00Z",
        "home_team": "Kampala FC",
        "away_team": "Entebbe FC",
        "market_key": "full_time_result",
        "market_name": "Full Time Result",
        "selection_key": "home",
        "selection_name": "Kampala FC",
        "decimal_odds": odds,
        "observed_at_utc": observed,
        "source_url": "https://bookmaker.example/event/1",
    }, provider=provider)


def test_market_snapshots_are_idempotent_and_provider_scoped():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_market_schema(conn)
    first = sample()
    assert persist_market_observations(conn, [first])["retained"] == 1
    assert persist_market_observations(conn, [first])["retained"] == 1
    assert conn.execute("SELECT COUNT(*) FROM market_snapshots").fetchone()[0] == 1
    other = sample(provider="other_book", odds=2.25)
    persist_market_observations(conn, [other])
    assert conn.execute("SELECT COUNT(*) FROM market_snapshots").fetchone()[0] == 2


def test_latest_cross_bookmaker_comparison_uses_canonical_event_and_market_keys():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_market_schema(conn)
    persist_market_observations(conn, [
        sample(provider="book_a", odds=2.10),
        sample(provider="book_b", odds=2.35),
        sample(provider="book_a", odds=2.20, observed="2026-12-10T10:05:00+00:00"),
    ])
    result = compare_latest_market_prices(conn)
    assert len(result["items"]) == 1
    comparison = result["items"][0]["comparison"]
    assert comparison["bookmaker_count"] == 2
    assert comparison["best_price"] == 2.35
    assert comparison["price_spread"] == pytest.approx(0.15)


def test_market_snapshot_capacity_is_bounded():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_market_schema(conn)
    rows = [
        sample(observed=f"2026-12-10T10:{minute:02d}:00+00:00")
        for minute in range(4)
    ]
    result = persist_market_observations(conn, rows, max_rows=2)
    assert result["retained"] == 2
    assert result["removed_for_capacity"] == 2
    assert conn.execute("SELECT COUNT(*) FROM market_snapshots").fetchone()[0] == 2


def test_mapping_version_is_persisted_and_returned_in_comparison():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_market_schema(conn)
    item = sample()
    item["mapping_version"] = "1"
    persist_market_observations(conn, [item])
    result = compare_latest_market_prices(conn)
    quote = result["items"][0]["prices"]["betpawa_ug"]
    assert quote["mapping_version"] == "1"


def test_schema_migrates_existing_market_table_for_mapping_version():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE market_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider_id TEXT NOT NULL, event_key TEXT NOT NULL, event_id TEXT NOT NULL,
        competition TEXT NOT NULL, kickoff_utc TEXT NOT NULL, home_team TEXT NOT NULL,
        away_team TEXT NOT NULL, event_status TEXT NOT NULL, market_key TEXT NOT NULL,
        market_name TEXT NOT NULL, selection_key TEXT NOT NULL, selection_name TEXT NOT NULL,
        decimal_odds REAL NOT NULL, selection_status TEXT NOT NULL,
        observed_at_utc TEXT NOT NULL, source_url TEXT NOT NULL,
        source_event_updated_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(provider_id, event_id, market_key, selection_key, observed_at_utc)
    )""")
    ensure_market_schema(conn)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(market_snapshots)")}
    assert "mapping_version" in columns
