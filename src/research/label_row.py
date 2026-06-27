"""One net-of-fee labeled training row (RESEARCH-001 §3 S2 artifact).

Research-only (§9). The S2 feature matrix the meta-labeler trains on: the entry-time
feature snapshot (the live serve vector) plus the triple-barrier outcome — the
net-of-fee label ``y`` and its ``[t0_ms, t1_ms]`` window (carried so CPCV can purge
overlapping samples downstream). ``to_dict`` is the JSONL schema.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_VARIANT = "bt_trackA"


@dataclass(frozen=True)
class LabeledRow:
    """A labeled primary-signal entry: entry-time features + net-of-fee outcome."""

    features: dict          # entry-time OnlineFeatureEngine snapshot (the serve vector)
    y: int                  # 1 iff net_r > 0 (clears the 12 bps round trip), else 0
    t0_ms: int              # entry bar exchange_ts — label window start
    t1_ms: int              # exit bar exchange_ts — label window end (CPCV purge boundary)
    symbol: str
    side: str               # "LONG" | "SHORT"
    setup_id: str
    regime: str             # TRENDING | RANGE | VOLATILE | unknown (entry-time)
    entry_px: float
    stop_px: float
    target_px: float | None
    gross_r: float          # side-signed (exit - entry) / r_dist
    net_r: float            # gross_r - cost_r
    cost_r: float           # round_trip_bps/1e4 × entry/r_dist
    exit_reason: str        # stop_hit | target_hit | time_stop
    bars_held: int
    complete: bool          # False = censored (data ran out before any barrier)
    variant: str = DEFAULT_VARIANT

    def to_dict(self) -> dict:
        """The JSONL row schema — one compact object per labeled entry."""
        return {
            "features": self.features,
            "y": self.y,
            "t0_ms": self.t0_ms,
            "t1_ms": self.t1_ms,
            "symbol": self.symbol,
            "side": self.side,
            "setup_id": self.setup_id,
            "regime": self.regime,
            "entry_px": self.entry_px,
            "stop_px": self.stop_px,
            "target_px": self.target_px,
            "gross_r": self.gross_r,
            "net_r": self.net_r,
            "cost_r": self.cost_r,
            "exit_reason": self.exit_reason,
            "bars_held": self.bars_held,
            "complete": self.complete,
            "variant": self.variant,
        }
