import pytest

from app.market_ingest import MarketRecordError, normalize_market_observation


def sample(**overrides):
    value = {
        "event_id": "event-123",
        "competition": "UG Premier League",
        "kickoff_utc": "2026-12-11T15:00:00Z",
        "home_team": "Team A",
        "away_team": "Team B",
        "market_key": "1x2",
        "market_name": "Full Time Result",
        "selection_key": "home",
        "selection_name": "Team A",
        "decimal_odds": "2.15",
        "observed_at_utc": "2026-12-10T10:00:00Z",
        "source_url": "https://www.betpawa.ug/",
    }
    value.update(overrides)
    return value


def test_normalizes_market_snapshot_without_inventing_probability():
    item = normalize_market_observation(sample())
    assert item["provider"] == "betpawa_ug"
    assert item["decimal_odds"] == 2.15
    assert item["selection_status"] == "ACTIVE"
    assert "probability" not in item


@pytest.mark.parametrize("odds", [1, 0, -1, "NaN", "Infinity", 10001, True])
def test_rejects_invalid_decimal_odds(odds):
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(decimal_odds=odds))


def test_rejects_missing_timezone():
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(observed_at_utc="2026-12-10T10:00:00"))


def test_marks_unknown_status_as_unknown():
    item = normalize_market_observation(sample(selection_status="unexpected"))
    assert item["selection_status"] == "UNKNOWN"


def test_rejects_non_https_source_url():
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(source_url="http://example.com/market"))


def test_rejects_invalid_provider_identifier():
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(), provider="../bad")


@pytest.mark.parametrize("field,value", [
    ("home_team", "   "),
    ("market_key", ""),
    ("event_id", "x" * 129),
    ("selection_name", "y" * 121),
])
def test_rejects_blank_or_oversized_identity_fields(field, value):
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(**{field: value}))


def test_rejects_malformed_or_nonstandard_source_port():
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(source_url="https://example.com:bad/market"))
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(source_url="https://example.com:8443/market"))


def test_maps_provider_labels_during_ingestion_and_keeps_total_line():
    raw = sample(
        provider_market_name="Over/Under",
        provider_selection_name="Over",
        market_line=2.5,
    )
    item = normalize_market_observation(raw)
    assert item["market_key"] == "over_under_2_5"
    assert item["selection_key"] == "over"
    assert item["market_name"] == "Over/Under"
    assert item["mapping_version"] == "1"


def test_rejects_partial_or_unknown_provider_market_labels():
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(provider_market_name="Full Time Result"))
    with pytest.raises(MarketRecordError):
        normalize_market_observation(sample(
            provider_market_name="Unknown Market",
            provider_selection_name="Home",
        ))
