"""Hyperliquid asset metadata bootstrap.

Call ``load_meta(api_base)`` once at startup (and on WS reconnect) to retrieve
asset IDs, lot sizes, and decimal precision from Hyperliquid's /info endpoint.
Never call this in a hot loop — see HL PLAN §8.2 for rate-limit guidance.
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

_DEFAULT_TICK_SIZE = 0.01   # price step — not provided by /info meta
_DEFAULT_MIN_NOTIONAL = 10.0  # USD minimum order value


@dataclass
class AssetConfig:
    symbol: str
    asset_id: int       # 0-based index in universe array
    tick_size: float    # price step (default 0.01; future PRs may update)
    lot_size: float     # min size step = 10 ** -szDecimals
    decimals: int       # szDecimals from API
    min_notional: float  # USD minimum notional (default 10.0)


class HLMeta:
    """Registry of asset configs keyed by symbol."""

    def __init__(self, registry: dict[str, AssetConfig]) -> None:
        self._registry = registry

    def get(self, symbol: str) -> AssetConfig:
        """Return AssetConfig for ``symbol``. Raises ``KeyError`` if unknown."""
        return self._registry[symbol]

    def all_symbols(self) -> list[str]:
        """Sorted list of all known symbols."""
        return sorted(self._registry.keys())


def load_meta(api_base: str) -> HLMeta:
    """Fetch and parse Hyperliquid asset metadata.

    POST ``api_base`` with ``{"type": "meta"}``, parse ``universe[]``, and
    return an :class:`HLMeta` containing one :class:`AssetConfig` per asset.

    Raises:
        RuntimeError: if the HTTP request fails or the response is malformed.
    """
    try:
        response = requests.post(
            api_base,
            json={"type": "meta"},
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Failed to load Hyperliquid meta from {api_base}: {exc}"
        ) from exc

    if "universe" not in data:
        raise RuntimeError(
            f"Malformed /info meta response from {api_base}: missing 'universe' key"
        )

    registry: dict[str, AssetConfig] = {}
    for idx, asset in enumerate(data["universe"]):
        symbol: str = asset["name"]
        sz_decimals: int = int(asset["szDecimals"])
        registry[symbol] = AssetConfig(
            symbol=symbol,
            asset_id=idx,
            tick_size=_DEFAULT_TICK_SIZE,
            lot_size=10 ** -sz_decimals,
            decimals=sz_decimals,
            min_notional=_DEFAULT_MIN_NOTIONAL,
        )

    return HLMeta(registry)
