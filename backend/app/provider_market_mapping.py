"""Exact, versioned provider-market mapping; deliberately no fuzzy matching."""
from __future__ import annotations

import math
import re
from typing import Any

MAPPING_VERSION = "1"

# Keys are normalized provider labels. Values are canonical engine keys.
# Keep this table conservative: unknown labels are rejected, never guessed.
_MARKETS = {
    "full time result": ("1x2", None),
    "match result": ("1x2", None),
    "1x2": ("1x2", None),
    "three way": ("1x2", None),
    "total goals": ("over_under", "goals"),
    "over under": ("over_under", "goals"),
    "over/under": ("over_under", "goals"),
    "both teams to score": ("btts", None),
    "btts": ("btts", None),
    "double chance": ("double_chance", None),
}

_SELECTIONS = {
    "home": "home",
    "1": "home",
    "home win": "home",
    "draw": "draw",
    "x": "draw",
    "away": "away",
    "2": "away",
    "away win": "away",
    "yes": "yes",
    "no": "no",
    "over": "over",
    "under": "under",
    "1x": "home_or_draw",
    "home or draw": "home_or_draw",
    "x2": "draw_or_away",
    "draw or away": "draw_or_away",
    "12": "home_or_away",
    "home or away": "home_or_away",
}


class MarketMappingError(ValueError):
    """Raised when a provider label cannot be mapped unambiguously."""


def _label(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MarketMappingError(f"{field} must be a non-empty string")
    value = re.sub(r"\s+", " ", value.strip().lower())
    if len(value) > 120:
        raise MarketMappingError(f"{field} is too long")
    return value


def map_provider_market(
    market_name: str,
    selection_name: str,
    *,
    line: str | int | float | None = None,
) -> dict[str, str | None]:
    """Map exact provider labels to canonical keys.

    Totals require an explicit numeric line (for example 2.5). The line is
    returned separately and must participate in comparison identity.
    """
    market_label = _label(market_name, "market_name")
    selection_label = _label(selection_name, "selection_name")
    market = _MARKETS.get(market_label)
    if market is None:
        raise MarketMappingError("unsupported or unmapped market label")

    market_key, _line_kind = market
    selection_key = _SELECTIONS.get(selection_label)
    if selection_key is None:
        raise MarketMappingError("unsupported or unmapped selection label")

    if market_key == "1x2" and selection_key not in {"home", "draw", "away"}:
        raise MarketMappingError("selection does not belong to 1X2")
    if market_key == "btts" and selection_key not in {"yes", "no"}:
        raise MarketMappingError("selection does not belong to BTTS")
    if market_key == "over_under":
        if selection_key not in {"over", "under"}:
            raise MarketMappingError("selection does not belong to totals")
        if line is None:
            raise MarketMappingError("total-goals market requires an explicit line")
        if isinstance(line, bool):
            raise MarketMappingError("total-goals line must be numeric")
        try:
            numeric_line = float(line)
        except (TypeError, ValueError) as exc:
            raise MarketMappingError("total-goals line must be numeric") from exc
        if not math.isfinite(numeric_line) or numeric_line < 0 or numeric_line > 30:
            raise MarketMappingError("total-goals line is outside supported bounds")
        line_value = f"{numeric_line:g}"
    else:
        if line is not None:
            raise MarketMappingError("line is not valid for this market")
        line_value = None

    if market_key == "double_chance" and selection_key not in {
        "home_or_draw", "draw_or_away", "home_or_away"
    }:
        raise MarketMappingError("selection does not belong to double chance")

    # Encode the exact total line into the persisted market key. The current
    # snapshot schema compares market_key directly, so this prevents line mixing.
    canonical_market_key = (
        f"over_under_{line_value.replace(chr(46), chr(95))}"
        if market_key == "over_under" else market_key
    )
    return {
        "market_key": canonical_market_key,
        "selection_key": selection_key,
        "line": line_value,
        "mapping_version": MAPPING_VERSION,
    }
