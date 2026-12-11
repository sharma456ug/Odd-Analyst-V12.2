# Sniper Engine V12.2 Ultra

The original single-file browser interface is preserved in `index.html`. V12.3 backend work is isolated on `v12.3-autopilot-foundation`; the default `main` branch has not been changed.

## Project status

- **Original frontend:** the V12.2 interface and prediction logic are preserved; `index.html` has only an additive V12.4 status panel. The FastAPI same-origin host injects the login-gated Command Centre at runtime without rewriting the legacy markup.
- **Backend foundation:** FastAPI API, bearer-token authentication, Turso/SQLite adapter, bounded fixture storage, authenticated fixture/summary endpoints and idempotent job ledger.
- **Fixture worker:** hourly GitHub Actions workflow using football-data.org v4; one provider request per run, no tight retry loop, and no collection while Autopilot is OFF.
- **Local verification:** the current V12.4 full suite has not been executed from a clean checkout; do not treat earlier partial test results as current verification.
- **GitHub Actions CI:** no run/status recorded for the current branch head. The CI bootstrap PR must be merged before the V12.4 pull-request workflow can run.
- **Vercel:** project linking is blocked because the connected Vercel team does not have admin/write access to this repository (`repo_no_access`).
- **Turso/provider credentials:** not provisioned or live-tested.
- **Autopilot:** OFF by default. Enabling is rejected until a worker is deployed and verified.
- **Production deployment and frontend integration:** not complete.
- **Real-money bet placement:** intentionally not implemented.

See [backend/README.md](backend/README.md) for setup, secrets, worker schedule, endpoints and deployment boundaries. Do not treat a branch, workflow file or deployment manifest as proof of a live production service.
