# V12.4 secure service setup

This document is a deployment checklist. It does not contain credentials. Never paste API keys, database tokens, passwords, browser cookies, or session secrets into GitHub files, issues, pull requests, or ChatGPT.

## 1. Create an isolated Turso database

1. Sign in to the Turso dashboard and create a dedicated database for Sniper Engine testing. Do not reuse a production database.
2. Copy its database URL and create a database auth token.
3. In the backend host's secret/environment settings, add:
   - `TURSO_DATABASE_URL`
   - `TURSO_AUTH_TOKEN`
   - `SNIPER_API_TOKEN` (generate a unique high-entropy token)
   - `APP_ENV=production`
4. Configure the same database URL/token as GitHub Actions repository secrets for any workflow that uses the remote DB:
   - `TURSO_DATABASE_URL`
   - `TURSO_AUTH_TOKEN`
5. Do not set Turso credentials in CI test jobs. The test suite must remain isolated to SQLite. The test connector rejects remote Turso credentials under `APP_ENV=test`.
6. Verify database connectivity from the deployed backend's authenticated status/readiness endpoints. Confirm the reported engine is `turso`; do not infer success merely because environment variables exist.
7. Keep a separate test database and a backup/restore procedure before any data migration.

## 2. Configure football-data.org

1. Create or sign in to a football-data.org account and obtain an API token.
2. Add it as `FOOTBALL_DATA_TOKEN` in GitHub Actions repository secrets for fixture-sync/backfill workflows and in the worker host secret manager if the worker runs there.
3. Never put it in frontend JavaScript or a committed `.env` file.
4. Run one manual, bounded fixture sync. Confirm request count, provider response, competition codes, kickoff timestamps, scores and idempotent rerun behavior before enabling a schedule.

## 3. Candidate Uganda odds feed: OddsRelay

Research snapshot (10 December 2026): OddsRelay documents an Uganda (`ug`) region and lists eight bookmakers with football coverage: BangBet, Betika, betPawa, Fortebet Uganda, Gal Sport Betting, KBet, MSport and Premier Bet Uganda. Uganda is a raw-odds region (not a matched-odds region) with historical odds, in-play prices and event state; there are no exchanges in that region. The API documents nested bookmaker prices and an API key sent in an Authorization header. Its free tier is documented as 50,000 tokens for 14 days without a card. The provider's terms say the trial starts on the first data request and explicitly count a free quote as that first request. Do not run the OddsRelay quote preflight until you intentionally want to start the trial. Coverage can change and is not a guarantee that every event or market is available.

Official references:
- https://oddsrelay.io/coverage/uganda
- https://oddsrelay.io/docs
- https://oddsrelay.io/docs/reference
- https://oddsrelay.io/docs/sample-data
- https://oddsrelay.io/terms

This is a candidate only, not an approved or integrated provider. Important licence boundary: the current published terms say the free 14-day trial can be used by a business to try the service, but paid self-serve plans are for personal use only. Business use or serving other people with the data or derived outputs requires an Enterprise Order. If Sniper Engine is intended for business/commercial use or will serve other users, do not use a paid self-serve plan; obtain written Enterprise terms first. The account holder must be at least 18. Before activation:
- create an account and review the current API/data terms and permitted retention/use, including clauses 4–5 and the Acceptable Use Policy;
- confirm the Uganda region, target bookmakers, required markets and expected token cost in the provider dashboard;
- confirm the provider's source provenance and whether the desired bookmaker feeds are available on the selected plan;
- after approval and key creation, set `ODDSRELAY_KEY` in the worker secret manager. The diagnostics script skips the quote unless `ODDSRELAY_PREFLIGHT_APPROVED=true`; the manual workflow asks `start_oddsrelay_trial=yes` before making the free quote request. That quote does not retrieve a priced odds board, but it starts the trial if it is the first request;
- approve the provider explicitly for this application.

If adopted, use an API adapter with `ODDSRELAY_KEY` on the server/worker only. Do not automate bookmaker websites to obtain the same data. The existing Playwright framework remains a separate, disabled option for other sources only where their terms and written permissions allow automated access.

## 4. GitHub Actions test and worker secrets

Repository → Settings → Secrets and variables → Actions → New repository secret.

For fixture workflows:
- `TURSO_DATABASE_URL`
- `TURSO_AUTH_TOKEN`
- `FOOTBALL_DATA_TOKEN`

For a future market-worker workflow, only after the provider adapter has been reviewed:
- `ODDSRELAY_KEY` (if OddsRelay is approved)

Do not add API secrets to GitHub Actions variables. Use secrets. Do not add secrets to pull-request workflows from forks. The current CI test workflow does not need production credentials. The V12.4 CI workflow must first be added to the default branch through the separate workflow-only PR; the draft application PR cannot trigger it until that bootstrap is merged. After the workflow is available on `main`, manually run Backend CI against `v12.4-market-intelligence-foundation` or push a new commit to that branch.

## 5. Secure Command Centre host

The backend now includes a single-user browser session bridge in `backend/app/browser_auth.py`. It issues a short-lived HttpOnly session cookie, derives CSRF tokens, validates same-origin requests, and translates valid browser sessions into the API bearer credential server-side. The frontend helper now includes a CSRF token provider. This code is implemented but has not yet been executed by CI or deployed. Before mounting the Command Centre, configure and deploy it behind a same-origin HTTPS host that:
- authenticates the user through a proper identity/session mechanism;
- sets a Secure, HttpOnly, SameSite cookie;
- validates CSRF tokens on all state-changing requests;
- injects `SNIPER_API_TOKEN` server-side and never returns it to the browser;
- allows only the documented `/api/v1/` routes;
- rate-limits login and API requests;
- redacts credentials and session tokens from logs;
- serves the UI and API under the same HTTPS origin, or uses an equivalently secure reverse-proxy arrangement.

To configure the browser session bridge:
1. Run `python scripts/create_web_password_hash.py` from the `backend/` directory on a trusted computer. Copy only the generated hash into the host secret manager as `SNIPER_WEB_PASSWORD_HASH`.
2. Generate a separate random secret of at least 32 bytes and store it as `SNIPER_SESSION_SECRET`.
3. Set `SNIPER_WEB_ORIGIN` to the exact HTTPS origin that serves the UI and API.
4. Keep `SNIPER_API_TOKEN` server-side. Set `APP_ENV=production` so the session cookie is Secure.
5. Apply edge-level login rate limiting and request logging redaction. The built-in five-failure throttle is per application process and is only an additional safeguard.
6. Test login, cookie flags, CSRF rejection, logout, expiry, cross-origin rejection and API token non-disclosure before enabling the UI.

To mount the login gate on a same-origin hosted copy of the UI, load `/frontend/sniper-browser-app.js` as an ES module and call `mountSniperBrowserApp({ root: document.querySelector('#app-root') })`. The entrypoint submits the password to `/auth/login`, then mounts the existing Command Centre with the same-origin API and CSRF helpers. It has not been added to the GitHub Pages build because GitHub Pages cannot host this BFF or share a same-origin session with a separate API host. Do not enable browser bearer-token storage or place `SNIPER_API_TOKEN` in localStorage/sessionStorage. The Command Centre remains unmounted until the UI is served by the same HTTPS origin (or a reviewed reverse proxy) and the bridge has passing tests.

## 6. Live-test gate

The first live test is one manually triggered, read-only collection against an approved provider, capped to a small batch. Verify source timestamps, bookmaker identities, event matching, market mapping, duplicates, rejected rows, ledger state and database retention. No betslips, wagers, deposits, withdrawals, or automated execution are part of this test. Keep all schedules and autopilot switches OFF until the controlled test is reviewed.
