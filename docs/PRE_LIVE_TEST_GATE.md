# V12.4 pre-live test gate

This branch is a development candidate, not a live-ready betting system. Do not enable scheduled collection, merge to `main`, or deploy to production until every applicable gate below has evidence attached to the release.

## Current verified repository state

- Development branch: `v12.4-market-intelligence-foundation`.
- Backend CI includes compile, pytest, and secure frontend bridge tests, and now supports manual `workflow_dispatch`.
- Market ingestion, normalization, bounded persistence, canonical market mapping, provider registry, worker orchestration, read-only legacy candidate preview, and model/market alignment APIs are implemented.
- Market collection and fixture autopilot default OFF.
- Real-money execution is not implemented.
- No live bookmaker adapter is registered by default.
- No live provider data has been collected or reconciled.
- A FastAPI browser-session bridge, PBKDF2 password-hash helper, CSRF enforcement, same-origin frontend helper, login bootstrap, and static host that injects the Command Centre into the preserved legacy UI are implemented with tests. They are not yet CI-verified or deployed. GitHub Pages remains unchanged; the same-origin version is served only when the FastAPI host is deployed.
- The Render blueprint is a test template only; the service has not been deployed.
- The GitHub Actions run/status for the latest development commits has not been observed. A workflow file existing is not evidence that CI passed.

## Required gates before the first live data test

1. **Automated tests:** Run the GitHub Actions backend workflow on this exact branch head. Require compileall, the complete pytest suite, and frontend bridge tests to pass. Save the run URL and commit SHA.
2. **Local test evidence:** Run the same backend and frontend suites from a clean checkout. Confirm tests use isolated SQLite and cannot access production Turso.
3. **Database:** Provision a dedicated non-production Turso database; configure URL/token as server-side secrets; verify read/write, migrations, idempotency, retention limits, and restore procedure.
4. **Fixture source:** Configure a valid football-data.org token as a secret; run one bounded fixture sync; reconcile returned counts, competition codes, kickoff times, and final scores.
5. **Market provider:** Select a provider whose automated read-only access is explicitly authorized. Implement and review its adapter, exact host allowlist, versioned market mappings, source provenance, freshness checks, and provider-specific test fixtures. Do not use BetPawa automated collection without explicit written authorization. Never bypass login protections, CAPTCHA, MFA, rate limits, or access controls.
6. **Worker:** Verify the dedicated worker runtime and browser dependencies. Run one manually triggered, bounded, read-only collection cycle against the authorized provider. Confirm the worker ledger, persisted observations, duplicate handling, failure handling, and no unexpected network destinations.
7. **Model and market:** Use a known test fixture to verify canonical event matching, same-provider quote completeness, freshness rejection, cross-provider comparison, implied-probability handling, and model/market alignment. Keep model calibration marked unestablished until adequate out-of-sample graded data exists.
8. **UI and authentication:** Configure the browser session secrets, deploy the API and UI under one HTTPS origin (or reviewed same-origin reverse proxy), apply edge login rate limiting, and security-test login, cookie flags, CSRF rejection, logout, expiry and token non-disclosure before mounting the Command Centre.
9. **Operational controls:** Verify kill switch, collection OFF default, bounded schedules, concurrency/locks, request budgets, database caps, alerting, audit trail, and rollback.
10. **Release decision:** Only after all applicable gates pass should a separate, explicit deployment authorization be considered. A passing unit suite alone is not production readiness.

## First live test scope

The first live test must be read-only and limited to one approved provider, one short collection interval, and a small observation cap. It must not place bets, create betslips, deposit, withdraw, or mutate legacy prediction/bankroll state. Record the exact commit SHA, provider adapter/mapping versions, test window, observation counts, rejected records, duplicates, and job-ledger outcome.

## Current blockers

- CI run evidence is still absent for the latest branch head. The workflow-only bootstrap PR must be merged into `main` before GitHub can run the V12.4 pull-request workflow; then manually dispatch Backend CI on the V12.4 branch or push a new commit.
- A clean-checkout test run has not been performed in the available development environment.
- Production/non-production Turso credentials and football-data.org token have not been configured or verified.
- No market-data provider has been approved or integrated. OddsRelay is a researched Uganda-coverage candidate only; its personal-use/business licence boundary must be confirmed before adoption.
- Worker deployment and live provider reconciliation have not been performed.
- Browser-session and same-origin static-host code are implemented, but host secrets, deployment, edge rate limiting and security verification remain incomplete.
- Production deployment is intentionally not performed.
