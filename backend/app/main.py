from __future__ import annotations

import hmac
import math
import os
import sqlite3
import re
from urllib.parse import urlparse
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field, ConfigDict

from app.model import predict_scoreline
from app.features import estimate_expected_goals
from app.evaluation import evaluate_walk_forward
from app.market_ingest import MarketRecordError, normalize_market_observation
from app.market_store import ensure_market_schema, persist_market_observations, compare_latest_market_prices
from app.market_alignment import align_model_with_market
from app.legacy_adapter import build_legacy_candidate
from app.browser_auth import install_browser_session_auth
from app.static_host import install_static_host
from app.incidents import ensure_incident_schema

APP_VERSION = "12.4.0"
DB_PATH = Path(os.getenv("SNIPER_DB_PATH", "./data/sniper.sqlite3"))
API_TOKEN = os.getenv("SNIPER_API_TOKEN", "")
APP_ENV = os.getenv("APP_ENV", "production")
WORKER_ENABLED = os.getenv("SNIPER_WORKER_ENABLED", "false").lower() == "true"
MAX_DB_MB = max(32, min(int(os.getenv("SNIPER_MAX_DB_MB", "256")), 2048))
MAX_PREDICTIONS = max(100, min(int(os.getenv("SNIPER_MAX_PREDICTIONS", "25000")), 100000))
MAX_MARKET_SNAPSHOTS = max(1000, min(int(os.getenv("SNIPER_MAX_MARKET_SNAPSHOTS", "100000")), 100000))
TURSO_DATABASE_URL = os.getenv("TURSO_DATABASE_URL", "")
TURSO_AUTH_TOKEN = os.getenv("TURSO_AUTH_TOKEN", "")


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

    @property
    def rowcount(self) -> int:
        """Expose affected-row counts for safe conditional job claims."""
        value = getattr(self._cursor, "rowcount", -1)
        return int(value) if isinstance(value, int) else -1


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
    if bool(TURSO_DATABASE_URL) != bool(TURSO_AUTH_TOKEN):
        raise RuntimeError("Both TURSO_DATABASE_URL and TURSO_AUTH_TOKEN must be configured together")
    if APP_ENV == "test" and (TURSO_DATABASE_URL or TURSO_AUTH_TOKEN):
        raise RuntimeError(
            "Tests are isolated to local SQLite; remote Turso connections are prohibited in APP_ENV=test."
        )
    if APP_ENV == "production" and not (TURSO_DATABASE_URL and TURSO_AUTH_TOKEN):
        raise RuntimeError("Production requires a remote Turso database; local SQLite is development-only")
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
            """CREATE TABLE IF NOT EXISTS bookmaker_settings (
                id INTEGER PRIMARY KEY CHECK (id=1),
                active_provider_id TEXT NOT NULL DEFAULT 'betpawa_ug',
                markets_enabled INTEGER NOT NULL DEFAULT 0,
                scan_interval_minutes INTEGER NOT NULL DEFAULT 30,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS bookmaker_profiles (
                provider_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                base_url TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS bookmaker_adapter_registry (
                provider_id TEXT PRIMARY KEY,
                adapter_version TEXT NOT NULL,
                mapping_version TEXT NOT NULL,
                access_review_status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (access_review_status IN ('pending','verified','blocked')),
                enabled INTEGER NOT NULL DEFAULT 0,
                reviewed_at TEXT,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(provider_id) REFERENCES bookmaker_profiles(provider_id)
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
            """CREATE TABLE IF NOT EXISTS job_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                attempt_no INTEGER NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('running','succeeded','failed')),
                started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                finished_at TEXT,
                detail TEXT,
                UNIQUE(job_id, attempt_no)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_job_attempts_job ON job_attempts(job_id, attempt_no)",
            """CREATE TABLE IF NOT EXISTS fixtures (
                match_id INTEGER PRIMARY KEY,
                competition_code TEXT,
                utc_date TEXT NOT NULL,
                status TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                home_score INTEGER,
                away_score INTEGER,
                source_updated_at TEXT,
                fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE INDEX IF NOT EXISTS idx_fixtures_date ON fixtures(utc_date)",
            "CREATE INDEX IF NOT EXISTS idx_fixtures_status ON fixtures(status)",
            """CREATE TABLE IF NOT EXISTS history_backfill_state (
                id INTEGER PRIMARY KEY CHECK (id=1),
                next_date TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS prediction_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fixture_id INTEGER NOT NULL,
                model_version TEXT NOT NULL,
                p_home REAL NOT NULL,
                p_draw REAL NOT NULL,
                p_away REAL NOT NULL,
                actual_outcome TEXT,
                brier_score REAL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                graded_at TEXT,
                UNIQUE(fixture_id, model_version)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_prediction_grade ON prediction_records(graded_at, fixture_id)",
        ]
        for statement in statements:
            conn.execute(statement)
        # Additive migration for bounded worker retries; safe for existing ledgers.
        job_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(job_ledger)").fetchall()
        }
        if "attempts" not in job_columns:
            conn.execute(
                "ALTER TABLE job_ledger ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0"
            )
        ensure_market_schema(conn)
        ensure_incident_schema(conn)
        conn.execute("INSERT OR IGNORE INTO system_settings (id) VALUES (1)")
        conn.execute("INSERT OR IGNORE INTO bookmaker_settings (id) VALUES (1)")
        conn.execute(
            """INSERT OR IGNORE INTO bookmaker_profiles
               (provider_id, display_name, base_url, enabled)
               VALUES ('betpawa_ug', 'BetPawa Uganda', 'https://www.betpawa.ug', 1)"""
        )
        # Remove attempt rows only when their terminal parent job is being pruned.
        # Active jobs and their attempt history are never part of this retention cleanup.
        conn.execute(
            """DELETE FROM job_attempts
               WHERE job_id IN (
                   SELECT id FROM job_ledger
                   WHERE state IN ('succeeded','failed','skipped')
                     AND id NOT IN (
                         SELECT id FROM job_ledger
                         WHERE state IN ('succeeded','failed','skipped')
                         ORDER BY id DESC LIMIT 5000
                     )
               )"""
        )
        # Retain a bounded terminal history without ever deleting active work.
        # Queued/running jobs are operational state, not disposable history.
        conn.execute(
            """DELETE FROM job_ledger
               WHERE state IN ('succeeded','failed','skipped')
                 AND id NOT IN (
                     SELECT id FROM job_ledger
                     WHERE state IN ('succeeded','failed','skipped')
                     ORDER BY id DESC LIMIT 5000
                 )"""
        )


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


install_static_host(app)
install_browser_session_auth(app, api_token_provider=lambda: API_TOKEN)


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


class BookmakerSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active_provider_id: str | None = Field(default=None, min_length=2, max_length=48, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    markets_enabled: bool | None = None
    scan_interval_minutes: int | None = Field(default=None, ge=15, le=360)


class BookmakerProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: str = Field(min_length=2, max_length=48, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    display_name: str = Field(min_length=2, max_length=80)
    base_url: str = Field(min_length=9, max_length=240)


class MarketObservationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: str = Field(min_length=2, max_length=48, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    observations: list[dict[str, Any]] = Field(min_length=1, max_length=250)


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    job_type: str = Field(pattern=r"^(collect_fixtures)$")


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    home_xg: float = Field(ge=0.05, le=6.0, allow_inf_nan=False)
    away_xg: float = Field(ge=0.05, le=6.0, allow_inf_nan=False)
    rho: float = Field(default=0.0, ge=-0.2, le=0.2, allow_inf_nan=False)
    max_goals: int = Field(default=10, ge=6, le=12)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": APP_VERSION}


@app.get("/api/v1/status", dependencies=[Depends(require_auth)])
def system_status() -> dict[str, Any]:
    with db() as conn:
        settings = conn.execute("SELECT * FROM system_settings WHERE id=1").fetchone()
        count = conn.execute("SELECT COUNT(*) AS n FROM job_ledger").fetchone()["n"]
    db_bytes = None if TURSO_DATABASE_URL else (DB_PATH.stat().st_size if DB_PATH.exists() else 0)
    return {
        "version": APP_VERSION,
        "database": {
            "engine": "turso" if TURSO_DATABASE_URL else "sqlite",
            "status": "ok",
            "bytes": db_bytes,
            "max_bytes": None if TURSO_DATABASE_URL else MAX_DB_MB * 1024 * 1024,
        },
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
    assignments = []
    params: list[Any] = []
    for key, value in values.items():
        assignments.append(f"{key}=?")
        params.append(int(value) if isinstance(value, bool) else value)
    assignments.append("updated_at=CURRENT_TIMESTAMP")
    with db() as conn:
        conn.execute(
            f"UPDATE system_settings SET {', '.join(assignments)} WHERE id=1", params
        )
    return get_settings()


def _bookmaker_secret_status(provider_id: str) -> dict[str, bool]:
    # BetPawa Uganda's published terms prohibit automated scripts/bots and
    # AI-system development/validation using site content. Do not configure
    # or expose credentials for an automated collector.
    if provider_id == "betpawa_ug":
        return {}
    prefix = "BOOKMAKER_" + re.sub(r"[^A-Z0-9]", "_", provider_id.upper())
    return {
        "username_configured": bool(os.getenv(prefix + "_USERNAME")),
        "password_configured": bool(os.getenv(prefix + "_PASSWORD")),
        "base_url_configured": bool(os.getenv(prefix + "_BASE_URL")),
        "headless_configured": bool(os.getenv("PLAYWRIGHT_HEADLESS", "true")),
    }


@app.get("/api/v1/bookmakers/adapters", dependencies=[Depends(require_auth)])
def get_bookmaker_adapter_registry() -> dict[str, Any]:
    """Expose adapter approval/configuration state without exposing secret values."""
    with db() as conn:
        rows = conn.execute(
            """SELECT r.provider_id, p.display_name, r.adapter_version,
                      r.mapping_version, r.access_review_status, r.enabled,
                      r.reviewed_at, r.updated_at
               FROM bookmaker_adapter_registry r
               JOIN bookmaker_profiles p ON p.provider_id=r.provider_id
               ORDER BY p.display_name"""
        ).fetchall()
    providers = []
    for row in rows:
        prefix = "BOOKMAKER_" + re.sub(r"[^A-Z0-9]", "_", row["provider_id"].upper())
        providers.append({
            **row,
            "enabled": bool(row["enabled"]),
            "access_approved_in_environment": os.getenv(
                prefix + "_ACCESS_APPROVED", "false"
            ).lower() == "true",
            "allowed_hosts_configured": bool(os.getenv(prefix + "_ALLOWED_HOSTS")),
            "username_configured": bool(os.getenv(prefix + "_USERNAME")),
            "password_configured": bool(os.getenv(prefix + "_PASSWORD")),
        })
    return {
        "providers": providers,
        "secret_values_exposed": False,
        "note": "Only reviewed adapters with matching environment approval and host allowlists can run.",
    }


@app.get("/api/v1/bookmakers", dependencies=[Depends(require_auth)])
def get_bookmaker_settings() -> dict[str, Any]:
    with db() as conn:
        settings = conn.execute("SELECT * FROM bookmaker_settings WHERE id=1").fetchone()
        profiles = conn.execute(
            """SELECT p.provider_id, p.display_name, p.base_url, p.enabled,
                      p.created_at, p.updated_at, r.adapter_version,
                      r.mapping_version, r.access_review_status,
                      r.enabled AS adapter_enabled, r.reviewed_at
               FROM bookmaker_profiles p
               LEFT JOIN bookmaker_adapter_registry r ON r.provider_id=p.provider_id
               ORDER BY p.display_name"""
        ).fetchall()
    providers = []
    for profile in profiles:
        provider_id = profile["provider_id"]
        providers.append({
            **profile,
            "enabled": bool(profile["enabled"]),
            "selected": provider_id == settings["active_provider_id"],
            "adapter_status": (
                "blocked_by_published_terms" if provider_id == "betpawa_ug"
                else "verified_enabled" if profile["access_review_status"] == "verified"
                    and profile["adapter_enabled"]
                else "pending_review" if profile["access_review_status"] == "pending"
                else "not_registered"
            ),
            "adapter_version": profile["adapter_version"],
            "mapping_version": profile["mapping_version"],
            "access_review_status": profile["access_review_status"],
            "adapter_enabled": bool(profile["adapter_enabled"]) if profile["adapter_enabled"] is not None else False,
            "reviewed_at": profile["reviewed_at"],
            "server_access_approved": (
                os.getenv(
                    "BOOKMAKER_" + re.sub(r"[^A-Z0-9]", "_", provider_id.upper())
                    + "_ACCESS_APPROVED", "false"
                ).lower() == "true"
            ),
            "host_allowlist_configured": bool(os.getenv(
                "BOOKMAKER_" + re.sub(r"[^A-Z0-9]", "_", provider_id.upper())
                + "_ALLOWED_HOSTS"
            )),
            "access_status": (
                "automated_access_prohibited" if provider_id == "betpawa_ug"
                else profile["access_review_status"] or "not_reviewed"
            ),
            "access_note": (
                "Published terms prohibit automated scripts/bots and AI-system development or validation using site content."
                if provider_id == "betpawa_ug" else
                "Confirm provider permission and licence before implementing collection."
            ),
            "secrets": _bookmaker_secret_status(provider_id),
        })
    return {
        "active_provider_id": settings["active_provider_id"],
        "markets_enabled": bool(settings["markets_enabled"]),
        "scan_interval_minutes": settings["scan_interval_minutes"],
        "updated_at": settings["updated_at"],
        "scanning_active": False,
        "providers": providers,
        "note": "Provider selection is stored, but collection remains disabled until a compliant, verified read-only adapter exists.",
    }


@app.patch("/api/v1/bookmakers", dependencies=[Depends(require_auth)])
def patch_bookmaker_settings(payload: BookmakerSettingsPatch) -> dict[str, Any]:
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=400, detail="No bookmaker settings supplied")
    if values.get("markets_enabled") is True:
        with db() as conn:
            current = conn.execute(
                "SELECT active_provider_id FROM bookmaker_settings WHERE id=1"
            ).fetchone()
            selected_provider = values.get("active_provider_id") or current["active_provider_id"]
            profile = conn.execute(
                "SELECT base_url, enabled FROM bookmaker_profiles WHERE provider_id=?",
                (selected_provider,),
            ).fetchone()
            adapter = conn.execute(
                """SELECT access_review_status, enabled
                   FROM bookmaker_adapter_registry WHERE provider_id=?""",
                (selected_provider,),
            ).fetchone()
        prefix = "BOOKMAKER_" + re.sub(r"[^A-Z0-9]", "_", selected_provider.upper())
        approved_hosts = {
            host.strip().lower()
            for host in os.getenv(prefix + "_ALLOWED_HOSTS", "").split(",")
            if host.strip()
        }
        profile_host = (urlparse(profile["base_url"]).hostname or "").lower() if profile else ""
        if (
            selected_provider == "betpawa_ug"
            or not profile or not profile["enabled"]
            or not adapter or adapter["access_review_status"] != "verified"
            or not adapter["enabled"]
            or os.getenv(prefix + "_ACCESS_APPROVED", "false").lower() != "true"
            or not profile_host or profile_host not in approved_hosts
        ):
            raise HTTPException(
                status_code=409,
                detail="Market collection requires a verified enabled adapter, server-side access approval, and a matching host allowlist.",
            )
    if "active_provider_id" in values:
        with db() as conn:
            profile = conn.execute(
                "SELECT enabled FROM bookmaker_profiles WHERE provider_id=?",
                (values["active_provider_id"],),
            ).fetchone()
        if not profile or not profile["enabled"]:
            raise HTTPException(status_code=422, detail="Selected bookmaker is not registered or is disabled.")
    assignments = []
    params: list[Any] = []
    for key, value in values.items():
        assignments.append(f"{key}=?")
        params.append(int(value) if isinstance(value, bool) else value)
    assignments.append("updated_at=CURRENT_TIMESTAMP")
    with db() as conn:
        conn.execute(
            f"UPDATE bookmaker_settings SET {', '.join(assignments)} WHERE id=1", params
        )
    return get_bookmaker_settings()


@app.post("/api/v1/bookmakers", status_code=201, dependencies=[Depends(require_auth)])
def register_bookmaker(payload: BookmakerProfileCreate) -> dict[str, Any]:
    parsed = urlparse(payload.base_url)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
        or parsed.query or parsed.fragment or parsed.port not in (None, 443)
        or parsed.hostname.lower() in {"localhost", "127.0.0.1", "::1"}
    ):
        raise HTTPException(status_code=422, detail="Bookmaker URL must be a public HTTPS origin without credentials, query, or custom port.")
    if payload.provider_id == "betpawa_ug":
        raise HTTPException(status_code=409, detail="The BetPawa Uganda profile is already registered.")
    with db() as conn:
        conn.execute(
            """INSERT INTO bookmaker_profiles (provider_id, display_name, base_url, enabled)
               VALUES (?, ?, ?, 1)
               ON CONFLICT(provider_id) DO UPDATE SET
                 display_name=excluded.display_name, base_url=excluded.base_url,
                 enabled=1, updated_at=CURRENT_TIMESTAMP""",
            (payload.provider_id, payload.display_name.strip(), payload.base_url.rstrip("/")),
        )
    return get_bookmaker_settings()


@app.post("/api/v1/markets/observations", status_code=201, dependencies=[Depends(require_auth)])
def ingest_market_observations(payload: MarketObservationBatch) -> dict[str, Any]:
    with db() as conn:
        profile = conn.execute(
            "SELECT enabled FROM bookmaker_profiles WHERE provider_id=?",
            (payload.provider_id,),
        ).fetchone()
        if not profile or not profile["enabled"]:
            raise HTTPException(status_code=422, detail="Bookmaker profile is not registered or enabled.")

        normalized = []
        for index, raw in enumerate(payload.observations):
            try:
                normalized.append(normalize_market_observation(raw, provider=payload.provider_id))
            except MarketRecordError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"observation_index": index, "reason": str(exc)},
                ) from exc

        result = persist_market_observations(
            conn, normalized, max_rows=MAX_MARKET_SNAPSHOTS
        )
    return {
        "status": "stored",
        "provider_id": payload.provider_id,
        **result,
        "max_retained_snapshots": MAX_MARKET_SNAPSHOTS,
        "probabilities_inferred": False,
    }


@app.get("/api/v1/markets/compare", dependencies=[Depends(require_auth)])
def compare_market_prices(limit: int = 100) -> dict[str, Any]:
    limit = max(1, min(limit, 200))
    with db() as conn:
        comparison = compare_latest_market_prices(conn, limit=limit)
        storage = conn.execute(
            "SELECT COUNT(*) AS retained, MAX(observed_at_utc) AS latest_observation "
            "FROM market_snapshots"
        ).fetchone()
        providers = conn.execute(
            "SELECT COUNT(DISTINCT provider_id) AS n FROM market_snapshots"
        ).fetchone()["n"]
    return {
        **comparison,
        "storage": {
            "retained_snapshots": storage["retained"],
            "max_snapshots": MAX_MARKET_SNAPSHOTS,
            "providers_with_data": providers,
            "latest_observation_utc": storage["latest_observation"],
        },
    }


@app.get("/api/v1/markets/history", dependencies=[Depends(require_auth)])
def market_price_history(
    provider_id: str,
    event_id: str,
    market_key: str,
    selection_key: str,
    limit: int = 100,
) -> dict[str, Any]:
    limit = max(2, min(limit, 500))
    with db() as conn:
        rows = conn.execute(
            """SELECT provider_id, event_id, market_key, selection_key,
                      decimal_odds, selection_status, observed_at_utc, source_url,
                      mapping_version
               FROM market_snapshots
               WHERE provider_id=? AND event_id=? AND market_key=? AND selection_key=?
               ORDER BY observed_at_utc DESC, id DESC LIMIT ?""",
            (provider_id, event_id, market_key, selection_key, limit),
        ).fetchall()
    items = list(reversed(rows))
    return {
        "provider_id": provider_id,
        "event_id": event_id,
        "market_key": market_key,
        "selection_key": selection_key,
        "items": items,
        "count": len(items),
    }


@app.post("/api/v1/jobs", status_code=202, dependencies=[Depends(require_auth)])
def register_job(payload: JobRequest) -> dict[str, Any]:
    with db() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO job_ledger
               (idempotency_key, job_type, state, detail)
               VALUES (?, ?, 'queued', 'Accepted into ledger; awaiting worker')""",
            (payload.idempotency_key, payload.job_type),
        )
        row = conn.execute(
            "SELECT id, idempotency_key, job_type, state, created_at "
            "FROM job_ledger WHERE idempotency_key=?",
            (payload.idempotency_key,),
        ).fetchone()
    return row


@app.get("/api/v1/jobs", dependencies=[Depends(require_auth)])
def list_jobs(limit: int = 50) -> dict[str, Any]:
    limit = max(1, min(limit, 100))
    with db() as conn:
        rows = conn.execute(
            """SELECT j.id, j.idempotency_key, j.job_type, j.state,
                      j.created_at, j.updated_at,
                      (SELECT COUNT(*) FROM job_attempts a WHERE a.job_id=j.id) AS attempt_count
               FROM job_ledger j ORDER BY j.id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return {"items": rows}


@app.get("/api/v1/jobs/{job_id}/attempts", dependencies=[Depends(require_auth)])
def list_job_attempts(job_id: int) -> dict[str, Any]:
    with db() as conn:
        job = conn.execute("SELECT id FROM job_ledger WHERE id=?", (job_id,)).fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        rows = conn.execute(
            """SELECT attempt_no, state, started_at, finished_at, detail
               FROM job_attempts WHERE job_id=?
               ORDER BY attempt_no ASC""",
            (job_id,),
        ).fetchall()
    return {"job_id": job_id, "count": len(rows), "items": rows}


@app.get("/api/v1/incidents", dependencies=[Depends(require_auth)])
def list_incidents(
    job_id: int | None = None,
    severity: str | None = None,
    incident_status: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """List sanitized worker incidents, newest first, with bounded filters."""
    if severity is not None and severity not in {"info", "warning", "error", "critical"}:
        raise HTTPException(status_code=422, detail="Unsupported incident severity")
    if incident_status is not None and incident_status not in {"open", "resolved"}:
        raise HTTPException(status_code=422, detail="Unsupported incident status")
    limit = max(1, min(limit, 100))
    clauses: list[str] = []
    params: list[Any] = []
    if job_id is not None:
        if job_id < 1:
            raise HTTPException(status_code=422, detail="job_id must be positive")
        clauses.append("job_id=?")
        params.append(job_id)
    if severity is not None:
        clauses.append("severity=?")
        params.append(severity)
    if incident_status is not None:
        clauses.append("status=?")
        params.append(incident_status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with db() as conn:
        rows = conn.execute(
            f"""SELECT id, job_id, attempt_no, reason, severity, status, summary,
                       detail, occurrence_count, created_at, last_seen_at,
                       resolved_at, resolution_detail
                FROM incidents {where}
                ORDER BY id DESC LIMIT ?""",
            (*params, limit),
        ).fetchall()
    return {"count": len(rows), "items": rows}


@app.get("/api/v1/fixtures", dependencies=[Depends(require_auth)])
def list_fixtures(
    date_from: str | None = None,
    date_to: str | None = None,
    match_status: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    from datetime import date

    clauses = []
    params: list[Any] = []
    for value, operator, field in (
        (date_from, ">=", "utc_date"),
        (date_to, "<=", "utc_date"),
    ):
        if value:
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Dates must use YYYY-MM-DD") from exc
            clauses.append(f"{field} {operator} ?")
            params.append(value + ("T23:59:59Z" if operator == "<=" else "T00:00:00Z"))
    if match_status:
        if len(match_status) > 32:
            raise HTTPException(status_code=400, detail="Invalid match status")
        clauses.append("status = ?")
        params.append(match_status.upper())
    limit = max(1, min(limit, 250))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with db() as conn:
        rows = conn.execute(
            "SELECT match_id, competition_code, utc_date, status, home_team, away_team, "
            "home_score, away_score, source_updated_at, fetched_at "
            "FROM fixtures" + where + " ORDER BY utc_date ASC LIMIT ?",
            tuple(params + [limit]),
        ).fetchall()
    return {"source": "football-data.org", "count": len(rows), "items": rows}


@app.get("/api/v1/summary", dependencies=[Depends(require_auth)])
def data_summary() -> dict[str, Any]:
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) AS n FROM fixtures").fetchone()["n"]
        upcoming = conn.execute(
            "SELECT COUNT(*) AS n FROM fixtures WHERE status IN ('SCHEDULED','TIMED')"
        ).fetchone()["n"]
        completed = conn.execute(
            "SELECT COUNT(*) AS n FROM fixtures WHERE status='FINISHED'"
        ).fetchone()["n"]
        last_sync = conn.execute(
            "SELECT MAX(fetched_at) AS t FROM fixtures"
        ).fetchone()["t"]
    return {
        "fixtures_total": total,
        "upcoming": upcoming,
        "completed": completed,
        "last_fixture_sync": last_sync,
        "source": "football-data.org",
    }


@app.post("/api/v1/analyze", dependencies=[Depends(require_auth)])
def analyze_match(payload: AnalysisRequest) -> dict[str, Any]:
    """Calculate scoreline probabilities from explicitly supplied expected goals."""
    try:
        return predict_scoreline(
            payload.home_xg,
            payload.away_xg,
            rho=payload.rho,
            max_goals=payload.max_goals,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/fixtures/{match_id}/estimate", dependencies=[Depends(require_auth)])
def estimate_fixture(match_id: int) -> dict[str, Any]:
    """Estimate xG using only earlier completed fixtures in the same competition."""
    with db() as conn:
        target = conn.execute(
            "SELECT match_id, competition_code, utc_date, status, home_team, away_team "
            "FROM fixtures WHERE match_id=?",
            (match_id,),
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Fixture not found")
        if not target["competition_code"]:
            raise HTTPException(status_code=409, detail="Fixture has no competition code")
        history = conn.execute(
            "SELECT home_team, away_team, home_score, away_score, status, utc_date "
            "FROM fixtures WHERE competition_code=? AND status='FINISHED' "
            "AND utc_date < ? AND home_score IS NOT NULL AND away_score IS NOT NULL "
            "ORDER BY utc_date DESC LIMIT 500",
            (target["competition_code"], target["utc_date"]),
        ).fetchall()

    estimate = estimate_expected_goals(
        history, target["home_team"], target["away_team"]
    )
    if not estimate["ready"]:
        return {
            "match_id": match_id,
            "fixture": target,
            "estimate": estimate,
            "probability_analysis": None,
        }
    try:
        probabilities = predict_scoreline(
            estimate["home_xg"], estimate["away_xg"]
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "match_id": match_id,
        "fixture": target,
        "estimate": estimate,
        "probability_analysis": probabilities,
    }


@app.get("/api/v1/evaluate", dependencies=[Depends(require_auth)])
def evaluate_competition(competition_code: str, limit: int = 100) -> dict[str, Any]:
    if not competition_code or len(competition_code) > 12:
        raise HTTPException(status_code=400, detail="A valid competition code is required")
    if not 1 <= limit <= 200:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 200")
    with db() as conn:
        fixtures = conn.execute(
            "SELECT home_team, away_team, home_score, away_score, status, utc_date "
            "FROM fixtures WHERE competition_code=? AND status='FINISHED' "
            "AND home_score IS NOT NULL AND away_score IS NOT NULL "
            "ORDER BY utc_date DESC LIMIT 1000",
            (competition_code,),
        ).fetchall()
    return {
        "competition_code": competition_code,
        "evaluation": evaluate_walk_forward(fixtures, evaluation_limit=limit),
    }


@app.post("/api/v1/fixtures/{match_id}/predict", dependencies=[Depends(require_auth)])
def predict_fixture(match_id: int) -> dict[str, Any]:
    """Create one idempotent model prediction for a fixture with sufficient history."""
    with db() as conn:
        target = conn.execute(
            "SELECT match_id, competition_code, utc_date, status, home_team, away_team "
            "FROM fixtures WHERE match_id=?", (match_id,)
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Fixture not found")
        if target["status"] == "FINISHED":
            raise HTTPException(status_code=409, detail="Cannot create a pre-match prediction for a finished fixture")
        if not target["competition_code"]:
            raise HTTPException(status_code=409, detail="Fixture has no competition code")
        history = conn.execute(
            "SELECT home_team, away_team, home_score, away_score, status, utc_date "
            "FROM fixtures WHERE competition_code=? AND status='FINISHED' AND utc_date < ? "
            "AND home_score IS NOT NULL AND away_score IS NOT NULL "
            "ORDER BY utc_date DESC LIMIT 500",
            (target["competition_code"], target["utc_date"]),
        ).fetchall()

    estimate = estimate_expected_goals(history, target["home_team"], target["away_team"])
    if not estimate["ready"]:
        return {"status": "not_ready", "fixture": target, "estimate": estimate}
    probabilities = predict_scoreline(estimate["home_xg"], estimate["away_xg"])
    p = probabilities["probabilities"]
    with db() as conn:
        existing = conn.execute(
            "SELECT id FROM prediction_records WHERE fixture_id=? AND model_version=?",
            (match_id, probabilities["model_version"]),
        ).fetchone()
        count = conn.execute("SELECT COUNT(*) AS n FROM prediction_records").fetchone()["n"]
        if not existing and count >= MAX_PREDICTIONS:
            raise HTTPException(status_code=507, detail="Prediction storage capacity reached")
        conn.execute(
            """INSERT OR IGNORE INTO prediction_records
               (fixture_id, model_version, p_home, p_draw, p_away)
               VALUES (?, ?, ?, ?, ?)""",
            (match_id, probabilities["model_version"], p["home_win"], p["draw"], p["away_win"]),
        )
        record = conn.execute(
            "SELECT id, fixture_id, model_version, p_home, p_draw, p_away, "
            "actual_outcome, brier_score, created_at, graded_at "
            "FROM prediction_records WHERE fixture_id=? AND model_version=?",
            (match_id, probabilities["model_version"]),
        ).fetchone()
    return {
        "status": "stored",
        "prediction": record,
        "estimate": estimate,
        "probability_analysis": probabilities,
    }


@app.get("/api/v1/fixtures/{match_id}/intelligence", dependencies=[Depends(require_auth)])
def fixture_intelligence(match_id: int, freshness_minutes: int = 15) -> dict[str, Any]:
    """Join historical model output with fresh, complete bookmaker 1X2 markets."""
    if not 1 <= freshness_minutes <= 120:
        raise HTTPException(status_code=400, detail="freshness_minutes must be between 1 and 120")
    with db() as conn:
        target = conn.execute(
            "SELECT match_id, competition_code, utc_date, status, home_team, away_team "
            "FROM fixtures WHERE match_id=?",
            (match_id,),
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Fixture not found")
        if target["status"] == "FINISHED":
            raise HTTPException(status_code=409, detail="Pre-match intelligence is unavailable for finished fixtures")
        if not target["competition_code"]:
            raise HTTPException(status_code=409, detail="Fixture has no competition code")
        history = conn.execute(
            "SELECT home_team, away_team, home_score, away_score, status, utc_date "
            "FROM fixtures WHERE competition_code=? AND status='FINISHED' "
            "AND utc_date < ? AND home_score IS NOT NULL AND away_score IS NOT NULL "
            "ORDER BY utc_date DESC LIMIT 500",
            (target["competition_code"], target["utc_date"]),
        ).fetchall()
        estimate = estimate_expected_goals(history, target["home_team"], target["away_team"])
        if not estimate["ready"]:
            return {
                "status": "model_not_ready",
                "fixture": target,
                "estimate": estimate,
                "probability_analysis": None,
                "market_alignment": None,
                "reason": "Market alignment is withheld until the historical model has sufficient data.",
            }
        probabilities = predict_scoreline(estimate["home_xg"], estimate["away_xg"])
        alignment = align_model_with_market(
            conn,
            target,
            probabilities["probabilities"],
            freshness_minutes=freshness_minutes,
        )
    return {
        "status": "analysis_ready",
        "fixture": target,
        "estimate": estimate,
        "probability_analysis": probabilities,
        "market_alignment": alignment,
        "decision_policy": "analysis_only_no_automated_bet_decisions",
    }


@app.get("/api/v1/fixtures/{match_id}/legacy-candidate", dependencies=[Depends(require_auth)])
def legacy_fixture_candidate(match_id: int, freshness_minutes: int = 15) -> dict[str, Any]:
    """Preview a legacy-shaped game only when one provider supplies all required fresh markets."""
    if not 1 <= freshness_minutes <= 120:
        raise HTTPException(status_code=400, detail="freshness_minutes must be between 1 and 120")
    with db() as conn:
        target = conn.execute(
            "SELECT match_id, competition_code, utc_date, status, home_team, away_team "
            "FROM fixtures WHERE match_id=?", (match_id,)
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Fixture not found")
        if target["status"] == "FINISHED":
            raise HTTPException(status_code=409, detail="Legacy pre-match candidate unavailable for finished fixture")
        if not target["competition_code"]:
            raise HTTPException(status_code=409, detail="Fixture has no competition code")
        try:
            result = build_legacy_candidate(
                conn, target, freshness_minutes=freshness_minutes
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "match_id": match_id,
        **result,
        "warning": "Preview only. This endpoint does not insert into legacy games, localStorage, trackers or prediction memory.",
    }


@app.get("/api/v1/performance", dependencies=[Depends(require_auth)])
def prediction_performance() -> dict[str, Any]:
    with db() as conn:
        summary = conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN graded_at IS NOT NULL THEN 1 ELSE 0 END) AS graded, "
            "AVG(CASE WHEN graded_at IS NOT NULL THEN brier_score END) AS mean_brier "
            "FROM prediction_records"
        ).fetchone()
        rows = conn.execute(
            "SELECT model_version, COUNT(*) AS predictions, "
            "SUM(CASE WHEN graded_at IS NOT NULL THEN 1 ELSE 0 END) AS graded, "
            "AVG(CASE WHEN graded_at IS NOT NULL THEN brier_score END) AS mean_brier "
            "FROM prediction_records GROUP BY model_version ORDER BY model_version"
        ).fetchall()
        graded_rows = conn.execute(
            "SELECT p_home, p_draw, p_away, actual_outcome, brier_score "
            "FROM prediction_records WHERE graded_at IS NOT NULL ORDER BY id DESC LIMIT 25000"
        ).fetchall()

    classes = {
        "home": ("p_home", "HOME"),
        "draw": ("p_draw", "DRAW"),
        "away": ("p_away", "AWAY"),
    }
    calibration = {}
    log_losses = []
    for label, (probability_key, outcome_key) in classes.items():
        bins = [
            {"lower": i / 10, "upper": (i + 1) / 10, "count": 0,
             "mean_predicted": None, "observed_frequency": None}
            for i in range(10)
        ]
        for row in graded_rows:
            probability = float(row[probability_key])
            index = min(9, int(probability * 10))
            bucket = bins[index]
            bucket["count"] += 1
            if bucket["mean_predicted"] is None:
                bucket["mean_predicted"] = 0.0
                bucket["observed_frequency"] = 0.0
            bucket["mean_predicted"] += probability
            bucket["observed_frequency"] += 1.0 if row["actual_outcome"] == outcome_key else 0.0
        for bucket in bins:
            if bucket["count"]:
                bucket["mean_predicted"] /= bucket["count"]
                bucket["observed_frequency"] /= bucket["count"]
        calibration[label] = bins

    for row in graded_rows:
        actual_probability = {
            "HOME": row["p_home"],
            "DRAW": row["p_draw"],
            "AWAY": row["p_away"],
        }[row["actual_outcome"]]
        log_losses.append(-math.log(max(1e-15, float(actual_probability))))

    return {
        "metric": "multiclass_brier_score",
        "lower_is_better": True,
        "brier_definition": "mean of squared errors across home/draw/away classes",
        "total_predictions": summary["total"] or 0,
        "graded_predictions": summary["graded"] or 0,
        "mean_brier": summary["mean_brier"],
        "mean_log_loss": (sum(log_losses) / len(log_losses)) if log_losses else None,
        "calibration_bins": calibration,
        "calibration_sample_threshold": 100,
        "calibration_claim": "diagnostic_only; do not interpret bins with fewer than 100 graded samples",
        "by_model": rows,
        "storage": {"max_predictions": MAX_PREDICTIONS, "used": summary["total"] or 0},
    }


@app.get("/api/v1/backfill/status", dependencies=[Depends(require_auth)])
def backfill_status() -> dict[str, Any]:
    with db() as conn:
        state = conn.execute(
            "SELECT next_date, updated_at FROM history_backfill_state WHERE id=1"
        ).fetchone()
        completed = conn.execute(
            "SELECT COUNT(*) AS n FROM fixtures WHERE status='FINISHED' "
            "AND home_score IS NOT NULL AND away_score IS NOT NULL"
        ).fetchone()["n"]
        failed = conn.execute(
            "SELECT COUNT(*) AS n FROM job_ledger WHERE idempotency_key LIKE 'history-backfill:%' "
            "AND state='failed'"
        ).fetchone()["n"]
        latest = conn.execute(
            "SELECT MAX(updated_at) AS t FROM job_ledger "
            "WHERE idempotency_key LIKE 'history-backfill:%'"
        ).fetchone()["t"]
    return {
        "enabled": False,
        "mode": "manual_workflow_dispatch_only",
        "next_date": state["next_date"] if state else None,
        "cursor_updated_at": state["updated_at"] if state else None,
        "completed_results_stored": completed,
        "failed_windows": failed,
        "last_backfill_job_update": latest,
        "max_windows_per_run": 5,
        "window_days": 7,
    }


@app.get("/api/v1/readiness/live", dependencies=[Depends(require_auth)])
def live_readiness() -> dict[str, Any]:
    """Perform a bounded read-only database check; never equate configured secrets with connectivity."""
    try:
        with db() as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
        connected = bool(row and row["ok"] == 1)
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={"database": "unavailable", "production_ready": False},
        )
    remote_database = bool(TURSO_DATABASE_URL and TURSO_AUTH_TOKEN)
    return {
        "database": "connected" if connected else "query_failed",
        "engine": "turso" if remote_database else "sqlite",
        "production_database": remote_database,
        "worker_enabled": WORKER_ENABLED,
        "production_ready": False,
        "note": "Connectivity only; provider authorization, worker execution, CI and hosted browser authentication require separate verification.",
    }


@app.get("/api/v1/readiness", dependencies=[Depends(require_auth)])
def readiness() -> dict[str, Any]:
    turso_configured = bool(TURSO_DATABASE_URL and TURSO_AUTH_TOKEN)
    fixture_source_configured = bool(os.getenv("FOOTBALL_DATA_TOKEN"))
    browser_session_configured = all((
        len(os.getenv("SNIPER_SESSION_SECRET", "").encode("utf-8")) >= 32,
        bool(os.getenv("SNIPER_WEB_PASSWORD_HASH")),
        bool(os.getenv("SNIPER_WEB_ORIGIN")),
        bool(API_TOKEN),
    ))
    return {
        "api": "api_token_configured" if API_TOKEN else "api_token_missing",
        "database": "remote_turso_credentials_configured" if turso_configured else "local_sqlite_development_only",
        "worker": "not_deployed" if not WORKER_ENABLED else "configured_not_end_to_end_verified",
        "external_data_sources": "football_data_token_configured" if fixture_source_configured else "football_data_token_missing",
        "historical_backfill": "manual_only_not_run",
        "probability_model": "dixon_coles_core_implemented",
        "expected_goals_features": "historical_sample_required",
        "prediction_grading": "implemented_waiting_for_predictions_and_results",
        "calibration": "not_established",
        "frontend_integration": (
            "browser_session_bridge_configured_not_host_verified"
            if browser_session_configured else "browser_session_bridge_implemented_configuration_pending"
        ),
        "bookmaker_browser": "not_configured",
        "market_data_provider": "not_approved_or_configured",
        "market_snapshot_store": "implemented_bounded_idempotent",
        "market_comparison_api": "implemented_awaiting_live_provider_data",
        "model_market_alignment": "implemented_waiting_for_fresh_complete_market_data",
        "command_centre_composition": "same_origin_static_host_and_login_entrypoint_implemented_not_deployed",
        "legacy_engine_adapter": "read_only_candidate_preview_implemented_not_mounted",
        "real_money_execution": "disabled",
        "production_ready": False,
    }