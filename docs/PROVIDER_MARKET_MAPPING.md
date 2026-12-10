# Provider market mapping contract

## Purpose

`backend/app/provider_market_mapping.py` maps exact provider-native market and selection labels into canonical engine keys. It is intentionally conservative: unknown labels are rejected, never fuzzy-matched.

## Rules

- Mapping version is returned with every normalized observation and persisted in each snapshot, then exposed in price comparisons and history so historical interpretation remains reproducible.
- 1X2, BTTS and double-chance selections are validated against their market type.
- Totals require an explicit numeric line. The exact line is encoded in the persisted market key (for example `over_under_2_5`), so Over 2.5 must never be compared with Over 3.5 using the current snapshot schema.
- A provider adapter must retain the original market and selection labels alongside canonical keys and source provenance.
- Settlement variants (for example regular time versus extra time, Asian versus European handicap, or different void/push rules) require separate canonical market definitions before comparison.
- Unknown or ambiguous labels fail closed. Do not infer a market from partial text.

## Playwright adapter boundary

Playwright remains the planned browser automation technology for provider adapters where automated access is permitted. The shared adapter contract should expose bounded navigation, explicit timeouts, read-only extraction, normalized observations, and redacted audit events. Provider-specific login and extraction code must be separately reviewed and enabled only for sources whose terms/licence authorize the exact use. This mapping module performs no browser or network activity.

## Current scope

The ingestion endpoint accepts `provider_market_name`, `provider_selection_name`, and (for totals) `market_line`; it applies this mapping before persistence. The mapping module supports exact common labels for 1X2, totals, BTTS and double chance. It does not yet support handicaps, correct score, player props, alternate settlement periods, or provider-specific aliases not listed in the mapping table. Add aliases only with fixtures and settlement semantics documented and tested.
