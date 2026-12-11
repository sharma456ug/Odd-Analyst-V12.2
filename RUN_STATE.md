# Sniper Engine V12.4 — Run State

Last updated: 2026-12-11  
Current phase: Phase 1 — incident integration (implementation authored; verification gate pending).  
Branch: `v12.4-market-intelligence-foundation`  
Starting HEAD: `6711d654700fe4532bbd80223cbf9eb37356bcf9`  
Latest code HEAD: `36f43423328bc8d80e9644be9df4975201b565a9`  
Previous run-state commit: `345160e1c80ef839c0c4ae547eaa74ab33617caa`

## Operating safety
- Production worker remains disabled by default.
- No real-money betting, bet placement, or bookmaker website automation.
- No OddsRelay trial or trial-triggering request.
- PR #2 (application) remains open/draft and unmerged. PR #3 (CI workflow bootstrap only) was squash-merged into `main` as `61a6817b7739470830404f056935eaffa63a6ad3` on 2026-12-11.
- No production deployment until code/CI and account prerequisites are verified.
- Production must fail closed without required database/auth configuration; no mock or SQLite fallback.

## Pre-flight
- [x] Confirm feature branch and starting commit.
- [x] Enumerate repository tree (80 tracked paths).
- [ ] Read all application, test, CI, README, blueprint, environment and run-note files.
- [ ] Review PR #2 and PR #3 metadata/diffs.
- [ ] Confirm baseline test/CI status.

## Phase checklist

### Phase 1 — Incident integration
- [x] Worker failures create incidents linked to job and attempt (implementation added; execution unverified).
- [x] Exhausted retries create incidents (separate critical event added; execution unverified).
- [x] Stale lease recovery creates incidents (implementation added; execution unverified).
- [x] Idempotency key deduplicates incidents using job + attempt + reason (implementation and assertions authored).
- [x] Successful recovery resolves/reconciles open incidents (implementation and assertions authored).
- [x] Authenticated/filterable/ordered/limited incidents API (implementation and assertions authored).
- [x] Command Centre incidents panel with severity/status filters (implementation added; browser execution unverified).
- [x] Existing Playwright provider suite files preserved unchanged.
- [ ] Existing Playwright suite execution and worker/API/dashboard integration verification.

### Phase 2 — Database verification
- [ ] Production Turso configuration fails closed.
- [ ] `scripts/verify_db.py` validates schema, indexes, RETURNING and retention.
- [ ] SQLite WAL smoke tests.
- [ ] Turso-gated transaction/concurrency/idempotency/retention integration tests.
- [ ] Turso live verification.

### Phase 3 — football-data.org adapter
- [ ] Authenticated adapter, timeouts, retry/backoff and circuit breaker.
- [ ] Dry-run/replay support and recorded response fixtures.
- [ ] Provider health in health/readiness.
- [ ] Atomic ingest and rollback on parse failure.
- [ ] Replay suite verification.
- [ ] Live credential verification.

### Phase 4 — Bookmaker provider
- [ ] BookmakerAdapter abstraction and separate feed/bookmaker identities.
- [ ] Test-only explicit StubBookmakerAdapter; forbidden in production.
- [ ] OddsRelay adapter gated by ODDSRELAY_KEY and region.
- [ ] Normalization and safety tests.
- [ ] No OddsRelay trial initiated.
- [ ] HUMAN-ACTION REQUIRED: confirm personal/commercial use, plan, trial approval and configure ODDSRELAY_KEY.

### Phase 5 — Market intelligence
- [ ] Feed-source/bookmaker separation tests.
- [ ] Equivalent market/outcome comparison tests.
- [ ] Price movement, stale odds and UTC/timezone tests.
- [ ] Duplicate observation prevention.
- [ ] CI verification.

### Phase 6 — Worker and scheduler
- [ ] Worker disabled by default and zero outbound calls when disabled.
- [ ] Environment gate cannot be overridden by DB setting.
- [ ] Scheduler/retry/lease/concurrency/restart tests.
- [ ] `scripts/controlled_run.py` one-job controlled verification.
- [ ] No live worker activation without explicit deployment configuration.

### Phase 7 — Command Centre authentication
- [ ] Production-required secrets validated.
- [ ] Shared/host-native production login rate limiting.
- [ ] Auth/session/CSRF/origin/cookie/API tests.
- [ ] Browser bearer-token non-exposure verification.
- [ ] Attempts/incidents dashboard rendering verification.

### Phase 8 — Full CI
- [ ] Compileall, pytest, frontend tests, static host and Playwright.
- [ ] GitHub Actions run on feature branch.
- [ ] All failures resolved; no unexplained skips/quarantines.
- [ ] Merge-ready PR #2/#3 summary documented; PRs remain unmerged absent separate authorization.

### Phase 9 — Deployment
- [ ] Backend host selected and trade-offs documented.
- [ ] HUMAN-ACTION REQUIRED: account access/secrets/host configuration as applicable.
- [ ] Backend + frontend deployed over HTTPS.
- [ ] Health, authenticated readiness, login bridge, DB and logs verified.
- [ ] Worker confirmed disabled.

### Phase 10 — Controlled live test
- [ ] Read-only provider data flow verified.
- [ ] DB persistence and market intelligence verified.
- [ ] Worker/job/incident lifecycle verified.
- [ ] Security and storage safety verified.
- [ ] Playwright verified.
- [ ] Every test row recorded with evidence or explicit HUMAN-ACTION REQUIRED.

## Failed / unverified gates
- Phase 1 Gate 1 is NOT PASSED: code and regression tests are present, but no executable test run has been obtained. Local checkout failed because the execution container cannot resolve github.com; the connected GitHub integration exposes repository reads/writes but no workflow-dispatch action. GitHub reports account-level Actions disablement in the repository UI (user-provided screenshot dated 2026-12-11), and the workflow page shows zero runs. The feature branch HEAD is `36f43423328bc8d80e9644be9df4975201b565a9`. The workflow file now installs Chromium, but execution is blocked by the GitHub account restriction; the connected GitHub tool also exposes no workflow-dispatch action. Do not label the phase green until GitHub re-enables Actions and CI passes, or a clean local run succeeds.

## HUMAN-ACTION REQUIRED
- Phase 1 execution gate: HUMAN ACTION REQUIRED — GitHub displays “GitHub Actions is currently disabled for your account” for `sharma456ug`. Contact GitHub Support / resolve the account restriction before attempting to run Backend CI for `v12.4-market-intelligence-foundation`. After Actions is restored, dispatch `Backend CI` and verify Python, API, worker, frontend and Chromium browser tests. Alternative: run the exact commands from a clean local checkout. The connected environment cannot clone GitHub because DNS/network access is unavailable and exposes no workflow-dispatch action.
- Phase 1 verification: run from a clean checkout (or GitHub Actions after workflow access is available): `cd backend && pip install -r requirements.txt && python -m compileall -q app tests && pytest -q && cd ../frontend && node --test tests/*.test.mjs`. Then run the existing browser/Playwright checks using the documented optional browser dependencies. Attach the run URL/output for current HEAD `d608c1f5cee58a43db07dbb3cea78b04ebb54d85`.
- Turso account/database credentials for live Turso verification.
- football-data.org token for live provider verification.
- OddsRelay commercial/personal-use determination, plan confirmation, explicit trial approval, and key configuration. Trial is intentionally not started.
- Backend hosting account/environment secrets and domain/origin configuration if not already provisioned.
- GitHub Actions secret configuration where required.

## Latest CI blocker evidence (2026-12-11)\n- User-provided GitHub Actions page screenshot explicitly states: “GitHub Actions is currently disabled for your account. Please reach out to GitHub Support for assistance.”\n- The Backend CI workflow page reports `0 workflow runs` and “This workflow has no runs yet.” This is an account restriction, not evidence of a workflow YAML failure.\n- Required human action: resolve the Actions disablement with GitHub Support. Do not keep retrying workflow dispatch or modify workflow YAML to work around an account-level restriction.\n- PR #3 workflow bootstrap is merged to `main`; feature branch workflow was also updated. PR #2 remains open/draft and must not be merged until verification and review gates are satisfied.\n\n## Phase 1 implementation evidence
- Added `backend/app/incidents.py` with durable incidents, indexed filters, unique idempotency key `job:{job_id}:attempt:{attempt_no}:reason:{reason}`, duplicate occurrence counting, and resolution metadata.
- Updated `backend/app/main.py` to initialize incident schema and expose authenticated `GET /api/v1/incidents` with `job_id`, `severity`, `status`, newest-first ordering and a 100-row cap.
- Updated `backend/app/worker.py` to record per-attempt failures, a separate critical retry-exhaustion event, stale-lease recovery, and resolve open job incidents after successful hourly sync/backfill recovery. Error details use the existing secret-redaction helper. A static review caught and fixed a retry-path bug: explicitly failed attempts are no longer overwritten with a stale-lease diagnostic when retried.
- Updated `frontend/sniper-command-centre.js` and `.css` with an incidents panel and severity/status filters. Corrected refresh payload ordering during static review.
- Existing Playwright tests were not modified. Repository inspection shows the current Playwright provider tests validate provider URL/access policy, not browser rendering of the Command Centre incidents panel; a true panel browser test is not yet present.
- Extended `backend/tests/test_api.py` for incident API authentication/filtering/deduplication, stale lease, exhaustion, failure/recovery, and cleanup.
- Added a Chromium browser test for the incidents panel and filters; CI now provisions Playwright/Chromium. Test is authored but has not been executed.
- Relevant implementation commits: `f1e24e3`, `a15fbd1`, `65b8cf5`, `11a4a09`, `844ea9d`, `f77cc15`, `aaec91c`, `f8988d8`, `edb07d6`, `ff2eebf`, `7025fd3`, `ebe05b9`, `d608c1f`, `46bdc30`, `faeb052`, `9692991`, `76d1331`, `ec686c1`, `b156250`.
- Static source inspection confirms schema initialization, API route, worker call sites, and dashboard endpoint wiring. This is not a substitute for executing the tests.
- Process deviation: GitHub contents API writes produced separate per-file commits and commit messages did not fully match the requested `phaseN: ... — ... — ...` template. Existing branch history is preserved; future commits will use the requested format rather than rewriting existing history.

## Decisions and rationale
- Continue on the existing feature branch to preserve PR #2 and PR #3.
- Use recorded fixtures and deterministic test doubles only in tests; production provider selection must fail closed rather than silently selecting a stub.
- Keep worker disabled for initial deployment and all live tests until a controlled run is explicitly configured.
- Do not merge or deploy as a side effect of this engineering run.

## Independent CI recovery (2026-12-11)
- Added .circleci/config.yml on the feature branch in commit 9210e91167b215cb49b8c8ee7db3220181b2b709.
- The CircleCI configuration runs backend compileall + pytest (including Playwright Chromium installation) and the existing Node frontend test suite as separate jobs. The file was fetched back from GitHub and its content/branch verified.
- This is configuration-only verification. No CircleCI organization/project is connected and no CircleCI pipeline has run yet. Do not mark tests green.
- CircleCI is the preferred independent CI fallback because its Free plan currently advertises $0/month, no credit card required, and 6,000 build minutes/month; usage and seat limits must still be monitored.
- HUMAN ACTION REQUIRED: open https://circleci.com/signup/ and sign up using the GitHub-compatible flow; create/select an organization; authorize access only to sharma456ug/Odd-Analyst-V12.2; add the existing project using the checked-in .circleci/config.yml; then trigger a pipeline for v12.4-market-intelligence-foundation. No provider secrets are currently required by these offline/unit CI jobs.
- GitLab CI for an external GitHub repository is not the preferred fallback because the documented external-repository integration is Premium/Ultimate tier. A self-hosted GitHub Actions runner is not a workaround for an account-level Actions disablement because GitHub still controls orchestration/dispatch. CircleCI is independent of that orchestration restriction.
- GitHub Support remains the separate path to restore the native GitHub Actions workflow.
- Latest feature branch commit after fallback CI config: 9210e91167b215cb49b8c8ee7db3220181b2b709.

## CircleCI first-run diagnosis (2026-12-11)
- CircleCI project is connected and first pipeline executed on `main` at commit `660725ff53237d59eadc17fee80492b1e27d0a06`.
- `frontend-tests` passed. `backend-tests` failed during dependency installation, before compileall, Chromium setup, or pytest. The user-provided job view shows only the install command excerpt and exit code 1; exact pip error text is not visible yet.
- GitHub branch API confirms `v12.4-market-intelligence-foundation` exists at `ef79efed5378c00097386e4b4ec2cc647bdb403d`. The branch contains `backend/requirements.txt` and `backend/requirements-browser.txt`; `main` does not contain `backend/requirements.txt`. This explains why the first main-branch run cannot validate the backend.
- CircleCI Trigger Pipeline branch selectors currently expose only `main` to the user. Do not run another main-branch backend test as a substitute. The feature branch must become visible to CircleCI via repository branch discovery / a push webhook or project source integration refresh before the feature-branch pipeline can be triggered.
- CI gate remains NOT PASSED. Do not infer a pip/package defect until the feature branch runs and full dependency-install logs are available.
