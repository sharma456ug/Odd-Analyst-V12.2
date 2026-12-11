"""Durable, idempotent worker incident records.

Incidents contain sanitized diagnostics only. The job/attempt identity is the
idempotency boundary; incident rows are retained independently of job pruning.
"""
from __future__ import annotations

from typing import Any


def ensure_incident_schema(conn: Any) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT NOT NULL UNIQUE,
            job_id INTEGER NOT NULL,
            attempt_no INTEGER NOT NULL,
            reason TEXT NOT NULL,
            severity TEXT NOT NULL CHECK (severity IN ('info','warning','error','critical')),
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved')),
            summary TEXT NOT NULL,
            detail TEXT,
            occurrence_count INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            resolved_at TEXT,
            resolution_detail TEXT
        )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_incidents_job ON incidents(job_id, attempt_no)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_incidents_status_created ON incidents(status, created_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_incidents_severity_created ON incidents(severity, created_at)"
    )


def record_incident(
    conn: Any,
    *,
    job_id: int,
    attempt_no: int,
    reason: str,
    severity: str,
    summary: str,
    detail: str = "",
) -> None:
    if severity not in {"info", "warning", "error", "critical"}:
        raise ValueError("Unsupported incident severity")
    if not reason or len(reason) > 80:
        raise ValueError("Incident reason must contain 1–80 characters")
    key = f"job:{int(job_id)}:attempt:{int(attempt_no)}:reason:{reason}"
    conn.execute(
        """INSERT OR IGNORE INTO incidents
           (idempotency_key, job_id, attempt_no, reason, severity, summary, detail)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (key, int(job_id), int(attempt_no), reason, severity, summary[:180], detail[:800]),
    )
    conn.execute(
        """UPDATE incidents
           SET occurrence_count=occurrence_count+1, last_seen_at=CURRENT_TIMESTAMP,
               detail=CASE WHEN ? <> '' THEN ? ELSE detail END
           WHERE idempotency_key=?""",
        (detail[:800], detail[:800], key),
    )


def resolve_job_incidents(conn: Any, job_id: int, detail: str) -> None:
    conn.execute(
        """UPDATE incidents
           SET status='resolved', resolved_at=CURRENT_TIMESTAMP, resolution_detail=?
           WHERE job_id=? AND status='open'""",
        (detail[:800], int(job_id)),
    )
