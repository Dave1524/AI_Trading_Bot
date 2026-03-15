"""Hyperliquid asset metadata bootstrap.

Call ``load_meta(api_base)`` once at startup (and on WS reconnect) to retrieve
asset IDs, lot sizes, and decimal precision from Hyperliquid's /info endpoint.
Never call this in a hot loop — see HL PLAN §8.2 for rate-limit guidance.
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

_DEFAULT_TICK_SIZE = 0.01   # price step — fallback when allMids unavailable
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


def _infer_tick_size(mid_price: float) -> float:
    """Infer minimum price tick from mid price magnitude.

    BTC ~$50k → tick 0.1; ETH ~$3k → tick 0.01; small-cap → 0.001.
    """
    if mid_price >= 10_000:
        return 0.1
    elif mid_price >= 100:
        return 0.01
    else:
        return 0.001


def _fetch_all_mids(api_base: str) -> dict[str, float]:
    """Fetch allMids (mid prices keyed by symbol) from Hyperliquid info API.

    Returns an empty dict on any failure so callers can fall back to defaults.
    """
    try:
        resp = requests.post(api_base, json={"type": "allMids"}, timeout=10)
        resp.raise_for_status()
        raw: dict[str, str] = resp.json()
        return {symbol: float(px) for symbol, px in raw.items()}
    except Exception:
        return {}


def load_meta(api_base: str) -> HLMeta:
    """Fetch and parse Hyperliquid asset metadata.

    POST ``api_base`` with ``{"type": "meta"}``, parse ``universe[]``, then
    fetch ``allMids`` to infer per-asset tick sizes.  Returns an :class:`HLMeta`
    containing one :class:`AssetConfig` per asset.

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

    mid_prices = _fetch_all_mids(api_base)

    registry: dict[str, AssetConfig] = {}
    for idx, asset in enumerate(data["universe"]):
        symbol: str = asset["name"]
        sz_decimals: int = int(asset["szDecimals"])
        mid = mid_prices.get(symbol)
        tick = _infer_tick_size(mid) if mid is not None else _DEFAULT_TICK_SIZE
        registry[symbol] = AssetConfig(
            symbol=symbol,
            asset_id=idx,
            tick_size=tick,
            lot_size=10 ** -sz_decimals,
            decimals=sz_decimals,
            min_notional=_DEFAULT_MIN_NOTIONAL,
        )

    return HLMeta(registry)
