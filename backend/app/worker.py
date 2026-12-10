from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.main import db, init_db

API_ROOT = "https://api.football-data.org/v4"
MAX_FIXTURES = max(100, min(int(os.getenv("SNIPER_MAX_FIXTURES", "25000")), 100000))
WINDOW_PAST_DAYS = 2
WINDOW_FUTURE_DAYS = 7


def normalize_match(match: dict[str, Any], fetched_at: str) -> tuple[Any, ...] | None:
    """Convert one provider match into the compact, source-attributed schema."""
    try:
        match_id = int(match["id"])
        utc_date = str(match["utcDate"])
        status = str(match["status"])
        home_team = str(match["homeTeam"]["name"]).strip()
        away_team = str(match["awayTeam"]["name"]).strip()
    except (KeyError, TypeError, ValueError):
        return None

    if not home_team or not away_team or len(home_team) > 160 or len(away_team) > 160:
        return None

    competition = match.get("competition") or {}
    score = (match.get("score") or {}).get("fullTime") or {}
    home_score = score.get("home")
    away_score = score.get("away")
    try:
        home_score = int(home_score) if home_score is not None else None
        away_score = int(away_score) if away_score is not None else None
    except (TypeError, ValueError):
        home_score, away_score = None, None

    return (
        match_id,
        str(competition.get("code") or "")[:12],
        utc_date,
        status[:32],
        home_team,
        away_team,
        home_score,
        away_score,
        str(match.get("lastUpdated") or "")[:40],
        fetched_at,
    )


def fetch_matches(token: str, date_from: str, date_to: str) -> list[dict[str, Any]]:
    headers = {"X-Auth-Token": token, "Accept": "application/json"}
    with httpx.Client(timeout=httpx.Timeout(20.0, connect=8.0), headers=headers) as client:
        response = client.get(
            f"{API_ROOT}/matches",
            params={"dateFrom": date_from, "dateTo": date_to},
        )
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "unknown")
            raise RuntimeError(f"Football-data API rate limit reached; Retry-After={retry_after}")
        response.raise_for_status()
        payload = response.json()

    matches = payload.get("matches")
    if not isinstance(matches, list):
        raise RuntimeError("Football-data API returned an unexpected response shape")
    return [item for item in matches if isinstance(item, dict)]


def collect_fixtures() -> dict[str, Any]:
    init_db()
    with db() as conn:
        settings = conn.execute(
            "SELECT autopilot_enabled FROM system_settings WHERE id=1"
        ).fetchone()
    if not settings or not settings["autopilot_enabled"]:
        return {"status": "skipped", "reason": "autopilot is OFF; no provider request made"}

    token = os.getenv("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        raise RuntimeError("FOOTBALL_DATA_TOKEN is missing; fixture collection was not attempted")

    now = datetime.now(timezone.utc)
    fetched_at = now.isoformat(timespec="seconds")
    date_from = (now.date() - timedelta(days=WINDOW_PAST_DAYS)).isoformat()
    date_to = (now.date() + timedelta(days=WINDOW_FUTURE_DAYS)).isoformat()
    idempotency_key = f"fixture-sync:{now.strftime('%Y%m%d%H')}"

    with db() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO job_ledger
               (idempotency_key, job_type, state, detail)
               VALUES (?, 'collect_fixtures', 'queued', 'Hourly football-data sync')""",
            (idempotency_key,),
        )
        job = conn.execute(
            "SELECT id, state FROM job_ledger WHERE idempotency_key=?",
            (idempotency_key,),
        ).fetchone()
        if job["state"] == "succeeded":
            return {"status": "skipped", "reason": "this hourly sync already succeeded"}
        conn.execute(
            "UPDATE job_ledger SET state='running', updated_at=CURRENT_TIMESTAMP, detail=? WHERE id=?",
            (f"Fetching {date_from} through {date_to}", job["id"]),
        )

    try:
        matches = fetch_matches(token, date_from, date_to)
        normalized = [
            row for item in matches
            if (row := normalize_match(item, fetched_at)) is not None
        ]
        inserted = 0
        updated = 0
        skipped_at_capacity = 0

        with db() as conn:
            current_count = conn.execute("SELECT COUNT(*) AS n FROM fixtures").fetchone()["n"]
            for row in normalized:
                exists = conn.execute(
                    "SELECT 1 FROM fixtures WHERE match_id=?", (row[0],)
                ).fetchone()
                if not exists and current_count >= MAX_FIXTURES:
                    skipped_at_capacity += 1
                    continue
                conn.execute(
                    """INSERT INTO fixtures
                       (match_id, competition_code, utc_date, status, home_team, away_team,
                        home_score, away_score, source_updated_at, fetched_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(match_id) DO UPDATE SET
                         competition_code=excluded.competition_code,
                         utc_date=excluded.utc_date,
                         status=excluded.status,
                         home_team=excluded.home_team,
                         away_team=excluded.away_team,
                         home_score=excluded.home_score,
                         away_score=excluded.away_score,
                         source_updated_at=excluded.source_updated_at,
                         fetched_at=excluded.fetched_at""",
                    row,
                )
                if exists:
                    updated += 1
                else:
                    inserted += 1
                    current_count += 1

            conn.execute(
                """UPDATE job_ledger
                   SET state='succeeded', updated_at=CURRENT_TIMESTAMP, detail=?
                   WHERE id=?""",
                (f"Fetched={len(matches)} valid={len(normalized)} inserted={inserted} "
                 f"updated={updated} skipped_capacity={skipped_at_capacity}", job["id"]),
            )

        return {
            "status": "succeeded",
            "source": "football-data.org",
            "date_from": date_from,
            "date_to": date_to,
            "fetched": len(matches),
            "valid": len(normalized),
            "inserted": inserted,
            "updated": updated,
            "skipped_at_capacity": skipped_at_capacity,
        }
    except Exception as exc:
        with db() as conn:
            conn.execute(
                """UPDATE job_ledger
                   SET state='failed', updated_at=CURRENT_TIMESTAMP, detail=?
                   WHERE id=?""",
                (f"{type(exc).__name__}: {str(exc)[:800]}", job["id"]),
            )
        raise


if __name__ == "__main__":
    result = collect_fixtures()
    print(result)
