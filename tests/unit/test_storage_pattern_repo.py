"""Unit tests for storage.pattern_repo."""

import time
import pytest

from storage.database import DatabaseManager
from storage import pattern_repo


@pytest.fixture
def db(tmp_path):
    db_path = str(tmp_path / "test.db")
    manager = DatabaseManager(db_path)
    manager.initialize()
    return manager


@pytest.fixture
def sample_features():
    return {
        "rsi": 0.45,
        "ema_cross": 0.1,
        "volume_ratio": 1.2,
        "atr_pct": 0.5,
        "spread_bps": 3.0,
        "imbalance": 0.55,
        "confidence": 0.65,
        "ev_bps": 80.0,
    }


class TestInsertPattern:
    def test_insert_and_query(self, db, sample_features):
        pattern_repo.insert_pattern(
            db, "t1", "wyckoff_spring", "low",
            sample_features, "WIN", 0.02,
        )
        results = pattern_repo.find_similar_patterns(db, sample_features)
        assert len(results) == 1
        assert results[0]["trade_id"] == "t1"
        assert results[0]["distance"] == pytest.approx(0.0, abs=0.01)


class TestFindSimilarPatterns:
    def test_top_k_ordering(self, db):
        # Insert patterns with varying features
        for i in range(5):
            features = {
                "rsi": 0.5 + i * 0.1,
                "confidence": 0.6,
                "ev_bps": 50.0,
            }
            pattern_repo.insert_pattern(
                db, f"t{i}", "spring", "low", features, "WIN", 0.01,
            )

        query = {"rsi": 0.5, "confidence": 0.6, "ev_bps": 50.0}
        results = pattern_repo.find_similar_patterns(db, query, top_k=3)
        assert len(results) == 3
        # First result should be closest (rsi=0.5)
        assert results[0]["trade_id"] == "t0"

    def test_regime_filter(self, db):
        features = {"rsi": 0.5, "confidence": 0.6}
        pattern_repo.insert_pattern(db, "t1", "spring", "low", features, "WIN", 0.01)
        pattern_repo.insert_pattern(db, "t2", "spring", "high", features, "LOSS", -0.01)

        results = pattern_repo.find_similar_patterns(db, features, regime="low")
        assert len(results) == 1
        assert results[0]["trade_id"] == "t1"


class TestSetupSuccessRates:
    def test_success_rates(self, db):
        for i in range(6):
            outcome = "WIN" if i < 4 else "LOSS"
            pattern_repo.insert_pattern(
                db, f"t{i}", "wyckoff_spring", "low",
                {"rsi": 0.5}, outcome, 0.01 if outcome == "WIN" else -0.01,
            )

        rates = pattern_repo.get_setup_success_rates(db)
        assert len(rates) == 1
        assert rates[0]["total"] == 6
        assert rates[0]["wins"] == 4

    def test_success_rates_by_regime(self, db):
        pattern_repo.insert_pattern(db, "t1", "spring", "low", {"rsi": 0.5}, "WIN", 0.01)
        pattern_repo.insert_pattern(db, "t2", "spring", "high", {"rsi": 0.5}, "LOSS", -0.01)

        rates = pattern_repo.get_setup_success_rates(db, regime="low")
        assert len(rates) == 1
        assert rates[0]["wins"] == 1
