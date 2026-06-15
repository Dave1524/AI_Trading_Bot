"""Unit tests for the HL risk-contribution service (M3.3).

Covers:
  - empty DB → empty response (HTTP-200-safe)
  - seeded positions + journal + allocator key → rows with expected weight/family/concentration
  - LIQ DIST computed from stop proximity
  - no allocator key → floor weights (1.0)
  - VaR estimate sanity (simple-var formula)
  - fail-safe on db None

Mirror pattern: test_hl_scorecard_service.py + test_hl_scorecard_route.py.
Backend tests live in tests/unit/ (hl-prefixed so make test-hl picks them up).
"""

from __future__ import annotations

import json

import pytest

from dashboard_api.models.hl_journal_models import (
    RiskContributionResponse,
    RiskContributionRow,
)
from dashboard_api.services.hl import risk_contribution_service
from exits.trade_journal import ClosedTrade
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


def _closed(
    trade_id: str,
    *,
    setup_id: str | None = "trend_continuation",
    regime: str | None = "TRENDING",
    realized_R: float = 1.0,
    exit_ts_ms: int = 1_000,
    exit_reason: str = "stop_hit",
    time_in_trade_sec: float = 100.0,
    risk_pct: float = 0.003,
    capital_usd: float = 10_000.0,
    variant: str = "live",
) -> ClosedTrade:
    return ClosedTrade(
        trade_id=trade_id,
        symbol="BTC",
        side="LONG",
        entry_px=50_000.0,
        exit_px=51_000.0,
        entry_ts_ms=0,
        exit_ts_ms=exit_ts_ms,
        time_in_trade_sec=time_in_trade_sec,
        capital_usd=capital_usd,
        risk_pct=risk_pct,
        r_unit=500.0,
        realized_R=realized_R,
        mae_R=-0.5,
        mfe_R=1.5,
        exit_reason=exit_reason,
        regime=regime,
        setup_id=setup_id,
        variant=variant,
    )


def _btc_position(
    *,
    entry_px: float = 50_000.0,
    mark_px: float = 51_000.0,
    stop_px: float = 49_000.0,
    size: float = 0.1,
    setup_id: str | None = "hl_trend_continuation",
) -> dict:
    """Minimal open-position dict matching hl:executor:positions schema.

    The executor writes setup_id into the position payload (_position_payload), so the
    fixture carries it too; pass setup_id=None to exercise the legacy fallback.
    """
    notional = mark_px * size
    pos = {
        "side": "LONG",
        "size": size,
        "entryPrice": entry_px,
        "markPrice": mark_px,
        "stopPx": stop_px,
        "liqPx": 45_000.0,
        "marginUsedUsd": notional * 0.1,
        "leverage": 10,
        "unrealizedPnlUsd": (mark_px - entry_px) * size,
        "notionalUsd": notional,
    }
    if setup_id is not None:
        pos["setup_id"] = setup_id
    return pos


def _eth_position(
    *,
    entry_px: float = 3_000.0,
    mark_px: float = 3_100.0,
    stop_px: float = 2_900.0,
    size: float = 1.0,
    setup_id: str | None = "hl_mean_reversion",
) -> dict:
    notional = mark_px * size
    pos = {
        "side": "LONG",
        "size": size,
        "entryPrice": entry_px,
        "markPrice": mark_px,
        "stopPx": stop_px,
        "liqPx": 2_700.0,
        "marginUsedUsd": notional * 0.1,
        "leverage": 10,
        "unrealizedPnlUsd": (mark_px - entry_px) * size,
        "notionalUsd": notional,
    }
    if setup_id is not None:
        pos["setup_id"] = setup_id
    return pos


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_alloc_raw(weights: dict[str, float], families: dict[str, str]) -> str:
    import time as _t

    payload = {
        "allocator_id": "test_alloc",
        "ts_ms": int(_t.time() * 1000),
        "source": "deterministic",
        "regime_by_symbol": {},
        "active": {k: True for k in weights},
        "weights": weights,
        "families": families,
    }
    return json.dumps(payload)


class _FakeOps:
    """Fake RedisOperations that returns canned position + allocator data."""

    def __init__(
        self,
        positions: dict,
        alloc_raw: str | None = None,
    ) -> None:
        self._positions = positions
        self._alloc_raw = alloc_raw

    def string_get(self, key: str) -> str | None:
        from redis_layer.keys import hl_allocator_config, hl_executor_positions

        if key == hl_executor_positions():
            return json.dumps(self._positions)
        if key == hl_allocator_config():
            return self._alloc_raw
        return None

    def hash_get(self, _key: str) -> dict | None:
        return None


# ---------------------------------------------------------------------------
# empty / db-None safety
# ---------------------------------------------------------------------------


def test_db_none_returns_empty_response() -> None:
    ops = _FakeOps(positions={})
    resp = risk_contribution_service.get_risk_contribution(None, ops)
    assert isinstance(resp, RiskContributionResponse)
    assert resp.rows == []
    assert resp.portfolio_var_usd == 0.0
    assert resp.total_open_notional_usd == 0.0


def test_no_positions_returns_empty_response(journal_db: DatabaseManager) -> None:
    ops = _FakeOps(positions={})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    assert isinstance(resp, RiskContributionResponse)
    assert resp.rows == []
    assert resp.portfolio_var_usd == 0.0


def test_ops_none_returns_empty_response(journal_db: DatabaseManager) -> None:
    resp = risk_contribution_service.get_risk_contribution(journal_db, None)
    assert isinstance(resp, RiskContributionResponse)
    assert resp.rows == []


# ---------------------------------------------------------------------------
# Single-symbol, single-setup
# ---------------------------------------------------------------------------


def test_single_position_keyed_by_setup_with_metrics(journal_db: DatabaseManager) -> None:
    """One open BTC position (setup_id) + matching journal data → per-strategy row.

    realized_R = [-1, 0, 1] → sample stddev = 1.0 (volatility_R), risk_pct from the
    journal — both must surface on the row (proving the setup_id join resolves).
    """
    for i in range(3):
        journal_repo.insert_journal_entry(
            journal_db,
            _closed(f"t{i}", setup_id="hl_trend_continuation", realized_R=float(i - 1)),
        )
    journal_db.commit()

    ops = _FakeOps(positions={"BTC": _btc_position(setup_id="hl_trend_continuation")})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    assert len(resp.rows) == 1
    row = resp.rows[0]
    assert isinstance(row, RiskContributionRow)
    assert row.setup_id == "hl_trend_continuation"  # grouped by strategy, not symbol
    assert row.concentration_pct == pytest.approx(100.0)
    assert row.volatility_R == pytest.approx(1.0, rel=0.01)  # journal metric joined
    assert row.risk_pct > 0.0


def test_position_without_setup_id_falls_back_to_symbol(journal_db: DatabaseManager) -> None:
    """A legacy position record with no setup_id degrades to its symbol, not dropped."""
    ops = _FakeOps(positions={"BTC": _btc_position(setup_id=None)})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    assert len(resp.rows) == 1
    assert resp.rows[0].setup_id == "BTC"


# ---------------------------------------------------------------------------
# Concentration: two symbols split 50/50
# ---------------------------------------------------------------------------


def test_two_positions_concentration_sums_to_100(journal_db: DatabaseManager) -> None:
    btc = _btc_position()
    eth = _eth_position()
    btc_notional = btc["notionalUsd"]
    eth_notional = eth["notionalUsd"]
    total = btc_notional + eth_notional

    ops = _FakeOps(positions={"BTC": btc, "ETH": eth})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    # Rows are keyed by strategy: BTC→hl_trend_continuation, ETH→hl_mean_reversion.
    concentrations = {r.setup_id: r.concentration_pct for r in resp.rows}
    total_conc = sum(concentrations.values())
    assert total_conc == pytest.approx(100.0, abs=0.1)
    assert concentrations["hl_trend_continuation"] == pytest.approx(
        btc_notional / total * 100, rel=0.01
    )
    assert concentrations["hl_mean_reversion"] == pytest.approx(
        eth_notional / total * 100, rel=0.01
    )


# ---------------------------------------------------------------------------
# LIQ DIST = abs(mark - stop) / mark
# ---------------------------------------------------------------------------


def test_liq_dist_computed_correctly(journal_db: DatabaseManager) -> None:
    # mark=51_000, stop=49_000 → liq_dist = abs(51000-49000)/51000 ≈ 3.92%
    pos = _btc_position(mark_px=51_000.0, stop_px=49_000.0)
    ops = _FakeOps(positions={"BTC": pos})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    row = resp.rows[0]
    expected = abs(51_000.0 - 49_000.0) / 51_000.0 * 100
    assert row.liq_dist_pct == pytest.approx(expected, rel=0.01)


def test_liq_dist_zero_when_no_stop(journal_db: DatabaseManager) -> None:
    pos = _btc_position()
    pos["stopPx"] = None
    ops = _FakeOps(positions={"BTC": pos})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    row = resp.rows[0]
    assert row.liq_dist_pct == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# total_open_notional_usd
# ---------------------------------------------------------------------------


def test_total_open_notional_correct(journal_db: DatabaseManager) -> None:
    btc = _btc_position()
    eth = _eth_position()
    ops = _FakeOps(positions={"BTC": btc, "ETH": eth})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    expected = btc["notionalUsd"] + eth["notionalUsd"]
    assert resp.total_open_notional_usd == pytest.approx(expected, rel=0.01)


# ---------------------------------------------------------------------------
# VaR estimate (simple-var)
# ---------------------------------------------------------------------------


def test_var_usd_non_negative(journal_db: DatabaseManager) -> None:
    for i in range(4):
        journal_repo.insert_journal_entry(
            journal_db,
            _closed(f"t{i}", realized_R=float(i - 2)),
        )
    journal_db.commit()

    ops = _FakeOps(positions={"BTC": _btc_position()})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    for row in resp.rows:
        assert row.var_usd >= 0.0


def test_portfolio_var_non_negative(journal_db: DatabaseManager) -> None:
    ops = _FakeOps(positions={"BTC": _btc_position()})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    assert resp.portfolio_var_usd >= 0.0


# ---------------------------------------------------------------------------
# Allocator key missing → floor weights (weight=1.0, family="unknown")
# ---------------------------------------------------------------------------


def test_no_allocator_key_uses_floor_weight(journal_db: DatabaseManager) -> None:
    ops = _FakeOps(positions={"BTC": _btc_position()}, alloc_raw=None)
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    row = resp.rows[0]
    # Floor AllocationConfig.weight_for → 1.0 for any unknown setup_id
    assert row.weight == pytest.approx(1.0)
    assert row.family == "unknown"


def test_allocator_weight_and_family_resolve_by_setup_id(journal_db: DatabaseManager) -> None:
    """A published allocation config is looked up by the position's setup_id."""
    alloc_raw = _make_alloc_raw(
        weights={"hl_trend_continuation": 0.6},
        families={"hl_trend_continuation": "momentum"},
    )
    ops = _FakeOps(
        positions={"BTC": _btc_position(setup_id="hl_trend_continuation")},
        alloc_raw=alloc_raw,
    )
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    row = resp.rows[0]
    assert row.setup_id == "hl_trend_continuation"
    assert row.weight == pytest.approx(0.6)
    assert row.family == "momentum"


# ---------------------------------------------------------------------------
# variant param
# ---------------------------------------------------------------------------


def test_variant_field_passed_through(journal_db: DatabaseManager) -> None:
    ops = _FakeOps(positions={})
    resp = risk_contribution_service.get_risk_contribution(
        journal_db, ops, variant="shadow_trail"
    )
    assert resp.variant == "shadow_trail"


# ---------------------------------------------------------------------------
# as_of_ts is set
# ---------------------------------------------------------------------------


def test_as_of_ts_is_positive_int(journal_db: DatabaseManager) -> None:
    ops = _FakeOps(positions={})
    resp = risk_contribution_service.get_risk_contribution(journal_db, ops)
    assert isinstance(resp.as_of_ts, int)
    assert resp.as_of_ts > 0


# ---------------------------------------------------------------------------
# Route smoke test (mirror scorecard route tests)
# ---------------------------------------------------------------------------


@pytest.fixture
def rc_client(redis_ops):
    """TestClient with get_redis_ops overridden to a fakeredis-backed RedisOperations.

    Without this override the risk-contribution route reads the REAL localhost
    Redis, so an open paper position in hl:executor:positions (from a running
    run_hl.py) leaks into the response and the db-None / shape assertions become
    non-deterministic. The conftest ``redis_ops`` fixture starts empty.
    """
    from fastapi.testclient import TestClient

    from dashboard_api.deps import get_redis_ops
    from dashboard_api.main import app

    app.dependency_overrides[get_redis_ops] = lambda: redis_ops
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _make_file_db(tmp_path) -> DatabaseManager:
    db = DatabaseManager(str(tmp_path / "rc_test.db"))
    hl_fills_repo.initialize_journal(db)
    return db


def test_risk_contribution_route_returns_200_and_shape(rc_client, monkeypatch, tmp_path) -> None:
    from dashboard_api.services.hl import fills

    db = _make_file_db(tmp_path)
    monkeypatch.setattr(fills, "get_hl_db", lambda: db)

    resp = rc_client.get("/api/hl/risk-contribution")
    assert resp.status_code == 200
    body = resp.json()
    for key in ("rows", "portfolio_var_usd", "total_open_notional_usd", "as_of_ts", "variant"):
        assert key in body
    assert isinstance(body["rows"], list)


def test_risk_contribution_route_db_none_is_empty_200(rc_client, monkeypatch) -> None:
    from dashboard_api.services.hl import fills

    monkeypatch.setattr(fills, "get_hl_db", lambda: None)
    resp = rc_client.get("/api/hl/risk-contribution")
    assert resp.status_code == 200
    body = resp.json()
    assert body["rows"] == []


def test_risk_contribution_negative_since_ts_rejected(rc_client, monkeypatch, tmp_path) -> None:
    from dashboard_api.services.hl import fills

    monkeypatch.setattr(fills, "get_hl_db", lambda: _make_file_db(tmp_path))
    resp = rc_client.get("/api/hl/risk-contribution?since_ts=-1")
    assert resp.status_code == 422


def test_risk_contribution_invalid_variant_rejected(rc_client, monkeypatch, tmp_path) -> None:
    from dashboard_api.services.hl import fills

    monkeypatch.setattr(fills, "get_hl_db", lambda: _make_file_db(tmp_path))
    resp = rc_client.get("/api/hl/risk-contribution?variant=bogus")
    assert resp.status_code == 422
