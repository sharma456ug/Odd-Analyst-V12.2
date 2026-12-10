# Dedicated Playwright market worker

`backend/app/market_worker.py` provides the isolated collection lifecycle. It is separate from FastAPI request handlers and only runs when all gates pass:

1. `bookmaker_settings.markets_enabled` is true.
2. The adapter provider ID exactly matches `active_provider_id`.
3. The bookmaker profile exists and is enabled.
4. A matching row exists in `bookmaker_adapter_registry` with `access_review_status='verified'` and `enabled=1`.
5. Server-side environment approval `BOOKMAKER_<PROVIDER>_ACCESS_APPROVED=true` is present.
6. `BOOKMAKER_<PROVIDER>_ALLOWED_HOSTS` exactly matches the adapter allowlist and contains the registered HTTPS host.
7. All start URLs pass validation before the browser is launched.

Each cycle is bounded by the adapter page budget and a hard maximum of 250 observations. The worker validates the entire batch before writing any rows, stores snapshots through the existing idempotent bounded store, and records success/failure in `job_ledger`. A provider-interval idempotency key prevents repeat successful scans in the same configured interval.

Provider adapters implement `MarketProviderAdapter` with `config`, `start_urls`, and an async `extract_observations(page)` method. The shared worker has no provider selectors, login workflow, credentials, or provider-specific scraping logic. Browser session requests remain HTTPS GET-only and host-allowlisted.

The registry schema and read-only status endpoint are implemented. There is deliberately no public API to self-approve an adapter: review status must be provisioned through a controlled administrative release process. The environment loader reads only non-secret runtime settings; credentials, if a future approved adapter needs them, must remain server-side and must never be passed into page JavaScript. The worker is not scheduled or activated by this change. BetPawa remains explicitly blocked pending written authorization. No betting actions are performed.

Run the worker lifecycle tests with the backend test suite. Tests use a fake browser session and do not contact any bookmaker.

## Runtime configuration

For provider ID `licensed_bookmaker`, configure these values only in the worker's server-side secret/environment store:

- `BOOKMAKER_LICENSED_BOOKMAKER_ACCESS_APPROVED=true`
- `BOOKMAKER_LICENSED_BOOKMAKER_ALLOWED_HOSTS=odds.example,api.odds.example`
- Optional credentials, only if the approved provider adapter requires an authorized login flow: `BOOKMAKER_LICENSED_BOOKMAKER_USERNAME` and `BOOKMAKER_LICENSED_BOOKMAKER_PASSWORD`.
- `PLAYWRIGHT_HEADLESS=true`, `PLAYWRIGHT_TIMEOUT_MS=15000`, `PLAYWRIGHT_MAX_PAGES=10`.

The adapter registry row must be inserted by a controlled release operation after a documented access review. No public route accepts an access approval or credential value. The API status endpoint reports presence flags only.


## In-process adapter registry

`backend/app/provider_registry.py` provides an explicit in-process allowlist. Trusted worker startup code must import a reviewed adapter and call `register_provider_adapter(adapter, adapter_version=..., mapping_version=...)`. The worker then requires:

- The exact adapter instance is registered for the selected provider.
- Its adapter and mapping versions exactly match the persistent reviewed registry row.
- The persistent row is verified and enabled.
- Server-side access approval and the exact host allowlist match.

There is no dynamic module import, user-supplied Python, API-based adapter registration, or fallback to another bookmaker. No adapter is registered by default, so the worker remains inert until a reviewed adapter is shipped in a controlled release. BetPawa registration is rejected by the in-process registry as well as the browser guard.
