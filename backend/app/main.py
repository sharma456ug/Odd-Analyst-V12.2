from __future__ import annotations

import hmac
import os
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field, ConfigDict

APP_VERSION = "12.3.0"
DB_PATH = Path(os.getenv("SNIPER_DB_PATH", "./data/sniper.sqlite3"))
API_TOKEN = os.getenv("SNIPER_API_TOKEN", "")
APP_ENV = os.getenv("APP_ENV", "production")
WORKER_ENABLED = os.getenv("SNIPER_WORKER_ENABLED", "false").lower() == "true"
MAX_DB_MB = max(32, min(int(os.getenv("SNIPER_MAX_DB_MB", "256")), 2048))

@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Sniper Engine API",
    version=APP_VERSION,
    description="Private control-plane API. Collection and analysis are separated from real-money execution.",
    docs_url="/docs" if APP_ENV != "production" else None,
    redoc_url=None,
)


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    # Hard upper bound for the main database file; WAL is checkpointed separately.
    conn.execute(f"PRAGMA max_page_count={MAX_DB_MB * 256}")
    return conn


@contextmanager
def db() -> Any:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS system_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            autopilot_enabled INTEGER NOT NULL DEFAULT 0,
            collection_interval_minutes INTEGER NOT NULL DEFAULT 60,
            max_daily_matches INTEGER NOT NULL DEFAULT 100,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT OR IGNORE INTO system_settings (id) VALUES (1);
        CREATE TABLE IF NOT EXISTS job_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT NOT NULL UNIQUE,
            job_type TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('queued','running','succeeded','failed','skipped')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            detail TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_job_ledger_created ON job_ledger(created_at);
        """)
        # Keep only the newest 5,000 operational records.
        conn.execute("""
            DELETE FROM job_ledger WHERE id NOT IN
            (SELECT id FROM job_ledger ORDER BY id DESC LIMIT 5000)
        """)


def require_auth(authorization: str | None = Header(default=None)) -> None:
    if not API_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is not configured; set SNIPER_API_TOKEN.",
        )
    expected = f"Bearer {API_TOKEN}"
    if not authorization or not hmac.compare_digest(authorization, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    autopilot_enabled: bool | None = None
    collection_interval_minutes: int | None = Field(default=None, ge=15, le=360)
    max_daily_matches: int | None = Field(default=None, ge=1, le=500)


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    job_type: str = Field(pattern=r"^(collect_fixtures|collect_odds|grade_results|compact_learning)$")


@app.get("/health")
def health() -> dict[str, str]:
    # Deliberately returns no secrets, paths, or database metadata.
    return {"status": "ok", "version": APP_VERSION}


@app.get("/api/v1/status", dependencies=[Depends(require_auth)])
def system_status() -> dict[str, Any]:
    with db() as conn:
        settings = conn.execute("SELECT * FROM system_settings WHERE id=1").fetchone()
        count = conn.execute("SELECT COUNT(*) AS n FROM job_ledger").fetchone()["n"]
    db_bytes = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    return {
        "version": APP_VERSION,
        "database": {"engine": "sqlite", "status": "ok", "bytes": db_bytes, "max_bytes": MAX_DB_MB * 1024 * 1024},
        "jobs_retained": count,
        "autopilot": {
            "configured": bool(settings["autopilot_enabled"]),
            "worker_enabled": WORKER_ENABLED,
            "active": bool(settings["autopilot_enabled"]) and WORKER_ENABLED,
        },
        "execution": {"real_money_betting": "disabled"},
    }


@app.get("/api/v1/settings", dependencies=[Depends(require_auth)])
def get_settings() -> dict[str, Any]:
    with db() as conn:
        row = conn.execute("SELECT * FROM system_settings WHERE id=1").fetchone()
    return {
        "autopilot_enabled": bool(row["autopilot_enabled"]),
        "collection_interval_minutes": row["collection_interval_minutes"],
        "max_daily_matches": row["max_daily_matches"],
        "updated_at": row["updated_at"],
        "worker_enabled": WORKER_ENABLED,
    }


@app.patch("/api/v1/settings", dependencies=[Depends(require_auth)])
def patch_settings(payload: SettingsPatch) -> dict[str, Any]:
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=400, detail="No settings supplied")
    if values.get("autopilot_enabled") is True and not WORKER_ENABLED:
        raise HTTPException(
            status_code=409,
            detail="Autopilot cannot be enabled: no verified worker is deployed.",
        )
    allowed = {"autopilot_enabled", "collection_interval_minutes", "max_daily_matches"}
    assignments = []
    params: list[Any] = []
    for key, value in values.items():
        if key not in allowed:
            continue
        assignments.append(f"{key}=?")
        params.append(int(value) if isinstance(value, bool) else value)
    assignments.append("updated_at=CURRENT_TIMESTAMP")
    with db() as conn:
        conn.execute(f"UPDATE system_settings SET {', '.join(assignments)} WHERE id=1", params)
    return get_settings()


@app.post("/api/v1/jobs", status_code=202, dependencies=[Depends(require_auth)])
def register_job(payload: JobRequest) -> dict[str, Any]:
    # Ledger is idempotent. It does not execute work; a separately deployed worker is required.
    with db() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO job_ledger
               (idempotency_key, job_type, state, detail)
               VALUES (?, ?, 'queued', 'Accepted into ledger; awaiting worker')""",
            (payload.idempotency_key, payload.job_type),
        )
        row = conn.execute(
            "SELECT id, idempotency_key, job_type, state, created_at FROM job_ledger WHERE idempotency_key=?",
            (payload.idempotency_key,),
        ).fetchone()
    return dict(row)


@app.get("/api/v1/jobs", dependencies=[Depends(require_auth)])
def list_jobs(limit: int = 50) -> dict[str, Any]:
    limit = max(1, min(limit, 100))
    with db() as conn:
        rows = conn.execute(
            "SELECT id, idempotency_key, job_type, state, created_at, updated_at FROM job_ledger ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@app.get("/api/v1/readiness", dependencies=[Depends(require_auth)])
def readiness() -> dict[str, Any]:
    return {
        "api": "ready",
        "database": "ready",
        "worker": "not_deployed" if not WORKER_ENABLED else "configured_not_end_to_end_verified",
        "external_data_sources": "not_configured",
        "bookmaker_browser": "not_configured",
        "real_money_execution": "disabled",
        "production_ready": False,
    }
