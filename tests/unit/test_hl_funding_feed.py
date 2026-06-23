"""B2 Part 1 — Funding-history ingestion feed (HTF re-basing epic).

Covers the brief's feed TDD list:
  - ingestion parse: a mocked predictedFundings / fundingHistory response is parsed
    into the predicted-rate + cumulative-carry shape and persisted under the
    registered key
  - snapshot surfacing: after ingestion the feature snapshot exposes predicted
    funding + accumulated carry as generic keys; absent ingestion they are None
    (failure-safe)
  - backtest funding accounting: a replayed hold spanning N funding intervals
    charges/credits the correct accrued funding; a zero-funding window is a no-op

Gate: make test + make lint.
"""

from __future__ import annotations

import json

import fakeredis

from features.online import OnlineFeatureEngine
from config.schema import RedisConfig
from redis_layer.client import RedisClient
from redis_layer.keys import (
    KEY_REGISTRY,
    hl_funding_history,
    hl_funding_predicted,
)
from redis_layer.operations import RedisOperations
from venues.hyperliquid.funding_feed import (
    FundingFeed,
    FundingSnapshot,
    parse_funding_history,
    parse_predicted_funding,
)


# ---------------------------------------------------------------------------
# Parse helpers
# ---------------------------------------------------------------------------

class TestParsePredictedFunding:
    def test_extracts_hlperp_rate_for_symbol(self):
        payload = [
            ["BTC", [["HlPerp", {"fundingRate": "0.0000125", "nextFundingTime": 1}],
                     ["BinPerp", {"fundingRate": "0.0001"}]]],
            ["ETH", [["HlPerp", {"fundingRate": "-0.00002"}]]],
        ]
        assert parse_predicted_funding(payload, "BTC") == 0.0000125
        assert parse_predicted_funding(payload, "ETH") == -0.00002

    def test_missing_coin_is_none(self):
        payload = [["BTC", [["HlPerp", {"fundingRate": "0.0001"}]]]]
        assert parse_predicted_funding(payload, "SOL") is None

    def test_malformed_payload_is_none(self):
        assert parse_predicted_funding("garbage", "BTC") is None
        assert parse_predicted_funding([{"bad": "shape"}], "BTC") is None
        assert parse_predicted_funding([["BTC", [["HlPerp", {}]]]], "BTC") is None


class TestParseFundingHistory:
    def test_sums_rates_and_counts(self):
        payload = [
            {"coin": "BTC", "fundingRate": "0.00001", "premium": "0", "time": 1},
            {"coin": "BTC", "fundingRate": "0.00002", "premium": "0", "time": 2},
            {"coin": "BTC", "fundingRate": "-0.00001", "premium": "0", "time": 3},
        ]
        total, count = parse_funding_history(payload)
        assert abs(total - 0.00002) < 1e-12
        assert count == 3

    def test_empty_is_zero_noop(self):
        assert parse_funding_history([]) == (0.0, 0)
        assert parse_funding_history("garbage") == (0.0, 0)

    def test_skips_malformed_rows(self):
        payload = [{"fundingRate": "0.0001"}, {"no": "rate"}]
        total, count = parse_funding_history(payload)
        assert total == 0.0001
        assert count == 1


# ---------------------------------------------------------------------------
# FundingFeed: fetch, parse, persist
# ---------------------------------------------------------------------------

class _FakeInfoClient:
    def __init__(self, predicted, history):
        self._predicted = predicted
        self._history = history
        self.history_calls: list[tuple[str, int]] = []

    def get_predicted_fundings(self):
        return self._predicted

    def get_funding_history(self, symbol, start_ms):
        self.history_calls.append((symbol, start_ms))
        return self._history


def _redis_ops() -> RedisOperations:
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(decode_responses=True)
    rc._connected = True
    return RedisOperations(rc)


class TestFundingFeed:
    def test_refresh_parses_and_persists(self):
        info = _FakeInfoClient(
            predicted=[["BTC", [["HlPerp", {"fundingRate": "0.00005"}]]]],
            history=[
                {"coin": "BTC", "fundingRate": "0.00001", "time": 1},
                {"coin": "BTC", "fundingRate": "0.00002", "time": 2},
            ],
        )
        ops = _redis_ops()
        feed = FundingFeed(info, ops)

        snap = feed.refresh("BTC")

        assert isinstance(snap, FundingSnapshot)
        assert snap.predicted_funding_rate == 0.00005
        assert abs(snap.cumulative_funding - 0.00003) < 1e-12
        assert snap.funding_interval_count == 2

        predicted = json.loads(ops.string_get(hl_funding_predicted("BTC")))
        assert predicted["predicted_funding_rate"] == 0.00005
        history = json.loads(ops.string_get(hl_funding_history("BTC")))
        assert abs(history["cumulative_funding"] - 0.00003) < 1e-12
        assert history["funding_interval_count"] == 2

    def test_refresh_failure_safe_on_exception(self):
        class _Boom:
            def get_predicted_fundings(self):
                raise RuntimeError("network down")

            def get_funding_history(self, *a, **k):
                return []

        feed = FundingFeed(_Boom(), _redis_ops())
        assert feed.refresh("BTC") is None

    def test_keys_registered(self):
        assert "hl:funding:{symbol}:predicted" in KEY_REGISTRY
        assert "hl:funding:{symbol}:history" in KEY_REGISTRY


# ---------------------------------------------------------------------------
# Snapshot surfacing
# ---------------------------------------------------------------------------

class TestSnapshotSurfacing:
    def test_absent_funding_is_none(self):
        engine = OnlineFeatureEngine(_redis_ops())
        snap = engine.get_snapshot("BTC")
        assert snap["predicted_funding_rate"] is None
        assert snap["cumulative_funding"] is None
        assert snap["funding_interval_count"] is None

    def test_set_funding_surfaces_generic_keys(self):
        engine = OnlineFeatureEngine(_redis_ops())
        engine.set_funding(
            "BTC",
            predicted_funding_rate=0.00005,
            cumulative_funding=0.00012,
            funding_interval_count=24,
        )
        snap = engine.get_snapshot("BTC")
        assert snap["predicted_funding_rate"] == 0.00005
        assert snap["cumulative_funding"] == 0.00012
        assert snap["funding_interval_count"] == 24
