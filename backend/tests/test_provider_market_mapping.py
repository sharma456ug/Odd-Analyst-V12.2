import pytest

from app.provider_market_mapping import MarketMappingError, map_provider_market


def test_maps_common_1x2_labels_exactly():
    mapped = map_provider_market("Full Time Result", "Home")
    assert mapped == {
        "market_key": "1x2",
        "selection_key": "home",
        "line": None,
        "mapping_version": "1",
    }


def test_maps_btts():
    mapped = map_provider_market("Both Teams to Score", "Yes")
    assert mapped["market_key"] == "btts"
    assert mapped["selection_key"] == "yes"


def test_totals_require_and_preserve_exact_line():
    mapped = map_provider_market("Over/Under", "Over", line=2.5)
    assert mapped["market_key"] == "over_under_2_5"
    assert mapped["selection_key"] == "over"
    assert mapped["line"] == "2.5"
    with pytest.raises(MarketMappingError):
        map_provider_market("Total Goals", "Over")


def test_rejects_unknown_or_incompatible_labels_without_guessing():
    with pytest.raises(MarketMappingError):
        map_provider_market("Winner - including overtime", "Home")
    with pytest.raises(MarketMappingError):
        map_provider_market("Full Time Result", "Yes")
    with pytest.raises(MarketMappingError):
        map_provider_market("Both Teams to Score", "Over")


def test_double_chance_maps_explicit_selection():
    mapped = map_provider_market("Double Chance", "1X")
    assert mapped["market_key"] == "double_chance"
    assert mapped["selection_key"] == "home_or_draw"


def test_rejects_line_on_non_total_market():
    with pytest.raises(MarketMappingError):
        map_provider_market("Full Time Result", "Home", line=2.5)


@pytest.mark.parametrize("line", [True, float("nan"), float("inf"), -0.5, 31])
def test_rejects_invalid_total_lines(line):
    with pytest.raises(MarketMappingError):
        map_provider_market("Over/Under", "Over", line=line)
