# Sniper Engine API — V12.4 development foundation

This is an additive backend for the existing V12.2 browser interface. The original prediction modules remain intact; the development branch adds a clearly labelled V12.4 status panel to `index.html`.

## Implemented foundation

- FastAPI control-plane with bearer-token authentication and a same-origin browser session bridge (HttpOnly cookie, HMAC-signed 30-minute session, PBKDF2 password verification, CSRF protection, and server-side bearer injection).
- Same-origin static host that serves the preserved root `index.html`, existing frontend modules, and injects the password-gated V12.4 Command Centre without rewriting the legacy UI.
- Local SQLite for development and Turso remote SQL over HTTPS for stateless hosting.
- Bounded fixture table (25,000 rows by default) and prediction table (25,000 rows by default), indexed date/status queries and an idempotent job ledger.
- Central settings API, fixture list and dashboard summary endpoints.
- Authenticated Dixon–Coles scoreline analysis endpoint using explicit expected-goals inputs; returns normalized 1X2, totals, BTTS and top scorelines.
- Historical expected-goals estimator using prior completed fixtures, home/away splits and league-average shrinkage; refuses insufficient samples.
- Manual-only, resumable historical results backfill in bounded seven-day windows; only completed score results are stored, with a persistent cursor and fixture-cap enforcement.
- Idempotent pre-match prediction records and automated grading against completed results, with multiclass Brier-score reporting.
- Chronological walk-forward evaluation over a bounded competition history, using only earlier finished matches for each test prediction.
- Autopilot is OFF by default and cannot be enabled until a worker is explicitly marked available.
- Real-money bet execution is not implemented.

## Local development

```bash
cd backend
python -m venv .venv
# Activate the virtual environment, then:
pip install -r requirements.txt
export SNIPER_API_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export APP_ENV=development
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Health: `GET /health`. Server-to-server API clients require `Authorization: Bearer <SNIPER_API_TOKEN>`. The browser login endpoints are `POST /auth/login`, `GET /auth/csrf`, and `POST /auth/logout`; browser requests use the HttpOnly session cookie and CSRF header. Configure `SNIPER_WEB_PASSWORD_HASH`, `SNIPER_SESSION_SECRET` (32+ random bytes), and the exact `SNIPER_WEB_ORIGIN` in the host secret manager. Generate the password hash with `python scripts/create_web_password_hash.py` from `backend/`. Never expose the API token to browser code.

## Test database isolation

Run backend tests from `backend/` with `pytest -q`. The shared test configuration forces `APP_ENV=test`. The database connector refuses to initialize when either Turso credential is present in test mode, so tests cannot write to a remote Turso database. Use a separate local test database; never point the test suite at production data.

## Database setup

Create a Turso database and generate an auth token in the Turso account. Configure `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` as hosting secrets. The service uses Turso only when both are set. In production, missing Turso credentials cause startup failure; local SQLite is development-only. Never commit secrets.

## Fixture worker

The scheduled worker also grades up to 200 previously ungraded predictions per hourly run against final scores. It stores the multiclass Brier score once per prediction; lower is better, and no calibration claim is made from small samples. The scheduled worker uses the documented football-data.org v4 endpoint `GET /matches?dateFrom=...&dateTo=...` and the `X-Auth-Token` header. It makes at most one provider request per hourly workflow run, uses a 2-day lookback and 7-day lookahead, stores normalized fixture fields (not the full raw response), and applies an idempotency key. Provider rate limits and failures are recorded; the worker does not retry in a tight loop.

Configure these GitHub Actions repository secrets before enabling the workflow:

- `TURSO_DATABASE_URL`
- `TURSO_AUTH_TOKEN`
- `FOOTBALL_DATA_TOKEN`

The workflow is on the development branch. GitHub scheduled workflows run from the repository's default branch, so the hourly schedule is not active until the reviewed workflow reaches that branch. A manual workflow run also requires the workflow to be present on the default branch. The worker exits without making a provider request while Autopilot is OFF.

## API endpoints

- `GET /health` — public minimal liveness check.
- `GET /api/v1/status` — authenticated service/database/worker state.
- `GET|PATCH /api/v1/settings` — authenticated central settings.
- `GET /api/v1/fixtures` — authenticated, bounded fixture query.
- `GET /api/v1/summary` — authenticated fixture counts and latest sync time.
- `GET /api/v1/jobs` and `POST /api/v1/jobs` — idempotent operational ledger.
- `POST /api/v1/analyze` — authenticated Dixon–Coles probabilities from caller-supplied home/away expected goals and low-score correction parameter.
- `POST /api/v1/fixtures/{match_id}/estimate` — estimate a stored fixture using only earlier finished matches from the same competition; returns an explicit not-ready response when sample thresholds are unmet.
- `POST /api/v1/fixtures/{match_id}/predict` — create one idempotent model-version prediction when historical sample thresholds are met; finished fixtures are rejected.
- `GET /api/v1/performance` — report graded prediction counts, mean multiclass Brier score, log loss and reliability bins; it does not claim calibration until enough out-of-sample observations exist.
- `GET /api/v1/evaluate?competition_code=PL&limit=100` — bounded chronological walk-forward evaluation using up to 1,000 completed fixtures from one competition.
- `.github/workflows/sniper-history-backfill.yml` — manual-only GitHub Actions workflow; each run processes at most five seven-day windows and resumes from the stored cursor. Requires the three repository secrets.
- `GET /api/v1/backfill/status` — authenticated progress, cursor, retained completed-results count and failed-window count.
- `GET /api/v1/readiness` — reports missing components; production_ready remains false.

## Same-origin UI hosting

The FastAPI app serves the preserved repository-root `index.html` at `/`, mounts the existing `frontend/` modules at `/frontend/`, and injects the password-gated Command Centre entrypoint. This requires the host build to include the repository root; the Render blueprint therefore runs from the repository root and starts Uvicorn from `backend/`. GitHub Pages continues to serve the unchanged legacy static page and cannot use the backend session cookie across origins.

The browser session bridge has not yet been deployed or verified. Apply edge-level login rate limiting because the built-in throttle is per process. A stateless session cookie expires after 30 minutes; rotate `SNIPER_SESSION_SECRET` to invalidate all outstanding sessions.

## Vercel repository access

The connected Vercel Hobby team currently cannot access this GitHub repository. A project-link attempt returned `repo_no_access`: Vercel requires admin or write access to the repository. The Vercel GitHub App must be installed/authorized on the GitHub account that owns `sharma456ug/Odd-Analyst-V12.2`, with access to this repository. After that, the project can be linked with `backend/` as its root directory. The FastAPI Python runtime is supported by Vercel, but the live API still requires the production Turso and API-token secrets.

## Hosting boundary and costs

GitHub Pages serves the existing static frontend only; it does not run this Python API or Playwright. The included Render blueprint is a **test deployment template only**. Render documents that free web services spin down after 15 minutes idle, have ephemeral filesystems and are not intended for production. Turso avoids dependence on a local database file, but a sleeping API still has cold starts and is not an always-on production service.

The connected Vercel workspace currently has no project linked to this repository. Do not deploy to the unrelated Vercel projects belonging to a different GitHub repository/account. No paid plan or service has been created.

## Not production complete

Turso has not yet been provisioned or connectivity-tested. The worker has not run against a real provider token. The API has not been deployed to a persistent production host. Frontend integration, data-provider coverage for injuries/lineups/odds, player availability and odds data, advanced team-strength estimation, statistically robust calibration and model comparison, learning compaction, incident automation, frontend integration, and end-to-end tests remain incomplete. The current model is a mathematical probability calculator, not a validated betting edge or a recommendation engine. Historical backfill is implemented but not yet run: it requires Turso and football-data.org secrets, is manually triggered, and processes a maximum of five seven-day windows per invocation. No bookmaker login automation or real-money bet placement endpoint exists.
