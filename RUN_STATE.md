# Sniper Engine V12.4 — Run State

Last updated: 2026-12-11  
Branch: `v12.4-market-intelligence-foundation`  
Starting HEAD: `6711d654700fe4532bbd80223cbf9eb37356bcf9`

## Operating safety
- Production worker remains disabled by default.
- No real-money betting, bet placement, or bookmaker website automation.
- No OddsRelay trial or trial-triggering request.
- PR #2 (application) and PR #3 (CI bootstrap) are preserved; neither is merged by this run.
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
- [ ] Worker failures create incidents linked to job and attempt.
- [ ] Exhausted retries create incidents.
- [ ] Stale lease recovery creates incidents.
- [ ] Idempotency key deduplicates incidents.
- [ ] Successful recovery resolves/reconciles incidents.
- [ ] Authenticated/filterable/ordered/limited incidents API.
- [ ] Command Centre incidents panel.
- [ ] Existing Playwright suite preserved and verified.
- [ ] Worker/API/dashboard integration verification.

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

## Failed gates
- None recorded yet; baseline test execution has not been performed.

## HUMAN-ACTION REQUIRED
- Turso account/database credentials for live Turso verification.
- football-data.org token for live provider verification.
- OddsRelay commercial/personal-use determination, plan confirmation, explicit trial approval, and key configuration. Trial is intentionally not started.
- Backend hosting account/environment secrets and domain/origin configuration if not already provisioned.
- GitHub Actions secret configuration where required.

## Decisions and rationale
- Continue on the existing feature branch to preserve PR #2 and PR #3.
- Use recorded fixtures and deterministic test doubles only in tests; production provider selection must fail closed rather than silently selecting a stub.
- Keep worker disabled for initial deployment and all live tests until a controlled run is explicitly configured.
- Do not merge or deploy as a side effect of this engineering run.
