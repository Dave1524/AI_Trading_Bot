"""Hyperliquid venue adapters for unified agent interfaces (no Polymarket contracts)."""

from __future__ import annotations

import json
import logging
import time

from adapters.interfaces import ExecutionAdapter, MarketListSource, RiskSource, SignalSource
from adapters.types import OrderResult, RiskDecision, UnifiedOrder, UnifiedPosition, UnifiedSignal
from domain.types import Side
from execution.paper_sim import Order, PaperSim
from redis_layer.keys import (
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_monitoring_metrics,
    hl_signals,
    hl_stream_cursor,
    hl_trade_log,
)
from redis_layer.operations import RedisOperations
from redis_layer.stream_utils import exclusive_stream_start
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_kill_switch import HLKillSwitch
from risk.hl_limits import HLRiskLimits
from venues.hyperliquid.config import HLConfig

logger = logging.getLogger("polyscalper.venues.hyperliquid.adapters")

# Default freshness window for resume-time staleness filtering (ms). Mirrors the
# 30s data-staleness concept used elsewhere on the HL path.
DEFAULT_STALENESS_MS = 30_000
# Real Hyperliquid exchange_ts are epoch milliseconds; values below this are
# synthetic unit-test/adapter timestamps and are NOT age-checkable.
_EPOCH_MS_FLOOR = 1_000_000_000_000


# --- WI-1: durable cursor + staleness primitives (shared by BOTH stream hops) ---


def load_durable_cursor(ops: RedisOperations, consumer: str, symbol: str) -> str | None:
    """Read the persisted last-processed stream id for (consumer, symbol).

    Returns ``None`` when no cursor was ever stored (genuine first run) so the
    caller can fall back to skip-backlog seeding. Fail-safe: a Redis error logs
    and returns ``None`` (treated as first run).
    """
    try:
        val = ops.hash_get_field(hl_stream_cursor(consumer), symbol)
    except Exception as exc:
        logger.warning(
            "[hl_durability] cursor read failed consumer=%s symbol=%s: %s",
            consumer, symbol, exc,
        )
        return None
    if val is None:
        return None
    return val.decode() if isinstance(val, bytes) else str(val)


def save_durable_cursor(
    ops: RedisOperations, consumer: str, symbol: str, entry_id: str
) -> None:
    """Persist the last-processed stream id for (consumer, symbol). Fail-safe."""
    try:
        ops.hash_set(hl_stream_cursor(consumer), {symbol: entry_id})
    except Exception as exc:
        logger.warning(
            "[hl_durability] cursor save failed consumer=%s symbol=%s: %s",
            consumer, symbol, exc,
        )


def is_stream_entry_stale(ts_ms: int, *, staleness_ms: int, now_ms: int) -> bool:
    """True when a stream entry is too old to still be actionable on resume.

    Mirrors the risk agent ``_is_stale_signal`` window semantics:
      * ts <= 0          -> stale (no usable timestamp).
      * ts below the epoch-ms floor -> NOT age-checkable (synthetic unit ts) -> fresh.
      * otherwise        -> stale iff (now - ts) exceeds the freshness window.
    """
    ts = int(ts_ms or 0)
    if ts <= 0:
        return True
    if ts < _EPOCH_MS_FLOOR:
        return False
    return (now_ms - ts) > staleness_ms


def count_resumed_skip(ops: RedisOperations) -> None:
    """Increment the observable signals_resumed_skipped_total counter. Fail-safe."""
    try:
        ops.hash_increment(hl_monitoring_metrics(), "signals_resumed_skipped_total", 1)
    except Exception as exc:
        logger.warning("[hl_durability] resumed-skip metric increment failed: %s", exc)


class HLMarketListSource:
    """Returns configured HL symbols as unified market ids."""

    def __init__(self, hl_config: HLConfig) -> None:
        self._config = hl_config

    def get_active_ids(self) -> list[str]:
        return list(self._config.symbols)


class HLSignalSource:
    """SignalSource for Hyperliquid — reads new signals from hl:signals:{symbol} streams.

    Tracks last-read stream ID per symbol for incremental consumption.
    Each call to get_signals() returns only signals not yet consumed.
    """

    def __init__(
        self,
        redis_ops: RedisOperations,
        symbols: list[str],
        *,
        skip_existing: bool = False,
        consumer: str = "risk",
        staleness_ms: int = DEFAULT_STALENESS_MS,
    ) -> None:
        self._ops = redis_ops
        self._symbols = symbols
        self._consumer = consumer
        self._staleness_ms = int(staleness_ms)
        self._last_ids: dict[str, str] = {s: "0-0" for s in symbols}
        # The resume-time staleness filter applies ONLY to the FIRST drain after a
        # durable resume (skip_existing=True with a persisted cursor). After that
        # first drain, steady-state signals flow through untouched — the downstream
        # risk agent owns real-time staleness rejection (its _is_stale_signal, which
        # counts as rejects_total). Without skip_existing the filter is never armed.
        self._resume_pending: set[str] = set()
        if skip_existing:
            self._seed_cursors()

    def _seed_cursors(self) -> None:
        """WI-1: durable resume + skip-backlog seeding per symbol.

        On (re)start, prefer the DURABLE cursor persisted to Redis: resume
        strictly AFTER the last PROCESSED id so signals emitted while the engine
        was down are NOT silently lost. A resume-time staleness filter in
        ``get_signals`` then ACK-skips entries too old to still be actionable.

        With NO persisted cursor (genuine first run), fall back to the historical
        skip-backlog behaviour: seed to the latest retained id so a cold start
        does not replay the entire retained stream as fresh risk inputs.
        """
        for symbol in self._symbols:
            durable = load_durable_cursor(self._ops, self._consumer, symbol)
            if durable is not None:
                self._last_ids[symbol] = durable
                # Arm the staleness filter for this symbol's first post-resume drain.
                self._resume_pending.add(symbol)
                logger.info(
                    "[hl_signal_source] Resumed signal cursor %s -> %s (durable)",
                    symbol,
                    durable,
                )
                continue
            try:
                newest = self._ops.stream_rev_range(hl_signals(symbol), count=1)
            except Exception as exc:
                logger.warning(
                    "[hl_signal_source] Could not seed signal cursor for %s: %s",
                    symbol,
                    exc,
                )
                continue
            if not newest:
                continue
            entry_id = newest[0][0]
            if isinstance(entry_id, bytes):
                entry_id = entry_id.decode()
            self._last_ids[symbol] = entry_id
            save_durable_cursor(self._ops, self._consumer, symbol, entry_id)
            logger.info(
                "[hl_signal_source] Seeded signal cursor %s -> %s (skip backlog, first run)",
                symbol,
                entry_id,
            )

    def get_signals(self) -> list[UnifiedSignal]:
        """Read new signal entries from all symbol streams since last call.

        M1 trade intent: strategies write ``stop_px``, ``targets``, and
        ``rationale`` into the ``hl:signals:{symbol}`` stream (see
        ``strategy.base.publish_signal``); this parser surfaces them on
        ``UnifiedSignal`` so the risk agent can prefer a validated hint over its
        own ATR/regime planners (``exits.trade_intent_hints``). Absent fields
        keep the pre-M1 defaults — a legacy producer parses byte-identically —
        and malformed values degrade to those defaults rather than raising
        (fail-safe: a bad hint must never break the trading path).
        """
        signals: list[UnifiedSignal] = []
        now_ms = int(time.time() * 1000)
        for symbol in self._symbols:
            last_id = self._last_ids[symbol]
            start = exclusive_stream_start(last_id)
            entries = self._ops.stream_range(hl_signals(symbol), start=start, end="+")
            # Staleness filter armed only for the first post-resume drain (the backlog
            # that accumulated while the engine was down).
            apply_staleness = symbol in self._resume_pending
            self._resume_pending.discard(symbol)
            for entry_id, fields in entries:
                entry_id_str = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
                f = {
                    (k.decode() if isinstance(k, bytes) else k): (
                        v.decode() if isinstance(v, bytes) else v
                    )
                    for k, v in fields.items()
                }
                # WI-1: advance + persist the cursor for EVERY entry (processed or
                # ACK-skipped) so a restart never re-reads it (off-by-one safe).
                self._last_ids[symbol] = entry_id_str
                save_durable_cursor(self._ops, self._consumer, symbol, entry_id_str)
                # Resume-time staleness filter: a backlog entry older than the
                # freshness window is ACK-skipped (counted), never processed —
                # replaying it would only generate stale paper rejects.
                ts_ms = int(f.get("exchange_ts", 0) or 0)
                if apply_staleness and is_stream_entry_stale(
                    ts_ms, staleness_ms=self._staleness_ms, now_ms=now_ms
                ):
                    count_resumed_skip(self._ops)
                    logger.info(
                        "[hl_signal_source] ACK-skipped stale resume entry %s %s ts=%s",
                        symbol,
                        entry_id_str,
                        ts_ms,
                    )
                    continue
                signals.append(
                    UnifiedSignal(
                        venue="hyperliquid",
                        symbol=f.get("symbol", symbol),
                        direction=f.get("side", "LONG"),
                        confidence=float(f.get("confidence", 0)),
                        price=float(f.get("price", 0)),
                        size=float(f.get("size", 0)),
                        setup_id=f.get("setup_id", ""),
                        timestamp_ms=int(f.get("exchange_ts", 0)),
                        management_profile=f.get("management_profile", ""),
                        stop_px=_parse_stop_px(f.get("stop_px")),
                        targets=_parse_targets(f.get("targets")),
                        rationale=f.get("rationale", ""),
                    )
                )
        return signals


def _parse_stop_px(raw: str | None) -> float | None:
    """Wire stop_px -> float; absent or unparseable -> None (fail-safe)."""
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        logger.warning("[hl_signal_source] Unparseable stop_px %r — dropping hint", raw)
        return None


def _parse_targets(raw: str | None) -> tuple[float, ...]:
    """Wire targets JSON array -> tuple of floats; absent/garbage -> () (fail-safe)."""
    if raw is None:
        return ()
    try:
        return tuple(float(v) for v in json.loads(raw))
    except (TypeError, ValueError):
        logger.warning("[hl_signal_source] Unparseable targets %r — dropping hint", raw)
        return ()


class HLRiskSource:
    """RiskSource — kill switch + daily loss from HL executor state in Redis."""

    def __init__(
        self, redis_ops: RedisOperations, capital_usd: float, risk_config: dict
    ) -> None:
        self._ops = redis_ops
        self._capital_usd = capital_usd
        self._risk_config = risk_config
        self._limits = HLRiskLimits(risk_config)

    def get_risk_state(self) -> RiskDecision:
        ks = HLKillSwitch(self._ops)
        if ks.is_active():
            return RiskDecision(approved=False, reason="kill_switch", max_size=0.0)
        pnl_raw = self._ops.string_get(hl_executor_realized_pnl())
        pnl = float(pnl_raw) if pnl_raw else 0.0
        dl = self._limits.check_daily_loss(pnl, self._capital_usd)
        if not dl.approved:
            return RiskDecision(approved=False, reason=dl.reason, max_size=0.0)
        max_pct = float(self._risk_config.get("max_position_pct", 0.05))
        max_size_usd = self._capital_usd * max_pct
        return RiskDecision(approved=True, reason="ok", max_size=max_size_usd)


class HLExecutionAdapter:
    """ExecutionAdapter for HL paper path — reads positions from executor Redis keys."""

    def __init__(self, redis_ops: RedisOperations, symbols: list[str]) -> None:
        self._ops = redis_ops
        self._symbols = tuple(symbols)
        self._risk_config: dict = {}
        self._capital_usd = 10_000.0
        self._paper = PaperSim()
        self._cb = HLCircuitBreaker(redis_ops, self._risk_config)

    def submit_order(self, order: UnifiedOrder) -> OrderResult:
        if HLKillSwitch(self._ops).is_active():
            return OrderResult(
                filled=False, fill_price=None, size=0.0, reject_reason="kill_switch"
            )
        if self._cb.is_tripped():
            return OrderResult(
                filled=False,
                fill_price=None,
                size=0.0,
                reject_reason="circuit_breaker",
            )
        mid = float(order.price)
        if mid <= 0:
            self._cb.record_reject()
            return OrderResult(
                filled=False, fill_price=None, size=0.0, reject_reason="no_market_data"
            )
        l2 = {"asks": [[mid, 1e9]], "bids": [[mid, 1e9]]}
        try:
            side = Side(order.direction)
        except ValueError:
            side = Side.LONG
        o = Order(market=order.symbol, side=side, size=order.size)
        pr = self._paper.fill(o, l2, oracle_px=mid, mid_px=mid)
        if pr.filled_size > 0.0 and pr.avg_px is not None:
            self._cb.record_successful_order()
            sl_bps = float(pr.slippage_bps) if pr.slippage_bps is not None else 0.0
            self._cb.record_slippage_breach(sl_bps > 50.0)
            trade_id = f"hl_{order.symbol}_{int(time.time() * 1000)}"
            fill_dict = {
                "trade_id": trade_id,
                "symbol": order.symbol,
                "side": side.value,
                "size": str(order.size),
                "fill_px": str(pr.avg_px),
                "slippage_bps": str(sl_bps),
                "reject_reason": "",
                "setup_id": order.signal_id,
                "confidence": "0",
                "exchange_ts": "0",
                "filled_ts": str(time.time()),
                "capital_usd": str(self._capital_usd),
                "pre_trade_blocked": "0",
                "pre_trade_block_reason": "",
            }
            try:
                self._ops.hash_set(hl_trade_log(trade_id), fill_dict)
            except Exception:
                pass
            return OrderResult(
                filled=True,
                fill_price=float(pr.avg_px),
                size=pr.filled_size,
                reject_reason=None,
            )
        self._cb.record_reject()
        return OrderResult(
            filled=False,
            fill_price=None,
            size=0.0,
            reject_reason=pr.reject_reason or "unfilled",
        )

    def cancel_order(self, order_id: str) -> bool:
        return True

    def get_positions(self) -> list[UnifiedPosition]:
        raw = self._ops.string_get(hl_executor_positions()) or "{}"
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        out: list[UnifiedPosition] = []
        for sym, p in data.items():
            if not isinstance(p, dict):
                continue
            out.append(
                UnifiedPosition(
                    venue="hyperliquid",
                    symbol=str(sym),
                    direction=str(p.get("side", "LONG")),
                    size=float(p.get("size", 0)),
                    entry_price=float(p.get("entry_px", 0)),
                    unrealized_pnl=0.0,
                )
            )
        return out
