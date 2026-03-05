"""Polymarket Gamma API client for odds and liquidity data."""

import json
import logging
import time
from dataclasses import dataclass

import requests

from .asset_mapping import slug_to_asset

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
    resolution_time: float | None = None  # Epoch seconds when market resolves
    asset: str | None = None              # Derived asset symbol (btc, eth, sol)
    slug: str = ""                        # Market slug for frontend display
    end_date: str = ""                    # ISO end date string from Gamma API
    token_id: str | None = None            # PR F: CLOB token ID for YES outcome
    enable_order_book: bool = True         # Gamma: tradable on CLOB when True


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

    def fetch_current_live_markets(
        self,
        slug_prefixes: list[str],
        window_sec: int = 300,
    ) -> list[MarketOddsData]:
        """Fetch the current live 5-min window markets by slug.

        Gamma /events with closed=false returns future markets first; the current
        live window (e.g. 9:25-9:30 AM ET) is often excluded or buried. This method
        fetches by exact slug: {prefix}-{window_start_epoch} for the current and
        next window to ensure we have the live market.

        slug_prefixes: e.g. ["btc-updown-5m", "eth-updown-5m", "sol-updown-5m"]
        window_sec: 300 for 5-min windows
        """
        now = time.time()
        current_start = int(now // window_sec) * window_sec
        next_start = current_start + window_sec
        result: list[MarketOddsData] = []
        seen: set[str] = set()

        for prefix in slug_prefixes:
            prefix = prefix.strip().lower()
            if not prefix or "-updown-5m" not in prefix:
                continue
            for ts in (current_start, next_start):
                slug = f"{prefix}-{ts}"
                try:
                    events = self._request("/events", params={"slug": slug})
                    if not isinstance(events, list) or not events:
                        continue
                    for event in events:
                        event_slug = event.get("slug") or slug
                        for m in event.get("markets") or []:
                            data = self._market_to_odds(m)
                            if data:
                                if not data.slug:
                                    data.slug = event_slug
                                if data.market_id not in seen:
                                    seen.add(data.market_id)
                                    result.append(data)
                except Exception as e:
                    logger.debug(
                        "[Polymarket] fetch_current_live slug=%s failed: %s",
                        slug,
                        e,
                    )
        return result

    def fetch_active_markets(
        self,
        limit: int = 100,
        market_ids: list[str] | None = None,
        slug_contains: list[str] | None = None,
    ) -> list[MarketOddsData]:
        """Fetch active markets and return structured odds/liquidity data.

        If market_ids is provided and non-empty, fetch those specific markets by condition_id.
        Otherwise fetch active events and extract markets. When slug_contains is non-empty
        (and market_ids is empty), only include markets whose event slug, market slug, or
        question contains any of the strings (case-insensitive).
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

        needles = [s.lower() for s in (slug_contains or []) if s]
        result: list[MarketOddsData] = []
        seen: set[str] = set()
        for event in events:
            event_slug = (event.get("slug") or "").lower()
            markets = event.get("markets") or []
            for m in markets:
                if needles:
                    market_slug = (m.get("slug") or "").lower()
                    question = (m.get("question") or "").lower()
                    if not any(
                        n in event_slug or n in market_slug or n in question for n in needles
                    ):
                        continue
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

        # Parse resolution time from endDate or endDateIso (always as UTC for comparison with time.time())
        resolution_time = None
        end_date_raw = m.get("endDate") or m.get("endDateIso") or ""
        end_date_str = str(end_date_raw) if end_date_raw else ""
        if end_date_raw:
            try:
                from datetime import datetime, timezone
                if isinstance(end_date_raw, str):
                    if "T" in end_date_raw:
                        s = end_date_raw.strip()
                        # Gamma API may omit "Z"; treat as UTC so resolution_time matches time.time() (epoch)
                        if s.endswith("Z") or "+" in s or (s.count("-") >= 2 and s.rfind("-") > 10):
                            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                        else:
                            dt = datetime.fromisoformat(s + "+00:00")
                        resolution_time = dt.timestamp()
                    else:
                        resolution_time = float(end_date_raw)
                elif isinstance(end_date_raw, (int, float)):
                    resolution_time = float(end_date_raw)
            except (ValueError, TypeError):
                pass

        # Derive asset from slug/question
        market_slug = m.get("slug") or ""
        question = m.get("question") or ""
        asset = slug_to_asset(market_slug, question)

        # PR F: Extract YES token ID for CLOB (clobTokenIds[0] = YES)
        # Gamma API may return clobTokenIds as JSON string or list
        token_id = None
        clob_ids = m.get("clobTokenIds") or m.get("clob_token_ids")
        if isinstance(clob_ids, str):
            try:
                clob_ids = json.loads(clob_ids)
            except (json.JSONDecodeError, TypeError):
                clob_ids = None
        if isinstance(clob_ids, list) and len(clob_ids) >= 1:
            token_id = str(clob_ids[0])

        # Gamma: enableOrderBook indicates market is tradable on CLOB when True
        enable_order_book = m.get("enableOrderBook", True)
        if isinstance(enable_order_book, str):
            enable_order_book = enable_order_book.lower() in ("true", "1", "yes")
        else:
            enable_order_book = bool(enable_order_book)

        return MarketOddsData(
            market_id=str(market_id),
            best_bid=bid,
            best_ask=ask,
            mid=mid,
            available_liquidity_usd=liquidity_usd,
            mid_price=mid,
            imbalance=imbalance,
            timestamp=time.time(),
            resolution_time=resolution_time,
            asset=asset,
            slug=market_slug,
            end_date=end_date_str,
            token_id=token_id,
            enable_order_book=enable_order_book,
        )
