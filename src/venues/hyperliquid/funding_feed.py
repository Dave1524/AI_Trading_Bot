"""Funding-history ingestion feed (HTF re-basing epic B2, Part 1).

The snapshot today carries only the *spot* ``funding_rate`` off the asset ctx
(``normalize.py`` → OI event). The Funding Carry sleeve needs more: the
**predicted** next funding rate and the **cumulative** funding accrued over a
recent window, so a strategy can size the carry against the round-trip cost and
the journal/backtest can charge/credit funding over a hold.

This module is a thin parse-and-persist layer over the HL ``/info`` endpoint:

  - ``predictedFundings`` → the next predicted funding rate per coin (Hyperliquid
    venue), shape ``[[coin, [[venue, {fundingRate, nextFundingTime}], ...]], ...]``.
  - ``fundingHistory``    → realised hourly funding rows for one coin, shape
    ``[{coin, fundingRate, premium, time}, ...]``.

Pure parsing helpers (no IO) make the parse path unit-testable with mocked
payloads; ``FundingFeed`` wires them to ``HLInfoClient`` + Redis. Every external
call is failure-safe: a malformed payload or HTTP error yields ``None`` /
``0.0`` and never raises into the pipeline (failure-safe rule — absent funding ⇒
the carry strategy is silent, never an error).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

from redis_layer.keys import hl_funding_history, hl_funding_predicted
from redis_layer.operations import RedisOperations
from venues.hyperliquid.info_client import HLInfoClient

logger = logging.getLogger(__name__)

# Hyperliquid funding accrues hourly. One day = 24 accruals.
_FUNDING_HISTORY_LOOKBACK_MS = 24 * 60 * 60 * 1000


@dataclass(frozen=True)
class FundingSnapshot:
    """Parsed funding state for one symbol, surfaced into the feature snapshot.

    ``predicted_funding_rate``  — the next predicted hourly funding rate (signed;
        positive = longs pay shorts). ``None`` when unavailable.
    ``cumulative_funding``      — sum of realised hourly funding rates over the
        lookback window (a dimensionless carry proxy; positive = longs paid).
        ``0.0`` when no history.
    ``funding_interval_count``  — number of realised intervals summed.
    """

    predicted_funding_rate: float | None
    cumulative_funding: float
    funding_interval_count: int


def parse_predicted_funding(payload: object, symbol: str) -> float | None:
    """Extract the Hyperliquid predicted funding rate for ``symbol``.

    ``predictedFundings`` shape: ``[[coin, [[venue, {fundingRate, ...}], ...]], ...]``.
    We take the ``"HlPerp"`` venue (Hyperliquid's own perp). Returns ``None`` for a
    missing coin / venue / malformed payload (failure-safe).
    """
    if not isinstance(payload, list):
        return None
    for entry in payload:
        try:
            coin, venues = entry[0], entry[1]
        except (TypeError, IndexError, KeyError):
            continue
        if coin != symbol:
            continue
        for venue_entry in venues:
            try:
                venue_name, venue_data = venue_entry[0], venue_entry[1]
            except (TypeError, IndexError, KeyError):
                continue
            if venue_name not in ("HlPerp", "HL"):
                continue
            try:
                return float(venue_data["fundingRate"])
            except (KeyError, TypeError, ValueError):
                return None
    return None


def parse_funding_history(payload: object) -> tuple[float, int]:
    """Sum realised hourly funding rates from a ``fundingHistory`` payload.

    Shape: ``[{coin, fundingRate, premium, time}, ...]``. Returns
    ``(cumulative_rate, interval_count)``; ``(0.0, 0)`` for an empty / malformed
    payload (failure-safe — a zero-funding window is a no-op).
    """
    if not isinstance(payload, list):
        return 0.0, 0
    total = 0.0
    count = 0
    for row in payload:
        try:
            total += float(row["fundingRate"])
            count += 1
        except (KeyError, TypeError, ValueError):
            continue
    return total, count


class FundingFeed:
    """Polls HL ``/info`` for predicted + cumulative funding and persists it.

    The data pipeline calls :meth:`refresh` on a slow cadence (funding accrues
    hourly — no need to poll faster than minutes). Each refresh writes the
    parsed snapshot to Redis (``hl:funding:{symbol}:predicted`` /
    ``:history``) and, when a feature engine is wired, surfaces it into that
    symbol's macro snapshot so strategies read generic feature keys.
    """

    def __init__(
        self,
        info_client: HLInfoClient,
        redis_ops: RedisOperations,
        *,
        lookback_ms: int = _FUNDING_HISTORY_LOOKBACK_MS,
    ) -> None:
        self._info = info_client
        self._redis = redis_ops
        self._lookback_ms = lookback_ms

    def refresh(self, symbol: str) -> FundingSnapshot | None:
        """Fetch, parse, and persist funding state for ``symbol``.

        Returns the parsed :class:`FundingSnapshot`, or ``None`` if the fetch
        failed entirely (failure-safe: callers leave funding keys absent and the
        carry strategy stays silent).
        """
        try:
            predicted = self._fetch_predicted(symbol)
            cumulative, count = self._fetch_history(symbol)
        except Exception:  # noqa: BLE001 — feed must never crash the pipeline
            logger.warning("[funding_feed] refresh failed for %s", symbol, exc_info=True)
            return None

        snap = FundingSnapshot(
            predicted_funding_rate=predicted,
            cumulative_funding=cumulative,
            funding_interval_count=count,
        )
        self._persist(symbol, snap)
        return snap

    # ------------------------------------------------------------------
    # Internal IO
    # ------------------------------------------------------------------

    def _fetch_predicted(self, symbol: str) -> float | None:
        payload = self._info.get_predicted_fundings()
        return parse_predicted_funding(payload, symbol)

    def _fetch_history(self, symbol: str) -> tuple[float, int]:
        start_ms = int(time.time() * 1000) - self._lookback_ms
        payload = self._info.get_funding_history(symbol, start_ms)
        return parse_funding_history(payload)

    def _persist(self, symbol: str, snap: FundingSnapshot) -> None:
        self._redis.string_set(
            hl_funding_predicted(symbol),
            json.dumps(
                {
                    "predicted_funding_rate": snap.predicted_funding_rate,
                    "ts_ms": int(time.time() * 1000),
                }
            ),
        )
        self._redis.string_set(
            hl_funding_history(symbol),
            json.dumps(
                {
                    "cumulative_funding": snap.cumulative_funding,
                    "funding_interval_count": snap.funding_interval_count,
                    "ts_ms": int(time.time() * 1000),
                }
            ),
        )
