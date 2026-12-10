# Sniper Engine API — V12.3 foundation

This is the first isolated backend foundation for the existing V12.2 browser interface. It does not replace or rewrite `index.html`.

## Current scope

- FastAPI control-plane with bearer-token authentication.
- SQLite WAL database, bounded database growth, idempotent job ledger and 5,000-row retention cap.
- Central settings API with safe defaults.
- Autopilot cannot be switched on until a worker is explicitly configured.
- Real-money execution is deliberately absent and disabled.

## Run locally

```bash
cd backend
python -m venv .venv
# Activate the virtual environment, then:
pip install -r requirements.txt
export SNIPER_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export APP_ENV=development
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Health check: `GET /health`. Private endpoints require `Authorization: Bearer <SNIPER_API_TOKEN>`.

## Tests

```bash
cd backend
pytest -q
```

## Deployment boundary

GitHub Pages only serves the existing static frontend; it cannot host this persistent Python API or a Playwright worker. Deploy this backend to a separate Python-capable host with persistent storage and TLS. Set `SNIPER_API_TOKEN` and `SNIPER_DB_PATH` as host-side environment variables; never commit secrets. Do not set `SNIPER_WORKER_ENABLED=true` until a worker has been deployed and independently verified.

## Not production complete

No external fixture/odds provider, Turso adapter, bookmaker browser session, scheduled worker, model validation pipeline, or end-to-end frontend integration is included yet. The readiness endpoint reports these gaps rather than presenting a false green status. No bet placement endpoint exists.
