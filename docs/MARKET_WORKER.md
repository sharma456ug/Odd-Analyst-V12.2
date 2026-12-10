# Dedicated Playwright market worker

`backend/app/market_worker.py` provides the isolated collection lifecycle. It is separate from FastAPI request handlers and only runs when all gates pass:

1. `bookmaker_settings.markets_enabled` is true.
2. The adapter provider ID exactly matches `active_provider_id`.
3. The bookmaker profile exists and is enabled.
4. The adapter declares access permission and supplies an exact HTTPS host allowlist.
5. All start URLs pass validation before the browser is launched.

Each cycle is bounded by the adapter page budget and a hard maximum of 250 observations. The worker validates the entire batch before writing any rows, stores snapshots through the existing idempotent bounded store, and records success/failure in `job_ledger`. A provider-interval idempotency key prevents repeat successful scans in the same configured interval.

Provider adapters implement `MarketProviderAdapter` with `config`, `start_urls`, and an async `extract_observations(page)` method. The shared worker has no provider selectors, login workflow, credentials, or provider-specific scraping logic. Browser session requests remain HTTPS GET-only and host-allowlisted.

The worker is not scheduled or activated by this change. No live provider adapter is configured, and the settings API still prevents enabling market collection until a verified adapter exists. BetPawa remains explicitly blocked pending written authorization. No betting actions are performed.

Run the worker lifecycle tests with the backend test suite. Tests use a fake browser session and do not contact any bookmaker.