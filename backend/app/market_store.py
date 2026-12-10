"""Bounded, idempotent storage for bookmaker market price observations."""
from __future__ import annotations

import hashlib
from typing import Any

MAX_MARKET_SNAPSHOTS = 100_000


def _event_key(item: dict[str, Any]) -> str:
    # Exact normalized event identity. Provider adapters must map team/competition
    # aliases before ingestion; fuzzy matching is intentionally not guessed here.
    parts = (
        " ".join(item["competition"].casefold().split()),
        item["kickoff_utc"],
        " ".join(item["home_team"].casefold().split()),
        " ".join(item["away_team"].casefold().split()),
    )
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def ensure_market_schema(conn: Any) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS market_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider_id TEXT NOT NULL,
            event_key TEXT NOT NULL,
            event_id TEXT NOT NULL,
            competition TEXT NOT NULL,
            kickoff_utc TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            event_status TEXT NOT NULL,
            market_key TEXT NOT NULL,
            market_name TEXT NOT NULL,
            selection_key TEXT NOT NULL,
            selection_name TEXT NOT NULL,
            decimal_odds REAL NOT NULL CHECK(decimal_odds > 1 AND decimal_odds <= 10000),
            selection_status TEXT NOT NULL,
            observed_at_utc TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_event_updated_at TEXT,
            mapping_version TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(provider_id, event_id, market_key, selection_key, observed_at_utc)
        )"""
    )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(market_snapshots)").fetchall()}
    if "mapping_version" not in columns:
        conn.execute("ALTER TABLE market_snapshots ADD COLUMN mapping_version TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_market_compare "
        "ON market_snapshots(event_key, market_key, selection_key, observed_at_utc)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_market_provider_time "
        "ON market_snapshots(provider_id, observed_at_utc)"
    )


def persist_market_observations(
    conn: Any,
    observations: list[dict[str, Any]],
    *,
    max_rows: int = MAX_MARKET_SNAPSHOTS,
) -> dict[str, int]:
    if not 1 <= max_rows <= MAX_MARKET_SNAPSHOTS:
        raise ValueError("max_rows must be between 1 and MAX_MARKET_SNAPSHOTS")
    inserted = 0
    for item in observations:
        existing = conn.execute(
            """SELECT id FROM market_snapshots
               WHERE provider_id=? AND event_id=? AND market_key=?
                 AND selection_key=? AND observed_at_utc=?""",
            (
                item["provider"], item["event_id"], item["market_key"],
                item["selection_key"], item["observed_at_utc"],
            ),
        ).fetchone()
        conn.execute(
            """INSERT OR IGNORE INTO market_snapshots (
                provider_id, event_key, event_id, competition, kickoff_utc,
                home_team, away_team, event_status, market_key, market_name,
                selection_key, selection_name, decimal_odds, selection_status,
                observed_at_utc, source_url, source_event_updated_at, mapping_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                item["provider"], _event_key(item), item["event_id"],
                item["competition"], item["kickoff_utc"], item["home_team"],
                item["away_team"], item["event_status"], item["market_key"],
                item["market_name"], item["selection_key"], item["selection_name"],
                item["decimal_odds"], item["selection_status"], item["observed_at_utc"],
                item["source_url"], item.get("source_event_updated_at"),
                item.get("mapping_version"),
            ),
        )
        if not existing:
            inserted += 1

    total = conn.execute("SELECT COUNT(*) AS n FROM market_snapshots").fetchone()["n"]
    removed = max(0, int(total) - max_rows)
    if removed:
        conn.execute(
            """DELETE FROM market_snapshots WHERE id IN (
                SELECT id FROM market_snapshots ORDER BY id ASC LIMIT ?
            )""",
            (removed,),
        )
    return {
        "accepted": len(observations),
        "new_rows": inserted,
        "duplicates": len(observations) - inserted,
        "retained": min(int(total), max_rows),
        "removed_for_capacity": removed,
    }


def compare_latest_market_prices(conn: Any, *, limit: int = 100) -> dict[str, Any]:
    limit = max(1, min(int(limit), 200))
    rows = conn.execute(
        """SELECT provider_id, event_key, event_id, competition, kickoff_utc,
                  home_team, away_team, market_key, market_name, selection_key,
                  selection_name, decimal_odds, selection_status, observed_at_utc,
                  source_url, mapping_version
           FROM market_snapshots
           ORDER BY observed_at_utc DESC, id DESC LIMIT 5000"""
    ).fetchall()

    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["event_key"], row["market_key"], row["selection_key"])
        group = grouped.setdefault(key, {
            "event": {
                "event_key": row["event_key"], "competition": row["competition"],
                "kickoff_utc": row["kickoff_utc"], "home_team": row["home_team"],
                "away_team": row["away_team"],
            },
            "market": {"key": row["market_key"], "name": row["market_name"]},
            "selection": {"key": row["selection_key"], "name": row["selection_name"]},
            "prices": {},
        })
        # Rows are newest-first; keep only the latest quote per bookmaker.
        group["prices"].setdefault(row["provider_id"], {
            "event_id": row["event_id"],
            "decimal_odds": row["decimal_odds"],
            "selection_status": row["selection_status"],
            "observed_at_utc": row["observed_at_utc"],
            "source_url": row["source_url"],
            "mapping_version": row["mapping_version"],
        })

    results = []
    for group in grouped.values():
        prices = group["prices"]
        active = [
            (provider, quote) for provider, quote in prices.items()
            if quote["selection_status"] == "ACTIVE"
        ]
        values = [float(quote["decimal_odds"]) for _, quote in active]
        group["comparison"] = {
            "bookmaker_count": len(prices),
            "active_bookmaker_count": len(active),
            "best_price": max(values) if values else None,
            "best_price_providers": [
                provider for provider, quote in active
                if values and float(quote["decimal_odds"]) == max(values)
            ],
            "price_spread": (max(values) - min(values)) if len(values) >= 2 else None,
        }
        results.append(group)

    results.sort(
        key=lambda group: (
            group["event"]["kickoff_utc"],
            group["event"]["home_team"],
            group["market"]["key"],
            group["selection"]["key"],
        )
    )
    return {
        "items": results[:limit],
        "groups_scanned": len(grouped),
        "matching_rule": "exact normalized competition, kickoff, home/away teams, canonical market and selection keys",
        "note": "Only latest stored quote per bookmaker is compared. Suspended/closed selections are excluded from best-price calculations.",
    }
