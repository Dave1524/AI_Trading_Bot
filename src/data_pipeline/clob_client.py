"""PR F: CLOB market-data client for odds (best bid/ask, midpoint).

Uses Polymarket CLOB API. Gamma remains metadata and fallback.
"""

import logging
import time
from dataclasses import dataclass

import requests

logger = logging.getLogger(__name__)


@dataclass
class ClobOdds:
    """Result of CLOB fetch: best_bid, best_ask, mid."""

    best_bid: float
    best_ask: float
    mid: float
    timestamp: float


def fetch_clob_odds(
    token_id: str,
    base_url: str = "https://clob.polymarket.com",
    timeout_sec: float = 5.0,
    max_retries: int = 2,
) -> ClobOdds | None:
    """Fetch best bid/ask from CLOB book endpoint.

    GET /book?token_id=TOKEN_ID
    Returns bids[0][0] (best bid) and asks[0][0] (best ask).
    Returns None on failure (caller will use Gamma fallback).
    """
    url = f"{base_url.rstrip('/')}/book"
    params = {"token_id": token_id}
    last_error: Exception | None = None
    for attempt in range(max_retries):
        try:
            r = requests.get(url, params=params, timeout=timeout_sec)
            r.raise_for_status()
            data = r.json()
            bids = data.get("bids") or []
            asks = data.get("asks") or []
            if not bids or not asks:
                logger.debug("[CLOB] Empty book for token %s", token_id[:16])
                return None

            def _price(entry) -> float:
                if isinstance(entry, (list, tuple)) and len(entry) >= 1:
                    return float(entry[0])
                if isinstance(entry, dict) and "price" in entry:
                    return float(entry["price"])
                return 0.0

            best_bid = _price(bids[0])
            best_ask = _price(asks[0])
            mid = (best_bid + best_ask) / 2.0 if (best_bid + best_ask) > 0 else 0.5
            return ClobOdds(
                best_bid=best_bid,
                best_ask=best_ask,
                mid=mid,
                timestamp=time.time(),
            )
        except (requests.RequestException, requests.Timeout, KeyError, ValueError, TypeError) as e:
            last_error = e
            if attempt < max_retries - 1:
                time.sleep(0.5 * (attempt + 1))
    logger.warning("[CLOB] Failed to fetch odds for token %s: %s", token_id[:16], last_error)
    return None
