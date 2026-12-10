# Bookmaker data-source decision: BetPawa Uganda

Status: **automated BetPawa collection is blocked**. This is a compliance and account-safety gate, not a missing API key.

## Why Playwright must not log into or scrape BetPawa

The current BetPawa Uganda Terms (reviewed 10 December 2026) expressly prohibit:
- use of artificial intelligence, automated scripts, or bots (clause 6.4.2);
- use of the website for purposes other than personal use (clause 6.4.14);
- use of website content for development, training, fine-tuning, or validation of bots, AI systems, or similar technologies (clause 13.2).

The terms also state that users must be at least 25 years old (clause 4.1.1).

Official source: https://www.betpawa.ug/terms

Therefore Sniper Engine must not:
- use Playwright, Selenium, browser automation, hidden endpoints, or scripted login to collect BetPawa fixtures, markets, odds, or account data;
- store BetPawa passwords, PINs, OTPs, cookies, or session tokens;
- use BetPawa page content to train, tune, or validate prediction models;
- place bets, interact with a betslip, or automate account actions.

## Approved source strategy

1. Prefer a written commercial/technical permission from BetPawa that explicitly permits automated access and the intended analysis use. A generic user account does not grant this permission.
2. Otherwise use a licensed odds/fixtures provider whose contract expressly permits automated collection, storage, analytics, and model evaluation.
3. For development only, accept manually supplied files (CSV/JSON) or user-provided screenshots/data extracts where their use is lawful and permitted. Treat these as user-supplied snapshots, not a live feed. Record provenance, capture time, timezone, and source.
4. Keep football-data.org as a fixture/results source only within its own terms and plan limits; do not treat it as an odds/markets feed.

## Data contracts for the replacement bookmaker adapter

Normalize provider-approved data into:
- `events`: provider_event_id, sport, competition, home_team, away_team, start_time_utc, status, source, source_event_url (optional), fetched_at;
- `markets`: provider_market_id, event_id, market_type, period, line, settlement_rule, status, source, fetched_at;
- `selections`: provider_selection_id, market_id, selection_name, decimal_odds, availability, fetched_at;
- `source_snapshots`: source, source_reference, captured_at, payload_hash, parser_version, license_or_permission_reference.

Required protections:
- idempotent upserts with stable provider IDs;
- source-specific rate limits, request budgets, timeouts, and bounded retries;
- stale-odds detection and no use of suspended/closed markets;
- preserve timestamped odds history without unbounded growth;
- quarantine unknown market names instead of guessing;
- map teams and competitions explicitly; never join on display names alone;
- maintain an auditable source/provenance record;
- no automatic betting, betslip submission, or money movement.

## Prediction integration

Keep the original Sniper Engine prediction modules as the baseline. Before any integration:
- inventory the original functions and their inputs/outputs from the unchanged `index.html`;
- extract pure, deterministic calculations into tested modules without changing their formulas silently;
- add adapters that map normalized fixtures/markets to those modules;
- keep model probabilities separate from bookmaker implied probabilities;
- remove bookmaker margin before comparing prices, where the market structure permits a defensible de-vig calculation;
- calculate expected value only when market, line, settlement rules, and timestamp are comparable;
- expose missing inputs and uncertainty; allow the system to return NO BET;
- validate with chronological walk-forward tests and held-out data. Do not claim calibration or profitability without evidence.

Do not discard existing records or modules as part of this integration. Any retention or migration must be reviewed, bounded, reversible, and backed up.

## Dashboard requirements

The original UI remains the design baseline. Add data-backed panels for:
- source connection and permission status;
- fixture and market coverage by sport/competition;
- odds freshness and movement history;
- market/selection coverage and unmapped market counts;
- model probabilities versus de-vigged market probabilities;
- expected value, uncertainty, sample size, and NO BET reason;
- walk-forward Brier score, log loss, calibration diagnostics, and prediction grading;
- ingestion incidents, retries, rate-limit usage, database capacity, and audit history.

Every chart must show its data window, sample size, source, and last update. Empty or unverified data must display as unavailable, never as fabricated zeroes or live status.

## Deployment gate

This change is development-only. Do not deploy, merge to `main`, enable scheduled collection, or enable any betting execution until:
- an approved data source and documented permission/licence are confirmed;
- adapter contract and retention policy are reviewed;
- the original prediction modules are inventoried and regression-tested;
- all CI and end-to-end tests pass;
- source freshness, database limits, and incident recovery are verified.

Real-money execution remains disabled.
