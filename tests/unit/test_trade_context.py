"""PR J: Tests for trade context endpoint, schema migration, and trade_repo queries."""

import json
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from storage.database import DatabaseManager
from storage.trade_repo import get_trade_context, insert_trade
from contracts import TradeLog, TradeOutcome, OrderIntent, ExitReasonCode


@pytest.fixture
def db():
    """Fresh in-memory SQLite database with migrations applied."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    mgr = DatabaseManager(db_path)
    mgr.initialize()
    yield mgr
    mgr.close()
    os.unlink(db_path)


def _make_trade_log(**overrides) -> TradeLog:
    defaults = dict(
        market_id="market_btc_001",
        direction="YES",
        size=10.0,
        outcome=TradeOutcome.WIN,
        pnl_pct=0.02,
        timestamp_placed=1700000000.0,
        expected_cost_bps=50.0,
        realized_cost_bps=45.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=1700000005.0,
        setup_id="wyckoff_spring",
        exit_reason_code=ExitReasonCode.FILLED_TP,
        gas_usd=0.01,
        llm_usd=0.0,
        market_slug="btc-above-100k",
    )
    defaults.update(overrides)
    return TradeLog(**defaults)


class TestSchemaMigration:
    """Verify schema migration adds context columns."""

    def test_migration_creates_columns(self, db):
        cursor = db.execute("PRAGMA table_info(trades)")
        columns = {row[1] for row in cursor.fetchall()}
        assert "hypothesis_ids" in columns
        assert "narrative_bias" in columns
        assert "learner_weights_snapshot" in columns
        assert "market_slug" in columns

    def test_migration_is_idempotent(self, db):
        """Running initialize twice should not raise."""
        db.initialize()
        cursor = db.execute("PRAGMA table_info(trades)")
        columns = {row[1] for row in cursor.fetchall()}
        assert "hypothesis_ids" in columns


class TestInsertTradeWithContext:
    """Verify insert_trade writes and retrieves context fields."""

    def test_insert_with_all_context(self, db):
        log = _make_trade_log()
        hyp = json.dumps(["wyckoff_spring"])
        weights = json.dumps({"ta": 1.0, "narrative": 0.0, "learner": 0.0})
        insert_trade(
            db, "trade_001", log,
            hypothesis_ids=hyp,
            narrative_bias=0.72,
            learner_weights_snapshot=weights,
        )
        ctx = get_trade_context(db, "trade_001")
        assert ctx is not None
        assert ctx["trade_id"] == "trade_001"
        assert ctx["hypothesis_ids"] == ["wyckoff_spring"]
        assert ctx["narrative_bias"] == 0.72
        assert ctx["learner_weights"] == {"ta": 1.0, "narrative": 0.0, "learner": 0.0}
        assert ctx["market_slug"] == "btc-above-100k"
        assert ctx["ts_open"] == 1700000000.0

    def test_insert_without_context(self, db):
        log = _make_trade_log()
        insert_trade(db, "trade_002", log)
        ctx = get_trade_context(db, "trade_002")
        assert ctx is not None
        assert ctx["hypothesis_ids"] == []
        assert ctx["narrative_bias"] is None
        assert ctx["learner_weights"] is None

    def test_unknown_trade_returns_none(self, db):
        ctx = get_trade_context(db, "nonexistent")
        assert ctx is None


class TestTradeContextEndpoint:
    """Verify the FastAPI endpoint for /api/trade-log/{id}/context."""

    @pytest.fixture
    def client(self, db, monkeypatch):
        from fastapi.testclient import TestClient
        from dashboard_api.routes.trade_log import router, _get_storage_db
        from fastapi import FastAPI

        app = FastAPI()
        app.include_router(router, prefix="/api")

        # Patch _get_storage_db to return our test db
        monkeypatch.setattr(
            "dashboard_api.routes.trade_log._get_storage_db",
            lambda: db,
        )
        return TestClient(app)

    def test_context_200_with_data(self, client, db):
        log = _make_trade_log()
        hyp = json.dumps(["odds_lag"])
        weights = json.dumps({"ta": 0.8, "narrative": 0.1, "learner": 0.1})
        insert_trade(
            db, "ctx_trade_1", log,
            hypothesis_ids=hyp,
            narrative_bias=-0.3,
            learner_weights_snapshot=weights,
        )
        resp = client.get("/api/trade-log/ctx_trade_1/context")
        assert resp.status_code == 200
        body = resp.json()
        assert body["trade_id"] == "ctx_trade_1"
        assert body["hypothesis_ids"] == ["odds_lag"]
        assert body["narrative_bias"] == -0.3
        assert body["learner_weights"] == {"ta": 0.8, "narrative": 0.1, "learner": 0.1}
        assert body["ts_open"] == 1700000000.0
        assert body["market_slug"] == "btc-above-100k"

    def test_context_200_with_null_fields(self, client, db):
        log = _make_trade_log()
        insert_trade(db, "ctx_trade_2", log)
        resp = client.get("/api/trade-log/ctx_trade_2/context")
        assert resp.status_code == 200
        body = resp.json()
        assert body["hypothesis_ids"] == []
        assert body["narrative_bias"] is None
        assert body["learner_weights"] is None

    def test_context_404_unknown(self, client):
        resp = client.get("/api/trade-log/unknown-id/context")
        assert resp.status_code == 404


class TestPaperPositionContextFields:
    """Verify PaperPosition serializes/deserializes context fields."""

    def test_roundtrip_with_context(self):
        from executor.paper_position_tracker import PaperPosition

        pos = PaperPosition(
            trade_id="t1", market_id="m1", direction="YES", size=10.0,
            entry_odds=0.55, entry_time=1700000000.0,
            time_horizon_sec=300, time_in_trade_exit_sec=120,
            price_below=0.45, price_above=0.75,
            expected_cost_bps=50.0, setup_id="odds_lag",
            order_intent="MAKER_LIMIT", gas_usd=0.01,
            hypothesis_ids='["odds_lag"]',
            narrative_bias=0.65,
            learner_weights_snapshot='{"ta": 1.0, "narrative": 0.0, "learner": 0.0}',
        )
        h = pos.to_redis_hash()
        assert h["hypothesis_ids"] == '["odds_lag"]'
        assert h["narrative_bias"] == "0.65"
        assert h["learner_weights_snapshot"] == '{"ta": 1.0, "narrative": 0.0, "learner": 0.0}'

        restored = PaperPosition.from_redis_hash(h)
        assert restored.hypothesis_ids == '["odds_lag"]'
        assert restored.narrative_bias == 0.65
        assert restored.learner_weights_snapshot == '{"ta": 1.0, "narrative": 0.0, "learner": 0.0}'

    def test_backward_compat_no_context(self):
        from executor.paper_position_tracker import PaperPosition

        old_hash = {
            "trade_id": "t1", "market_id": "m1", "direction": "YES",
            "size": "10.0", "entry_odds": "0.55", "entry_time": "1700000000.0",
            "time_horizon_sec": "300", "time_in_trade_exit_sec": "120",
            "price_below": "0.45", "price_above": "0.75",
            "expected_cost_bps": "50.0", "setup_id": "odds_lag",
            "order_intent": "MAKER_LIMIT", "gas_usd": "0.01",
        }
        pos = PaperPosition.from_redis_hash(old_hash)
        assert pos.hypothesis_ids is None
        assert pos.narrative_bias is None
        assert pos.learner_weights_snapshot is None
