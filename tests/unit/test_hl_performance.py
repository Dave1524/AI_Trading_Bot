"""Unit tests for HL daily performance accounting."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from dashboard_api.deps import get_redis_ops
from dashboard_api.main import app
from dashboard_api.services.hl.performance import (
    normalize_exchange_fill,
    normalize_exchange_funding,
)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _ams_ms(year: int, month: int, day: int, hour: int, minute: int = 0) -> int:
    return int(
        datetime(year, month, day, hour, minute, tzinfo=ZoneInfo("Europe/Amsterdam")).timestamp()
        * 1000
    )


def test_normalize_exchange_fill_treats_fee_as_authoritative_and_rebates_as_negative():
    row = normalize_exchange_fill(
        {
            "coin": "BTC",
            "px": "65250",
            "sz": "0.02",
            "side": "A",
            "time": 1_770_000_000_000,
            "dir": "Close Long",
            "closedPnl": "12.50",
            "fee": "-0.02",
            "feeToken": "USDC",
            "builderFee": "0.01",
            "tid": 118906512037719,
            "oid": 90542681,
            "hash": "0xabc",
            "crossed": False,
        }
    )

    assert row["source"] == "exchange"
    assert row["symbol"] == "BTC"
    assert row["gross_pnl_usd"] == pytest.approx(12.50)
    assert row["fee_usd"] == pytest.approx(-0.02)
    assert row["builder_fee_usd"] == pytest.approx(0.01)
    assert row["net_pnl_usd"] == pytest.approx(12.52)
    assert row["liquidity_role"] == "maker"
    assert row["exchange_tid"] == "118906512037719"


def test_normalize_exchange_funding_keeps_exchange_sign():
    row = normalize_exchange_funding(
        {
            "time": 1_770_000_000_000,
            "coin": "ETH",
            "usdc": "-0.37",
            "szi": "0.5",
            "fundingRate": "0.00012",
        }
    )

    assert row["source"] == "exchange"
    assert row["symbol"] == "ETH"
    assert row["funding_usd"] == pytest.approx(-0.37)
    assert row["net_pnl_usd"] == pytest.approx(-0.37)


def test_hl_daily_performance_uses_amsterdam_day_and_redis_fallback(redis_ops, monkeypatch):
    """A Redis-only closed paper trade should surface as estimated net PnL."""
    monkeypatch.setattr("dashboard_api.services.hl.performance.get_hl_db", lambda: None)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    inside_ts = _ams_ms(2026, 6, 12, 9)
    outside_ts = _ams_ms(2026, 6, 13, 1)
    redis_ops.hash_set(
        "hl:trade_log:hl_BTC_inside",
        {
            "trade_id": "hl_BTC_inside",
            "symbol": "BTC",
            "side": "LONG",
            "size": "0.1",
            "fill_px": "65000",
            "filled_ts": str(inside_ts / 1000.0),
            "exit_ts": str(inside_ts + 300_000),
            "exit_px": "65100",
            "exit_reason": "target_hit",
            "realized_r": "0.5",
            "setup_id": "hl_trend_continuation",
            "confidence": "0.77",
            "fee_usd": "1.30",
            "builder_fee_usd": "0.05",
            "funding_usd": "-0.10",
            "accounting_source": "estimated",
        },
    )
    redis_ops.hash_set(
        "hl:trade_log:hl_BTC_outside",
        {
            "trade_id": "hl_BTC_outside",
            "symbol": "BTC",
            "side": "LONG",
            "size": "0.1",
            "fill_px": "65000",
            "filled_ts": str(outside_ts / 1000.0),
            "exit_ts": str(outside_ts + 300_000),
            "exit_px": "66000",
            "exit_reason": "target_hit",
            "fee_usd": "1.0",
        },
    )

    response = TestClient(app).get("/api/hl/performance/day?date=2026-06-12")

    assert response.status_code == 200
    data = response.json()
    assert data["date"] == "2026-06-12"
    assert data["timezone"] == "Europe/Amsterdam"
    assert data["summary"]["trades"] == 1
    assert data["summary"]["source"] == "estimated"
    assert data["summary"]["grossPnlUsd"] == pytest.approx(10.0)
    assert data["summary"]["totalFeesUsd"] == pytest.approx(1.30)
    assert data["summary"]["builderFeesUsd"] == pytest.approx(0.05)
    assert data["summary"]["fundingUsd"] == pytest.approx(-0.10)
    assert data["summary"]["netPnlUsd"] == pytest.approx(8.60)
    assert data["trades"][0]["tradeId"] == "hl_BTC_inside"
    assert [leg["kind"] for leg in data["trades"][0]["legs"]] == ["entry", "exit"]


def test_hl_daily_performance_buckets_open_and_incomplete_rows(redis_ops, monkeypatch):
    """Open positions and data-incomplete logs must not count as wins/losses or
    drag the money sums (2026-06-12: 9 of 64 screen 'losses' were open rows)."""
    monkeypatch.setattr("dashboard_api.services.hl.performance.get_hl_db", lambda: None)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    ts = _ams_ms(2026, 6, 12, 9)
    redis_ops.hash_set(
        "hl:trade_log:hl_BTC_closed",
        {
            "trade_id": "hl_BTC_closed",
            "symbol": "BTC",
            "side": "LONG",
            "size": "0.1",
            "fill_px": "65000",
            "filled_ts": str(ts / 1000.0),
            "exit_ts": str(ts + 300_000),
            "exit_px": "65100",
            "exit_reason": "target_hit",
            "fee_usd": "1.0",
        },
    )
    redis_ops.hash_set(
        "hl:trade_log:hl_BTC_open",
        {
            "trade_id": "hl_BTC_open",
            "symbol": "BTC",
            "side": "LONG",
            "size": "0.1",
            "fill_px": "65000",
            "filled_ts": str((ts + 60_000) / 1000.0),
        },
    )
    redis_ops.hash_set(
        "hl:trade_log:hl_BTC_orphan",
        {
            "trade_id": "hl_BTC_orphan",
            "symbol": "BTC",
            "side": "LONG",
            "size": "0.1",
            "fill_px": "65000",
            "filled_ts": str((ts + 120_000) / 1000.0),
            "exit_reason": "manual_close",
        },
    )

    data = TestClient(app).get("/api/hl/performance/day?date=2026-06-12").json()

    summary = data["summary"]
    assert summary["trades"] == 1
    assert summary["wins"] == 1
    assert summary["losses"] == 0
    assert summary["openTrades"] == 1
    assert summary["incompleteTrades"] == 1
    assert summary["grossPnlUsd"] == pytest.approx(10.0)
    assert summary["netPnlUsd"] == pytest.approx(9.0)

    statuses = {t["tradeId"]: t["status"] for t in data["trades"]}
    assert statuses == {
        "hl_BTC_closed": "closed",
        "hl_BTC_open": "open",
        "hl_BTC_orphan": "incomplete",
    }
    open_row = next(t for t in data["trades"] if t["status"] == "open")
    # An open row estimates the ENTRY fee only — no round trip charged pre-exit.
    assert open_row["feeUsd"] == pytest.approx(1.625)  # $6500 notional * 2.5 bps
    assert open_row["netPnlUsd"] == pytest.approx(-1.625)


def test_hl_daily_performance_surfaces_fee_flipped_wins(redis_ops, monkeypatch):
    """A gross-positive scratch flipped negative by estimated fees is a net loss
    but a gross win — the summary shows both counts."""
    monkeypatch.setattr("dashboard_api.services.hl.performance.get_hl_db", lambda: None)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    ts = _ams_ms(2026, 6, 12, 10)
    redis_ops.hash_set(
        "hl:trade_log:hl_BTC_scratch",
        {
            "trade_id": "hl_BTC_scratch",
            "symbol": "BTC",
            "side": "LONG",
            "size": "0.1",
            "fill_px": "65000",
            "filled_ts": str(ts / 1000.0),
            "exit_ts": str(ts + 60_000),
            "exit_px": "65005",
            "exit_reason": "reversal_signal",
        },
    )

    summary = TestClient(app).get("/api/hl/performance/day?date=2026-06-12").json()["summary"]

    assert summary["trades"] == 1
    assert summary["wins"] == 0
    assert summary["losses"] == 1
    assert summary["grossWins"] == 1
    assert summary["grossLosses"] == 0


def test_hl_daily_performance_summary_covers_all_rows_beyond_limit(redis_ops, monkeypatch):
    """The summary must aggregate the WHOLE day even when ?limit= truncates the
    trades list — the topline is the day, not the newest N rows."""
    monkeypatch.setattr("dashboard_api.services.hl.performance.get_hl_db", lambda: None)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    ts = _ams_ms(2026, 6, 12, 9)
    for i in range(3):
        redis_ops.hash_set(
            f"hl:trade_log:hl_BTC_t{i}",
            {
                "trade_id": f"hl_BTC_t{i}",
                "symbol": "BTC",
                "side": "LONG",
                "size": "0.1",
                "fill_px": "65000",
                "filled_ts": str((ts + i * 60_000) / 1000.0),
                "exit_ts": str(ts + i * 60_000 + 30_000),
                "exit_px": "65100",
                "exit_reason": "target_hit",
                "fee_usd": "1.0",
            },
        )

    data = TestClient(app).get("/api/hl/performance/day?date=2026-06-12&limit=2").json()

    assert len(data["trades"]) == 2
    assert data["summary"]["trades"] == 3
    assert data["summary"]["wins"] == 3
    assert data["summary"]["netPnlUsd"] == pytest.approx(27.0)


def test_hl_daily_performance_recovers_tranche_gross_when_price_flat(redis_ops, monkeypatch):
    """A scale-out trade can close its runner exactly at entry while TP tranches
    banked profit — realized_r x stop distance x size recovers the gross instead
    of showing $0 against a nonzero R."""
    monkeypatch.setattr("dashboard_api.services.hl.performance.get_hl_db", lambda: None)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    ts = _ams_ms(2026, 6, 12, 12)
    redis_ops.hash_set(
        "hl:trade_log:hl_BTC_tranche",
        {
            "trade_id": "hl_BTC_tranche",
            "symbol": "BTC",
            "side": "LONG",
            "size": "0.1",
            "fill_px": "65000",
            "filled_ts": str(ts / 1000.0),
            "exit_ts": str(ts + 600_000),
            "exit_px": "65000",
            "exit_reason": "ratchet_stop",
            "realized_r": "0.5",
            "stop_loss_px": "64870",
            "fee_usd": "1.0",
        },
    )

    data = TestClient(app).get("/api/hl/performance/day?date=2026-06-12").json()

    trade = data["trades"][0]
    assert trade["grossPnlUsd"] == pytest.approx(6.5)  # 0.5R x 130 pts x 0.1
    assert data["summary"]["grossWins"] == 1
    assert data["summary"]["grossPnlUsd"] == pytest.approx(6.5)
