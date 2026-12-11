# BetPawa market intelligence integration (V12.4)

## Purpose

Add a read-only bookmaker market observation layer to Sniper Engine. This is a data-ingestion component, not a wagering bot. It does not place bets, create slips, submit stake values, or interact with cashier/deposit/withdrawal flows.

## Provider access and credentials

BetPawa Uganda is not an approved automated source for this project under its currently published terms. Do not configure or store `BETPAWA_USERNAME`, `BETPAWA_PASSWORD`, cookies, PINs, OTPs, or browser session state for an automated collector.

The current official terms prohibit automated scripts and bots (clause 6.4.2), limit website use to personal purposes (clause 6.4.14), and prohibit using website content to develop, train, fine-tune, or validate AI systems and similar technologies (clause 13.2). The terms also state a minimum account age of 25 (clause 4.1.1).

Official source: https://www.betpawa.ug/terms

BetPawa remains visible as a provider profile for reference and manual selection tracking, but its automated adapter status must remain `blocked_by_published_terms`. This restriction can change only after explicit written permission from BetPawa that covers the exact automated access and intended data use, followed by a fresh legal/technical review.

For other bookmakers, create a provider-specific adapter only after confirming a licence or written permission that expressly allows automated collection, storage, odds history, analytics, and model evaluation. Store any required credentials only as encrypted server-side secrets. Never put credentials in browser code, source files, commits, logs, screenshots, issue comments, or chat. Do not ask the user to paste credentials into ChatGPT.

## Browser and collection safety boundary

- Do not use Playwright, Selenium, hidden endpoints, scripted login, or browser automation against BetPawa under the current terms.
- For an approved alternative provider, use only its documented and contractually permitted interface.
- Read-only market collection only; no betslip, stake, submit, cashout, deposit, withdrawal, or account-changing interactions.
- Do not evade CAPTCHA, MFA, bot detection, rate limits, access controls, geo-controls, or paywalls.
- Stop on login challenges, access-denied pages, unexpected consent walls, or site errors.
- Use one bounded worker, explicit timeouts, conservative polling, request budgets, and bounded retries.
- Never persist passwords, cookies, storage-state files, or authorization headers in the repository or database. Redact credentials and personal account information from logs.
- If automated extraction is not permitted, use a licensed alternative provider or a lawful manual import workflow. Manual data must retain provenance and must not be treated as a live feed.

## Normalized ingestion contract

The browser adapter must convert each observed event and market into a provider-neutral record before persistence:

- provider, event_id, competition, kickoff_utc
- home_team, away_team, event_status
- market_key, market_name, selection_key, selection_name
- decimal_odds, observed_at_utc, source_url

Provider adapters may instead submit `provider_market_name`, `provider_selection_name`, and (for totals) `market_line`. The ingestion layer maps these exact labels through the versioned provider-market mapping table before persistence. Unknown labels are rejected. Total-goals lines are encoded into the stored key (for example `over_under_2_5`) so different lines cannot be compared as if they were the same market.
- source_event_updated_at (when available)

Validation:
- Require stable provider event and market/selection identifiers.
- Decimal odds must be finite and greater than 1.0.
- Reject malformed or suspended/closed selections from active-market calculations while retaining a status observation if the schema supports it.
- Preserve timestamped odds snapshots; never overwrite historical prices.
- Deduplicate repeated observations by provider/event/market/selection/observed timestamp.
- Keep bookmaker prices separate from model probabilities and from any de-vigged probabilities.
- Record source and freshness; mark stale data and exclude it from current comparisons.
- Do not manufacture missing markets or odds.

## Scanning and retention

The scanner should:
1. Read the event/market catalogue exposed through permitted pages.
2. Normalize all supported markets, not just 1X2.
3. Store bounded snapshots with unique keys and configurable retention.
4. Compare only the same event, market, selection, and compatible settlement rules.
5. Reconcile disappeared, suspended, postponed, and settled markets.
6. Feed verified snapshots into the existing prediction modules through a provider-neutral adapter.
7. Keep a full audit trail of scan start/end, page count, records seen/accepted/rejected, errors, and last successful scan.

No scan cadence is enabled by default. Set a conservative interval only after the website's access rules and observed rate limits are understood.

## Original prediction system integration

The original `index.html` is preserved and remains the source of truth for its existing engines. Integration must map its existing modules (de-vig, margin map, ghost pricer, lambda calibrator, strategy engine, memory/prediction tracking, and trackers) to normalized backend inputs rather than rewriting their formulas blindly.

For each prediction, preserve:
- model/module name and version
- source fixture and market identifiers
- bookmaker odds snapshot ID and timestamp
- raw model probabilities
- de-vig method and fair probabilities (where applicable)
- market margin/overround
- edge/value calculation and assumptions
- confidence/sample-size and data-freshness warnings
- final decision state, including an explicit NO BET outcome
- later result, settlement rule, and grading record

No module is considered integrated until its inputs and outputs are covered by tests and a reproducible comparison against the original UI.

## Dashboard requirements

The Command Centre should expose:
- live fixture and market catalogue, with source and last-updated time
- market coverage by competition and market type
- odds movement charts and timestamped snapshots
- bookmaker overround/margin distribution
- model probability vs market-implied probability
- edge distribution, with stale/invalid data excluded
- module health and last execution per prediction engine
- prediction counts, pending/graded counts, Brier score and log loss
- calibration/reliability plots only when sample thresholds are met
- scan history, errors, retry counts, and data-source health
- database usage, retention, and capacity warnings
- explicit read-only bookmaker connector status

All charts must be backed by persisted records and real API responses. Do not display fabricated sample values as live data.

## Current implementation status

This document specifies the integration contract. BetPawa automated access is blocked by its published terms; no BetPawa browser adapter will be built or tested unless explicit written permission is obtained. A replacement provider requires documented permission/licence, adapter tests, and real extraction verification. No live bookmaker scanner is working. Production deployment remains disabled.


## Multi-bookmaker Settings (V12.4)

The Settings layer is provider-neutral. It stores a selected provider profile independently of the prediction models. A profile contains a provider key, display label and HTTPS base URL. Switching the selected profile does not alter historical observations; each observation must retain its own provider ID so price comparisons remain bookmaker-specific.

Authenticated API routes:
- `GET /api/v1/bookmakers`: selected provider, registered profiles, scan interval and secret-presence flags (never secret values).
- `PATCH /api/v1/bookmakers`: select a registered provider and set the bounded scan interval. Market collection cannot be enabled before adapter verification.
- `POST /api/v1/bookmakers`: register a provider profile. Registration does not imply that an adapter exists or that the site permits automated collection.

The settings panel is provided as `frontend/bookmaker-settings.js`. The host must supply its authenticated `apiFetch` function; the panel does not collect credentials or store API tokens.

BetPawa credential variables are intentionally not listed as deployable settings. The API returns no BetPawa secret-presence flags, and the Settings UI explicitly marks its adapter `blocked_by_published_terms` with access status `automated_access_prohibited`. The BetPawa profile remains available for provider tracking only; it cannot be used by an automated collector.

For a different bookmaker whose licence/permission has been confirmed, the reserved server-side naming convention is `BOOKMAKER_<PROVIDER_KEY>_USERNAME`, `BOOKMAKER_<PROVIDER_KEY>_PASSWORD`, and `BOOKMAKER_<PROVIDER_KEY>_BASE_URL`, where the provider key is uppercased and non-alphanumeric characters become underscores. Only configure credentials when the provider requires them and explicitly permits the intended automation.

Current limitation: profile switching and settings APIs are implemented, but no bookmaker adapter is implemented or verified. BetPawa reports `adapter_status=blocked_by_published_terms`; other profiles report `not_implemented`; `scanning_active=false`; `markets_enabled` defaults to false and cannot be switched on. Provider registration does not initiate network requests. GitHub Actions has not reported a run for the latest commits, so the committed test suites remain unverified.


## Market snapshot persistence and comparison APIs

V12.4 now includes a provider-tagged, append-only market snapshot table. Each record retains provider ID, provider event ID, canonical event identity, competition, kickoff, teams, canonical market/selection keys, decimal odds, selection status, observation timestamp and source URL.

- `POST /api/v1/markets/observations`: authenticated ingestion endpoint; accepts one provider and 1–250 normalized observations per request. The provider must already be registered and enabled. All observations are normalized before the batch is written.
- `GET /api/v1/markets/compare?limit=100`: compares the newest quote per provider for matching canonical event/market/selection keys. Suspended, closed and settled selections are not used to calculate the best active price.
- `GET /api/v1/markets/history?provider_id=...&event_id=...&market_key=...&selection_key=...&limit=100`: returns chronological quote history for one provider-specific selection, bounded to 500 rows.

Storage is capped by `SNIPER_MAX_MARKET_SNAPSHOTS` (default 100,000; hard maximum 100,000). Oldest rows are pruned when the cap is exceeded. Ingestion is idempotent on provider, provider event ID, canonical market key, selection key and observation timestamp. Repeated observations do not create duplicate rows.

Cross-bookmaker event matching currently requires exact normalized competition, kickoff, home/away team names and canonical market/selection keys. Provider adapters must map aliases into those canonical values. No fuzzy matching is performed, so ambiguous fixtures are not silently merged. Market prices are stored as decimal odds; the ingest layer does not infer model probabilities.

Dashboard modules:
- `frontend/market-intelligence.js` renders provider price comparisons and per-provider movement charts using the authenticated API host supplied by the application.
- `frontend/market-intelligence.css` provides responsive panel styling.
- `frontend/bookmaker-settings.js` displays provider selection, source-access policy, and permitted alternative-provider secret-presence status.

These are standalone frontend modules and have not yet been mounted into the original 216 KB `index.html`. No live bookmaker data has been collected. The comparison panel will remain empty until an authorized provider adapter sends real observations.


## Shared model-to-market integration (V12.4)

The authenticated fixture intelligence endpoint now joins the historical expected-goals estimator, Dixon–Coles 1X2 output and bookmaker observations:

- `GET /api/v1/fixtures/{match_id}/intelligence?freshness_minutes=15`
- Requires an upcoming/non-finished fixture and sufficient historical samples.
- Uses only complete home/draw/away quotes from one provider.
- Excludes stale quotes and any provider with a suspended/closed selection.
- Calculates raw implied probabilities, bookmaker overround, proportional de-vigged probabilities and model-minus-market probability deltas.
- Does not generate a stake, submit a bet, or automate a wager. The response policy remains analysis-only.

For event alignment, a provider adapter must use the same canonical competition identifier, UTC kickoff representation and normalized home/away team labels as the football fixture feed. Do not use display labels that differ from the canonical competition code. Team/competition alias maps belong in the provider adapter and must be explicit and tested; no fuzzy event matching is performed.

## Shared Command Centre composition

`frontend/sniper-command-centre.js` composes the bookmaker settings panel, market comparison panel, fixture intelligence view, API status, database/fixture summary and prediction performance into one UI. It receives one authenticated `apiFetch` function and passes it to the child modules. It never stores or accepts the API bearer token.

`frontend/sniper-command-centre.css` provides the responsive layout. This composition is still a standalone ES module. It has not been mounted into the original `index.html`, because a same-origin secure session/BFF bridge is not yet implemented. The original UI remains unchanged.

The market-alignment service has focused tests for complete fresh markets, de-vig normalization, incomplete markets, stale quotes and suspended selections. These tests are committed but have not yet been executed by CI; do not treat them as passing until a workflow result or local test output confirms that.


## Legacy V12.2 engine interoperability boundary

The original `index.html` remains byte-for-byte unchanged. Its existing game records use the local shape `{id, home, away, league, start, odds, openOdds}`; the legacy prediction engine consumes bookmaker inputs such as 1X2 and Over 2.5 through its own de-vig, Ghost Pricer, Lambda Calibrator, Margin Map, strategy tournament, ICB and prediction-memory modules.

The backend fixture feed does not contain bookmaker prices. Therefore:
- Never create a legacy game with fabricated odds or placeholder prices.
- A future adapter may create/update a legacy game only when a stable backend fixture ID is retained and the required market prices are present and fresh.
- Map canonical 1X2 and supported total-goals selections into the legacy `odds` object only after market/settlement semantics are explicitly matched.
- Preserve backend fixture ID, provider event ID, quote snapshot IDs, observed timestamps and model version alongside the legacy game record.
- Do not overwrite legacy model probabilities or local prediction history with backend values. Run both engines against the same verified inputs, compare outputs, and record versioned differences first.
- Keep legacy localStorage history and backend prediction/grade records separate until an idempotent reconciliation design and backup/rollback tests exist.

The shared Command Centre currently exposes the backend pipeline beside the provider and market panels. It does not yet call the legacy engine's lexical state or ICB bus. That final adapter is deliberately blocked on the secure same-origin session/BFF bridge and a reproducible compatibility test. This avoids corrupting the user's existing strategy, tracker, bankroll and learning history.


## Legacy candidate compatibility preview (V12.4)

A read-only backend projection is now available at:

- `GET /api/v1/fixtures/{match_id}/legacy-candidate?freshness_minutes=15`

It returns a legacy-shaped candidate only when one and the same provider has all four required, active, valid, fresh selections:

- `1x2:home` → `odds.home`
- `1x2:draw` → `odds.draw`
- `1x2:away` → `odds.away`
- `over_under_2_5:over` → `odds.o25`

Quotes from different bookmakers are never combined. Missing, stale, future-dated, suspended, closed or invalid selections block the candidate. Fixture kickoff is normalized to UTC before exact event-key matching. The result includes backend fixture ID, provider ID, provider event IDs, timestamps and source URLs for every required selection.

This endpoint is preview-only. It does not insert a game into the browser's `games` array, alter `localStorage`, call `getPred()`, create prediction-memory entries, update trackers, or change bankroll/strategy state. The legacy UI remains untouched until the secure host bridge, explicit user review, compatibility checks and rollback behavior are implemented and tested.

The canonical market keys above are an adapter contract, not a claim that BetPawa or any other live provider has been inspected or verified to expose those exact identifiers. Provider-specific mapping must be explicit and tested before collection is enabled.


### Selected-provider isolation for legacy previews

The legacy candidate preview reads the active provider from `bookmaker_settings` and evaluates that provider only. It does not silently substitute another bookmaker when the selected provider has missing, stale, suspended or invalid required quotes. This preserves the user's explicit bookmaker selection and prevents accidental mixing of price policies or settlement conventions. Switching providers changes the source used for future previews; historical snapshots remain tagged to their original provider.
