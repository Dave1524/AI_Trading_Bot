"""Pattern memory CRUD for SQLite persistence."""

import logging
import math
import time

from .database import DatabaseManager

logger = logging.getLogger(__name__)


def insert_pattern(
    db: DatabaseManager,
    trade_id: str,
    setup_id: str,
    regime: str | None,
    features: dict[str, float],
    outcome: str,
    pnl_pct: float,
) -> None:
    """Insert a pattern memory row with feature vector and outcome."""
    db.execute(
        """INSERT INTO pattern_memory (
            trade_id, setup_id, regime,
            rsi, ema_cross, volume_ratio, atr_pct,
            spread_bps, imbalance, confidence, ev_bps,
            outcome, pnl_pct, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            trade_id,
            setup_id,
            regime,
            features.get("rsi"),
            features.get("ema_cross"),
            features.get("volume_ratio"),
            features.get("atr_pct"),
            features.get("spread_bps"),
            features.get("imbalance"),
            features.get("confidence"),
            features.get("ev_bps"),
            outcome,
            pnl_pct,
            time.time(),
        ),
    )
    db.commit()


def find_similar_patterns(
    db: DatabaseManager,
    features: dict[str, float],
    regime: str | None = None,
    top_k: int = 10,
    max_age_sec: float | None = None,
) -> list[dict]:
    """Find top-K most similar patterns by Euclidean distance.

    Features are normalized to [0, 1] before distance computation.
    Only considers patterns in the same regime if specified.
    """
    conditions = ["1=1"]
    params: list = []
    if regime is not None:
        conditions.append("regime = ?")
        params.append(regime)
    if max_age_sec is not None:
        conditions.append("timestamp >= ?")
        params.append(time.time() - max_age_sec)

    where = " AND ".join(conditions)
    cursor = db.execute(
        f"SELECT * FROM pattern_memory WHERE {where} ORDER BY timestamp DESC LIMIT 500",
        tuple(params),
    )
    rows = [dict(row) for row in cursor.fetchall()]
    if not rows:
        return []

    # Feature keys for comparison
    feature_keys = ["rsi", "ema_cross", "volume_ratio", "atr_pct", "spread_bps", "imbalance", "confidence", "ev_bps"]

    # Collect all values for normalization
    all_values: dict[str, list[float]] = {k: [] for k in feature_keys}
    for row in rows:
        for k in feature_keys:
            v = row.get(k)
            if v is not None:
                all_values[k].append(v)
    # Add query features
    for k in feature_keys:
        v = features.get(k)
        if v is not None:
            all_values[k].append(v)

    # Min-max normalization ranges
    ranges: dict[str, tuple[float, float]] = {}
    for k, vals in all_values.items():
        if vals:
            mn, mx = min(vals), max(vals)
            ranges[k] = (mn, mx)

    def normalize(val: float | None, key: str) -> float | None:
        if val is None or key not in ranges:
            return None
        mn, mx = ranges[key]
        if mx == mn:
            return 0.5
        return (val - mn) / (mx - mn)

    # Normalize query
    q_norm = {k: normalize(features.get(k), k) for k in feature_keys}

    # Compute distances
    scored = []
    for row in rows:
        dist_sq = 0.0
        n_features = 0
        for k in feature_keys:
            qv = q_norm.get(k)
            rv = normalize(row.get(k), k)
            if qv is not None and rv is not None:
                dist_sq += (qv - rv) ** 2
                n_features += 1
        if n_features > 0:
            distance = math.sqrt(dist_sq / n_features)
        else:
            distance = float("inf")
        scored.append({**row, "distance": distance})

    scored.sort(key=lambda x: x["distance"])
    return scored[:top_k]


def get_setup_success_rates(
    db: DatabaseManager,
    regime: str | None = None,
    since_ts: float | None = None,
) -> list[dict]:
    """Get success rates grouped by setup_id, optionally filtered by regime."""
    conditions = ["outcome IN ('win', 'loss', 'WIN', 'LOSS')"]
    params: list = []
    if regime is not None:
        conditions.append("regime = ?")
        params.append(regime)
    if since_ts is not None:
        conditions.append("timestamp >= ?")
        params.append(since_ts)

    where = " AND ".join(conditions)
    cursor = db.execute(
        f"""SELECT setup_id,
            COUNT(*) as total,
            SUM(CASE WHEN outcome IN ('win', 'WIN') THEN 1 ELSE 0 END) as wins,
            AVG(pnl_pct) as avg_pnl
        FROM pattern_memory WHERE {where}
        GROUP BY setup_id""",
        tuple(params),
    )
    return [dict(row) for row in cursor.fetchall()]
