"""Read-only preflight for configured Sniper Engine external services.

Run from backend/: python -m app.setup_diagnostics
No credentials are printed. The optional OddsRelay check uses quote=true only
and does not download a priced odds board.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

import httpx

from app import main


def check_database() -> dict[str, Any]:
    if not main.TURSO_DATABASE_URL or not main.TURSO_AUTH_TOKEN:
        return {"configured": False, "connected": False, "engine": "local_sqlite_only"}
    try:
        with main.db() as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
        return {
            "configured": True,
            "connected": bool(row and row["ok"] == 1),
            "engine": "turso",
        }
    except Exception as exc:
        return {"configured": True, "connected": False, "engine": "turso", "error_type": type(exc).__name__}


def check_football_data(client: Any = httpx) -> dict[str, Any]:
    token = os.getenv("FOOTBALL_DATA_TOKEN", "")
    if not token:
        return {"configured": False, "authenticated": False}
    try:
        response = client.get(
            "https://api.football-data.org/v4/competitions",
            headers={"X-Auth-Token": token, "Accept": "application/json"},
            timeout=15.0,
        )
        if response.status_code != 200:
            return {"configured": True, "authenticated": False, "http_status": response.status_code}
        body = response.json()
        competitions = body.get("competitions", []) if isinstance(body, dict) else []
        return {"configured": True, "authenticated": True, "competitions_returned": len(competitions)}
    except Exception as exc:
        return {"configured": True, "authenticated": False, "error_type": type(exc).__name__}


def quote_oddsrelay(client: Any = httpx) -> dict[str, Any]:
    key = os.getenv("ODDSRELAY_KEY", "")
    if not key:
        return {"configured": False, "authenticated": False, "authorized": False, "quote_checked": False}
    if os.getenv("ODDSRELAY_PREFLIGHT_APPROVED", "false").lower() != "true":
        return {"configured": True, "authenticated": False, "authorized": False, "quote_checked": False, "reason": "explicit_approval_required_trial_starts"}
    try:
        response = client.get(
            "https://api.oddsrelay.io/v2/odds/raw",
            params={"region": os.getenv("ODDSRELAY_REGION", "ug"), "sports": "soccer", "markets": "h2h", "quote": "true"},
            headers={"Authorization": f"Bearer {key}", "Accept-Encoding": "gzip", "Accept": "application/json"},
            timeout=15.0,
        )
        if response.status_code != 200:
            return {"configured": True, "authenticated": response.status_code != 401, "authorized": False, "quote_checked": True, "http_status": response.status_code}
        body = response.json()
        return {
            "configured": True,
            "authenticated": True,
            "authorized": True,
            "quote_checked": True,
            "quoted_cost": body.get("cost"),
            "remaining_tokens": body.get("remaining"),
            "region": os.getenv("ODDSRELAY_REGION", "ug"),
            "data_board_requested": False,
        }
    except Exception as exc:
        return {"configured": True, "authenticated": False, "authorized": False, "quote_checked": True, "error_type": type(exc).__name__}


def main_check() -> int:
    result = {
        "database": check_database(),
        "football_data": check_football_data(),
        "oddsrelay_quote": quote_oddsrelay(),
        "secrets_exposed": False,
        "live_collection_started": False,
        "betting_execution": "disabled",
    }
    print(json.dumps(result, sort_keys=True))
    oddsrelay = result["oddsrelay_quote"]
    oddsrelay_ok = not oddsrelay["configured"] or not oddsrelay["quote_checked"] or oddsrelay["authorized"]
    required_ok = result["database"]["connected"] and result["football_data"]["authenticated"] and oddsrelay_ok
    return 0 if required_ok else 1


if __name__ == "__main__":
    sys.exit(main_check())
