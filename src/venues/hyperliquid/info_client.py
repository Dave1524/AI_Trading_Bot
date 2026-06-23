"""HLInfoClient — synchronous REST read-only layer for Hyperliquid /info endpoint."""

from __future__ import annotations

import requests

from venues.hyperliquid.config import HLConfig


class HLInfoClient:
    """Thin synchronous HTTP wrapper for Hyperliquid's /info REST endpoint.

    Used for metadata and snapshot queries (meta, mid prices, order book).
    Streaming data is handled by a separate WS client (future PR).
    """

    def __init__(self, config: HLConfig) -> None:
        self._config = config

    def _post(self, payload: dict) -> dict:
        try:
            response = requests.post(
                self._config.api_url,
                json=payload,
                timeout=10,
            )
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            raise RuntimeError(
                f"HLInfoClient request to {self._config.api_url} failed: {exc}"
            ) from exc

    def get_meta(self) -> dict:
        """Return raw parsed response from ``{"type": "meta"}``."""
        return self._post({"type": "meta"})

    def get_mid_prices(self) -> dict:
        """Return raw parsed response from ``{"type": "allMids"}``."""
        return self._post({"type": "allMids"})

    def get_l2_book(self, symbol: str) -> dict:
        """Return raw L2 book snapshot for ``symbol``."""
        return self._post({"type": "l2Book", "coin": symbol})

    def get_candle_snapshot(
        self, symbol: str, interval: str, start_ms: int, end_ms: int
    ) -> list[dict]:
        """Return historical candle rows for ``symbol`` in ``[start_ms, end_ms]``.

        Each row matches the WS candle ``data`` shape (t/T/s/i/o/h/l/c/v/n). Used to
        backfill indicator warmup on startup. Returns an empty list if the response
        is not a list (malformed / error payload).
        """
        result = self._post(
            {
                "type": "candleSnapshot",
                "req": {
                    "coin": symbol,
                    "interval": interval,
                    "startTime": start_ms,
                    "endTime": end_ms,
                },
            }
        )
        return result if isinstance(result, list) else []

    def get_predicted_fundings(self) -> list:
        """Return raw ``{"type": "predictedFundings"}`` response.

        Shape: ``[[coin, [[venue, {fundingRate, nextFundingTime}], ...]], ...]``.
        Returns an empty list on a malformed (non-list) payload.
        """
        result = self._post({"type": "predictedFundings"})
        return result if isinstance(result, list) else []

    def get_funding_history(self, symbol: str, start_ms: int) -> list:
        """Return realised funding rows for ``symbol`` since ``start_ms``.

        Shape: ``[{coin, fundingRate, premium, time}, ...]``. Returns an empty
        list on a malformed (non-list) payload.
        """
        result = self._post(
            {"type": "fundingHistory", "coin": symbol, "startTime": start_ms}
        )
        return result if isinstance(result, list) else []
