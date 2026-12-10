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

Research snapshot (10 December 2026): OddsRelay documents an Uganda (`ug`) region and lists eight bookmakers with football coverage, including Betika, Fortebet Uganda, Gal Sport Betting, MSport and Premier Bet Uganda. It documents raw bookmaker prices, event state, historical odds and an API key sent in an Authorization header. Its free tier is documented as 50,000 tokens for 14 days without a card. Coverage can change and is not a guarantee that every event or market is available.

Official references:
- https://oddsrelay.io/coverage/uganda
- https://oddsrelay.io/docs
- https://oddsrelay.io/docs/reference
- https://oddsrelay.io/docs/sample-data

This is a candidate only, not an approved or integrated provider. Before activation:
- create an account and review the current API/data terms and permitted retention/use;
- confirm the Uganda region, target bookmakers, required markets and expected token cost in the provider dashboard;
- confirm the provider's source provenance and whether the desired bookmaker feeds are available on the selected plan;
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

Do not add API secrets to GitHub Actions variables. Use secrets. Do not add secrets to pull-request workflows from forks. The current CI test workflow does not need production credentials.

## 5. Secure Command Centre host

The current browser helper is not itself an authentication server. Before mounting the Command Centre, deploy a same-origin backend-for-frontend (BFF) or session service that:
- authenticates the user through a proper identity/session mechanism;
- sets a Secure, HttpOnly, SameSite cookie;
- validates CSRF tokens on all state-changing requests;
- injects `SNIPER_API_TOKEN` server-side and never returns it to the browser;
- allows only the documented `/api/v1/` routes;
- rate-limits login and API requests;
- redacts credentials and session tokens from logs;
- serves the UI and API under the same HTTPS origin, or uses an equivalently secure reverse-proxy arrangement.

GitHub Pages cannot host this BFF. Do not enable browser bearer-token storage or place `SNIPER_API_TOKEN` in localStorage/sessionStorage. The current frontend helper must remain unconnected until the host session/CSRF implementation is deployed and security-tested.

## 6. Live-test gate

The first live test is one manually triggered, read-only collection against an approved provider, capped to a small batch. Verify source timestamps, bookmaker identities, event matching, market mapping, duplicates, rejected rows, ledger state and database retention. No betslips, wagers, deposits, withdrawals, or automated execution are part of this test. Keep all schedules and autopilot switches OFF until the controlled test is reviewed.
