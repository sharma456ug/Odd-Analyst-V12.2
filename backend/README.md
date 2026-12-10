# Sniper Engine API — V12.3 foundation

This is the first isolated backend foundation for the existing V12.2 browser interface. It does not replace or rewrite `index.html`.

## Current scope

- FastAPI control-plane with bearer-token authentication.
- SQLite WAL database for local development, or Turso remote SQL over HTTPS for stateless hosting.
- Idempotent job ledger with a 5,000-row retention cap.
- Central settings API with safe defaults.
- Autopilot cannot be switched on until a worker is explicitly configured.
- Real-money execution is deliberately absent.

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

## Use Turso for a stateless host

Create a Turso database and generate a database auth token in the Turso account. Set `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` as host-side secrets. The service selects Turso when both are present; otherwise it uses local SQLite. Never commit either value. The database is initialised automatically on service startup.

The included Render blueprint is a free web-service template, not a guarantee of always-on compute. Free instances may sleep. No persistent local disk is assumed; remote Turso is the production database path. A separate always-on worker/scheduler is still required for unattended operation.

## Tests

```bash
cd backend
pytest -q
```

## Deployment boundary

GitHub Pages only serves the existing static frontend; it cannot host this persistent Python API or a Playwright worker. Deploy this backend separately with TLS and set all secrets through the hosting provider's environment settings. Do not set `SNIPER_WORKER_ENABLED=true` until a worker has been deployed and independently verified.

## Not production complete

No Turso account/database has been provisioned or connectivity-tested yet. External fixture/odds providers, autonomous worker, bookmaker browser session, statistical model validation, frontend integration and production hosting remain incomplete. The readiness endpoint reports these gaps rather than presenting a false green status. No bet placement endpoint exists.
