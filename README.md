# Sniper Engine V12.2 Ultra

The original single-file browser interface is preserved in `index.html`. V12.3 backend work is isolated on `v12.3-autopilot-foundation`; the default `main` branch has not been changed.

## Project status

- **Original frontend:** preserved; the V12.2 `index.html` blob is unchanged.
- **Backend foundation:** FastAPI API, bearer-token authentication, Turso/SQLite adapter, bounded fixture storage, authenticated fixture/summary endpoints and idempotent job ledger.
- **Fixture worker:** hourly GitHub Actions workflow using football-data.org v4; it is idle while Autopilot is OFF and makes at most one provider request per run.
- **Local verification:** 15 tests passed against the committed backend source.
- **CI:** GitHub Actions run not yet recorded; CI is not considered verified.
- **Autopilot:** OFF by default. Enabling is rejected until a worker is deployed and verified.
- **External credentials and Turso:** not provisioned or live-tested.
- **Production deployment and frontend integration:** not complete.
- **Real-money bet placement:** intentionally not implemented.

See [backend/README.md](backend/README.md) for setup, secrets, worker schedule, endpoints and deployment boundaries. Do not treat a branch, workflow file or deployment manifest as proof of a live production service.
