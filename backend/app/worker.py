from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.main import WORKER_ENABLED, db, init_db
from app.incidents import record_incident, resolve_job_incidents

API_ROOT = "https://api.football-data.org/v4"
MAX_FIXTURES = max(100, min(int(os.getenv("SNIPER_MAX_FIXTURES", "25000")), 100000))
WINDOW_PAST_DAYS = 2
WINDOW_FUTURE_DAYS = 7
JOB_LEASE_MINUTES = 10
MAX_JOB_ATTEMPTS = 3


def _safe_error_detail(exc: Exception) -> str:
    """Keep diagnostic context while removing configured credentials from errors."""
    detail = f"{type(exc).__name__}: {str(exc)}"
    secret_markers = ("TOKEN", "API_KEY", "PASSWORD", "SECRET", "AUTH")
    for name, value in os.environ.items():
        if value and len(value) >= 4 and any(marker in name.upper() for marker in secret_markers):
            detail = detail.replace(value, "[REDACTED]")
    return detail[:800]


def claim_job(conn: Any, job_id: int, detail: str) -> tuple[bool, str | None, int | None]:
    """Claim queued/failed work or reclaim a lease stale for at least 10 minutes."""
    prior = conn.execute(
        """SELECT state, attempts, CASE WHEN state='running' AND updated_at <= datetime('now', ?)
                   THEN 1 ELSE 0 END AS stale_lease
           FROM job_ledger WHERE id=?""",
        (f"-{JOB_LEASE_MINUTES} minutes", job_id),
    ).fetchone()
    stale_lease = bool(prior and prior["stale_lease"])
    claim = conn.execute(
        """UPDATE job_ledger
           SET state='running', attempts=attempts+1,
               updated_at=CURRENT_TIMESTAMP, detail=?
           WHERE id=? AND attempts < ? AND (
               state IN ('queued','failed') OR
               (state='running' AND updated_at <= datetime('now', ?))
           )
           RETURNING id, attempts""",
        (detail, job_id, MAX_JOB_ATTEMPTS, f"-{JOB_LEASE_MINUTES} minutes"),
    )
    claimed_row = claim.fetchone()
    # RETURNING confirms the conditional update without driver-specific rowcount semantics.
    if claimed_row is not None:
        attempt_no = claimed_row["attempts"]
        # Only stale running leases are abandoned; explicit failures keep their diagnostics.
        if stale_lease:
            conn.execute(
                """UPDATE job_attempts
                   SET state='failed', finished_at=CURRENT_TIMESTAMP,
                       detail='Worker lease expired; attempt abandoned'
                   WHERE job_id=? AND attempt_no=? AND state='running'""",
                (job_id, attempt_no - 1),
            )
            record_incident(
                conn, job_id=job_id, attempt_no=attempt_no - 1,
                reason="stale_lease_recovered", severity="warning",
                summary="Worker recovered an expired execution lease",
                detail="A previous running attempt exceeded the 10-minute lease and was reclaimed.",
            )
        conn.execute(
            """INSERT INTO job_attempts (job_id, attempt_no, state, detail)
               VALUES (?, ?, 'running', ?)""",
            (job_id, attempt_no, detail[:800]),
        )
        return True, None, attempt_no

    exhausted_detail = "Lease expired; maximum worker attempts exhausted"
    conn.execute(
        """UPDATE job_ledger
           SET state='failed', updated_at=CURRENT_TIMESTAMP, detail=?
           WHERE id=? AND state='running' AND attempts >= ?
             AND updated_at <= datetime('now', ?)""",
        (exhausted_detail, job_id, MAX_JOB_ATTEMPTS, f"-{JOB_LEASE_MINUTES} minutes"),
    )
    current = conn.execute(
        "SELECT state, attempts FROM job_ledger WHERE id=?", (job_id,)
    ).fetchone()
    if current and current["attempts"] >= MAX_JOB_ATTEMPTS and current["state"] == "failed":
        conn.execute(
            """UPDATE job_attempts
               SET state='failed', finished_at=CURRENT_TIMESTAMP, detail=?
               WHERE job_id=? AND attempt_no=? AND state='running'""",
            (exhausted_detail, job_id, current["attempts"]),
        )
        record_incident(
            conn, job_id=job_id, attempt_no=current["attempts"],
            reason="retry_exhausted", severity="critical",
            summary="Worker job exhausted its three execution attempts",
            detail=exhausted_detail,
        )
        return False, "maximum worker attempts exhausted", None
    return False, "job is already claimed or its lease has not expired", None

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
    if not WORKER_ENABLED:
        return {"status": "skipped", "reason": "worker is disabled; no provider request made"}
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
        claimed, claim_reason, attempt_no = claim_job(
            conn, job["id"], f"Fetching {date_from} through {date_to}"
        )
        if not claimed:
            return {"status": "skipped", "reason": claim_reason}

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
            conn.execute(
                """UPDATE job_attempts
                   SET state='succeeded', finished_at=CURRENT_TIMESTAMP, detail=?
                   WHERE job_id=? AND attempt_no=? AND state='running'""",
                (f"Fetched={len(matches)} valid={len(normalized)} inserted={inserted} "
                 f"updated={updated} skipped_capacity={skipped_at_capacity}"[:800],
                 job["id"], attempt_no),
            )
            resolve_job_incidents(conn, job["id"], "A subsequent worker attempt completed successfully.")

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
        error_detail = _safe_error_detail(exc)
        with db() as conn:
            conn.execute(
                """UPDATE job_ledger
                   SET state='failed', updated_at=CURRENT_TIMESTAMP, detail=?
                   WHERE id=?""",
                (error_detail, job["id"]),
            )
            conn.execute(
                """UPDATE job_attempts
                   SET state='failed', finished_at=CURRENT_TIMESTAMP, detail=?
                   WHERE job_id=? AND attempt_no=? AND state='running'""",
                (error_detail, job["id"], attempt_no),
            )
            record_incident(
                conn, job_id=job["id"], attempt_no=attempt_no,
                reason="worker_execution_failed", severity="error",
                summary="Worker execution failed", detail=error_detail,
            )
            if attempt_no >= MAX_JOB_ATTEMPTS:
                record_incident(
                    conn, job_id=job["id"], attempt_no=attempt_no,
                    reason="retry_exhausted", severity="critical",
                    summary="Worker job exhausted its three execution attempts",
                    detail=error_detail,
                )
        raise




def backfill_completed_history(
    start_date: str,
    *,
    max_windows: int = 3,
    window_days: int = 7,
) -> dict[str, Any]:
    """Incrementally backfill completed results with a durable cursor.

    Manual/controlled operation only. Each successful window advances the cursor.
    A failed provider call never advances it. Only FINISHED rows are stored.
    """
    from datetime import date

    try:
        requested_start = date.fromisoformat(start_date)
    except ValueError as exc:
        raise ValueError("start_date must use YYYY-MM-DD") from exc
    if not 1 <= max_windows <= 5:
        raise ValueError("max_windows must be between 1 and 5")
    if not 1 <= window_days <= 14:
        raise ValueError("window_days must be between 1 and 14")

    init_db()
    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    if requested_start > yesterday:
        return {"status": "complete", "reason": "start date is not historical"}

    with db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS history_backfill_state (
                id INTEGER PRIMARY KEY CHECK (id=1),
                next_date TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        conn.execute(
            "INSERT OR IGNORE INTO history_backfill_state (id, next_date) VALUES (1, ?)",
            (requested_start.isoformat(),),
        )
        cursor = conn.execute(
            "SELECT next_date FROM history_backfill_state WHERE id=1"
        ).fetchone()["next_date"]

    next_date = max(requested_start, date.fromisoformat(cursor))
    if next_date > yesterday:
        return {"status": "complete", "next_date": next_date.isoformat(), "windows": 0}

    token = os.getenv("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        raise RuntimeError("FOOTBALL_DATA_TOKEN is missing; historical backfill was not attempted")

    total_fetched = total_inserted = total_updated = total_skipped = 0
    windows_done = 0
    while windows_done < max_windows and next_date <= yesterday:
        window_end = min(yesterday, next_date + timedelta(days=window_days - 1))
        key = f"history-backfill:{next_date.isoformat()}:{window_end.isoformat()}"
        with db() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO job_ledger
                   (idempotency_key, job_type, state, detail)
                   VALUES (?, 'collect_fixtures', 'queued', 'Historical results backfill')""",
                (key,),
            )
            job = conn.execute(
                "SELECT id, state FROM job_ledger WHERE idempotency_key=?", (key,)
            ).fetchone()
            if job["state"] == "succeeded":
                next_date = window_end + timedelta(days=1)
                conn.execute(
                    "UPDATE history_backfill_state SET next_date=?, updated_at=CURRENT_TIMESTAMP WHERE id=1",
                    (next_date.isoformat(),),
                )
                windows_done += 1
                continue
            claimed, claim_reason, attempt_no = claim_job(
                conn, job["id"], f"Backfilling {next_date} through {window_end}"
            )
            if not claimed:
                return {
                    "status": "skipped",
                    "reason": claim_reason,
                    "next_date": next_date.isoformat(),
                    "windows_processed": windows_done,
                }

        try:
            matches = fetch_matches(token, next_date.isoformat(), window_end.isoformat())
            fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            normalized = [
                row for item in matches
                if (row := normalize_match(item, fetched_at)) is not None
                and row[3].upper() == "FINISHED"
                and row[6] is not None and row[7] is not None
            ]
            inserted = updated = skipped = 0
            with db() as conn:
                count = conn.execute("SELECT COUNT(*) AS n FROM fixtures").fetchone()["n"]
                for row in normalized:
                    exists = conn.execute(
                        "SELECT 1 FROM fixtures WHERE match_id=?", (row[0],)
                    ).fetchone()
                    if not exists and count >= MAX_FIXTURES:
                        skipped += 1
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
                        count += 1
                conn.execute(
                    "UPDATE history_backfill_state SET next_date=?, updated_at=CURRENT_TIMESTAMP WHERE id=1",
                    ((window_end + timedelta(days=1)).isoformat(),),
                )
                conn.execute(
                    "UPDATE job_ledger SET state='succeeded', updated_at=CURRENT_TIMESTAMP, detail=? WHERE id=?",
                    (f"fetched={len(matches)} finished={len(normalized)} inserted={inserted} "
                     f"updated={updated} skipped_capacity={skipped}", job["id"]),
                )
                conn.execute(
                    """UPDATE job_attempts
                       SET state='succeeded', finished_at=CURRENT_TIMESTAMP, detail=?
                       WHERE job_id=? AND attempt_no=? AND state='running'""",
                    (f"fetched={len(matches)} finished={len(normalized)} inserted={inserted} "
                     f"updated={updated} skipped_capacity={skipped}"[:800],
                     job["id"], attempt_no),
                )
                resolve_job_incidents(conn, job["id"], "A subsequent backfill attempt completed successfully.")
            total_fetched += len(matches)
            total_inserted += inserted
            total_updated += updated
            total_skipped += skipped
            next_date = window_end + timedelta(days=1)
            windows_done += 1
        except Exception as exc:
            error_detail = _safe_error_detail(exc)
            with db() as conn:
                conn.execute(
                    "UPDATE job_ledger SET state='failed', updated_at=CURRENT_TIMESTAMP, detail=? WHERE id=?",
                    (error_detail, job["id"]),
                )
                conn.execute(
                    """UPDATE job_attempts
                       SET state='failed', finished_at=CURRENT_TIMESTAMP, detail=?
                       WHERE job_id=? AND attempt_no=? AND state='running'""",
                    (error_detail, job["id"], attempt_no),
                )
                record_incident(
                    conn, job_id=job["id"], attempt_no=attempt_no,
                    reason="worker_execution_failed", severity="error",
                    summary="Backfill execution failed", detail=error_detail,
                )
                if attempt_no >= MAX_JOB_ATTEMPTS:
                    record_incident(
                        conn, job_id=job["id"], attempt_no=attempt_no,
                        reason="retry_exhausted", severity="critical",
                        summary="Backfill job exhausted its three execution attempts",
                        detail=error_detail,
                    )
            raise

    return {
        "status": "partial" if next_date <= yesterday else "complete",
        "next_date": next_date.isoformat(),
        "windows_processed": windows_done,
        "matches_fetched": total_fetched,
        "completed_results_inserted": total_inserted,
        "completed_results_updated": total_updated,
        "skipped_at_capacity": total_skipped,
        "fixture_capacity": MAX_FIXTURES,
    }



def grade_completed_predictions(*, limit: int = 200) -> dict[str, Any]:
    """Grade stored 1X2 predictions against completed fixture results exactly once."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be an integer between 1 and 500")
    init_db()
    with db() as conn:
        rows = conn.execute(
            """SELECT p.id, p.p_home, p.p_draw, p.p_away,
                      f.home_score, f.away_score
               FROM prediction_records p
               JOIN fixtures f ON f.match_id=p.fixture_id
               WHERE p.graded_at IS NULL AND f.status='FINISHED'
                 AND f.home_score IS NOT NULL AND f.away_score IS NOT NULL
               ORDER BY p.id ASC LIMIT ?""",
            (limit,),
        ).fetchall()
        graded = []
        for row in rows:
            if row["home_score"] > row["away_score"]:
                outcome = "HOME"
            elif row["home_score"] < row["away_score"]:
                outcome = "AWAY"
            else:
                outcome = "DRAW"
            target_home = 1.0 if outcome == "HOME" else 0.0
            target_draw = 1.0 if outcome == "DRAW" else 0.0
            target_away = 1.0 if outcome == "AWAY" else 0.0
            brier = (
                (row["p_home"] - target_home) ** 2
                + (row["p_draw"] - target_draw) ** 2
                + (row["p_away"] - target_away) ** 2
            ) / 3.0
            conn.execute(
                """UPDATE prediction_records
                   SET actual_outcome=?, brier_score=?, graded_at=CURRENT_TIMESTAMP
                   WHERE id=? AND graded_at IS NULL""",
                (outcome, brier, row["id"]),
            )
            graded.append({"prediction_id": row["id"], "outcome": outcome, "brier_score": brier})
    return {
        "status": "succeeded",
        "graded_count": len(graded),
        "items": graded,
        "metric": "multiclass_brier_score",
        "grading_is_idempotent": True,
    }


if __name__ == "__main__":
    collection_result = collect_fixtures()
    grading_result = grade_completed_predictions()
    print({"collection": collection_result, "grading": grading_result})
