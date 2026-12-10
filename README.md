# Sniper Engine V12.2 Ultra

The original single-file browser interface is preserved in `index.html`. V12.3 backend work is being developed on the separate `v12.3-autopilot-foundation` branch; it does not replace the existing interface or silently change the default branch.

## Project status

- **Original frontend:** preserved; no changes to `index.html` in this development branch.
- **Backend foundation:** FastAPI service, authenticated control-plane endpoints, bounded SQLite ledger, safe settings defaults and CI workflow added under `backend/`.
- **Autopilot:** OFF by default. Enabling is rejected until a separate worker is deployed.
- **External data feeds, Turso, browser automation and model validation:** not yet implemented or verified.
- **Real-money bet placement:** intentionally not implemented.
- **Production deployment:** not complete.

See [backend/README.md](backend/README.md) for local setup, API and deployment boundaries. Do not treat the presence of a branch or deployment manifest as proof of a live production service.
