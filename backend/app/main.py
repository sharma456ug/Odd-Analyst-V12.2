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
TURSO_DATABASE_URL = os.getenv("TURSO_DATABASE_URL", "")
TURSO_AUTH_TOKEN = os.getenv("TURSO_AUTH_TOKEN", "")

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


class CursorAdapter:
    def __init__(self, cursor: Any):
        self._cursor = cursor

    def fetchone(self) -> dict[str, Any] | None:
        row = self._cursor.fetchone()
        if row is None:
            return None
        if isinstance(row, dict):
            return row
        names = [column[0] for column in (self._cursor.description or [])]
        return dict(zip(names, row))

    def fetchall(self) -> list[dict[str, Any]]:
        rows = self._cursor.fetchall()
        if not rows:
            return []
        if isinstance(rows[0], dict):
            return rows
        names = [column[0] for column in (self._cursor.description or [])]
        return [dict(zip(names, row)) for row in rows]


class ConnectionAdapter:
    def __init__(self, connection: Any):
        self._connection = connection

    def execute(self, sql: str, parameters: tuple[Any, ...] = ()) -> CursorAdapter:
        return CursorAdapter(self._connection.execute(sql, parameters))

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


def _connect() -> ConnectionAdapter:
    if TURSO_DATABASE_URL and TURSO_AUTH_TOKEN:
        try:
            import turso_serverless
        except ImportError as exc:
            raise RuntimeError("Turso is configured but turso_serverless is not installed") from exc
        return ConnectionAdapter(
            turso_serverless.connect(TURSO_DATABASE_URL, auth_token=TURSO_AUTH_TOKEN)
        )

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(f"PRAGMA max_page_count={MAX_DB_MB * 256}")
    return ConnectionAdapter(conn)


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
        statements = [
            """CREATE TABLE IF NOT EXISTS system_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                autopilot_enabled INTEGER NOT NULL DEFAULT 0,
                collection_interval_minutes INTEGER NOT NULL DEFAULT 60,
                max_daily_matches INTEGER NOT NULL DEFAULT 100,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS job_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL UNIQUE,
                job_type TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('queued','running','succeeded','failed','skipped')),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                detail TEXT
            )""",
            "CREATE INDEX IF NOT EXISTS idx_job_ledger_created ON job_ledger(created_at)",
        ]
        for statement in statements:
            conn.execute(statement)
        conn.execute("INSERT OR IGNORE INTO system_settings (id) VALUES (1)")
        conn.execute(
            "DELETE FROM job_ledger WHERE id NOT IN "
            "(SELECT id FROM job_ledger ORDER BY id DESC LIMIT 5000)"
        )
