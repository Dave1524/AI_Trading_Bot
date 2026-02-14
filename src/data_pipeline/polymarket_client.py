"""Polymarket Gamma API client for odds and liquidity data."""

import json
import logging
import time
from dataclasses import dataclass

import requests

logger = logging.getLogger("polyscalper.data_pipeline.polymarket")


@dataclass
class MarketOddsData:
    """Structured market odds and liquidity for Redis write."""

    market_id: str
    best_bid: float
    best_ask: float
    mid: float
    available_liquidity_usd: float
    mid_price: float
    imbalance: float
    timestamp: float


def _parse_outcome_prices(outcome_prices: str | None) -> tuple[float, float]:
    """Parse outcomePrices string (e.g. '0.65,0.35' or '["0.65","0.35"]') to (yes, no)."""
    if not outcome_prices:
        return 0.5, 0.5
    try:
        if outcome_prices.startswith("["):
            arr = json.loads(outcome_prices)
            if len(arr) >= 2:
                return float(arr[0]), float(arr[1])
            if len(arr) == 1:
                return float(arr[0]), 1.0 - float(arr[0])
        else:
            parts = outcome_prices.split(",")
            if len(parts) >= 2:
                return float(parts[0]), float(parts[1])
            if len(parts) == 1:
                v = float(parts[0])
                return v, 1.0 - v
    except (ValueError, json.JSONDecodeError) as e:
        logger.warning("Failed to parse outcomePrices %r: %s", outcome_prices, e)
    return 0.5, 0.5


def _liquidity_from_market(m: dict) -> float:
    """Extract liquidity in USD from market. Prefer liquidityNum, then liquidityClob."""
    num = m.get("liquidityNum")
    if num is not None:
        return float(num)
    clob = m.get("liquidityClob")
    if clob is not None:
        return float(clob)
    liq = m.get("liquidity")
    if liq is not None:
        try:
            return float(liq)
        except (ValueError, TypeError):
            pass
    return 0.0


class PolymarketClient:
    """Client for Polymarket Gamma API with retry and exponential backoff."""

    def __init__(
        self,
        base_url: str = "https://gamma-api.polymarket.com",
        timeout_sec: float = 10.0,
        max_retries: int = 3,
        backoff_base: float = 1.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries
        self.backoff_base = backoff_base

    def _request(self, path: str, params: dict | None = None) -> dict | list:
        """Perform HTTP GET with retry and exponential backoff."""
        url = f"{self.base_url}{path}"
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                r = requests.get(url, params=params or {}, timeout=self.timeout_sec)
                r.raise_for_status()
                return r.json()
            except (requests.RequestException, requests.Timeout) as e:
                last_error = e
                if attempt < self.max_retries - 1:
                    delay = self.backoff_base * (2**attempt)
                    logger.warning(
                        "Polymarket request failed (attempt %d/%d): %s. Retrying in %.1fs",
                        attempt + 1,
                        self.max_retries,
                        e,
                        delay,
                    )
                    time.sleep(delay)
        raise last_error  # type: ignore[misc]

    def fetch_active_markets(self, limit: int = 100, market_ids: list[str] | None = None) -> list[MarketOddsData]:
        """Fetch active markets and return structured odds/liquidity data.

        If market_ids is provided and non-empty, fetch those specific markets by condition_id.
        Otherwise fetch active events and extract markets.
        """
        if market_ids:
            return self._fetch_markets_by_ids(market_ids)

        events = self._request(
            "/events",
            params={
                "closed": "false",
                "limit": limit,
                "order": "id",
                "ascending": "false",
            },
        )
        if not isinstance(events, list):
            return []

        result: list[MarketOddsData] = []
        seen: set[str] = set()
        for event in events:
            markets = event.get("markets") or []
            for m in markets:
                data = self._market_to_odds(m)
                if data and data.market_id not in seen:
                    seen.add(data.market_id)
                    result.append(data)
        return result

    def _fetch_markets_by_ids(self, condition_ids: list[str]) -> list[MarketOddsData]:
        """Fetch markets by condition_id list."""
        markets = self._request("/markets", params={"condition_ids": condition_ids})
        if not isinstance(markets, list):
            return []
        return [d for m in markets if (d := self._market_to_odds(m))]

    def _market_to_odds(self, m: dict) -> MarketOddsData | None:
        """Convert Gamma API market dict to MarketOddsData."""
        market_id = m.get("conditionId") or m.get("id")
        if not market_id:
            return None

        best_bid = m.get("bestBid")
        best_ask = m.get("bestAsk")
        if best_bid is not None and best_ask is not None:
            bid = float(best_bid)
            ask = float(best_ask)
            mid = (bid + ask) / 2.0 if (bid + ask) > 0 else 0.5
        else:
            yes_price, no_price = _parse_outcome_prices(m.get("outcomePrices"))
            mid = yes_price
            spread = 0.01
            bid = max(0.01, mid - spread / 2)
            ask = min(0.99, mid + spread / 2)

        liquidity_usd = _liquidity_from_market(m)
        imbalance = 0.5
        outcome_prices = m.get("outcomePrices")
        if outcome_prices:
            yes_p, _ = _parse_outcome_prices(outcome_prices)
            imbalance = yes_p

        return MarketOddsData(
            market_id=str(market_id),
            best_bid=bid,
            best_ask=ask,
            mid=mid,
            available_liquidity_usd=liquidity_usd,
            mid_price=mid,
            imbalance=imbalance,
            timestamp=time.time(),
        )
