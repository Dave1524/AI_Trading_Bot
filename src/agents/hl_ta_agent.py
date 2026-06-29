"""HLTAAgent — reads features from Redis, evaluates strategies, publishes signals."""

from __future__ import annotations

import json
import logging
import time

from agents.base import BaseAgent
from agents.concerns import (
    HeartbeatPublisher,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from agents.staleness_gate import is_data_fresh
from allocator.config import AllocationConfig
from config.schema import GlobalConfig
from monitoring.metrics import MetricsEmitter
from redis_layer.client import RedisClient
from redis_layer.keys import hl_allocator_config, hl_closed_candles, hl_executor_positions, hl_features, hl_features_interval, hl_risk_feedback
import strategy.plugins  # noqa: F401 — registers all plugins as a side effect
from strategy import Signal, publish_signal
from strategy.feedback import FEEDBACK_WINDOW_SEC, compute_feedback_threshold
from strategy.registry import build_enabled
from venues.hyperliquid.config import HLConfig

logger = logging.getLogger("polyscalper.agents.hl_ta")


def _strategy_interval(strategy: object) -> str:
    """Return the bar_interval declared on a strategy's meta (default '1m').

    Checks the instance attribute first (allows test mocks to set meta on the
    instance without polluting the MagicMock class), then falls back to the class
    attribute set by the @register decorator.  Validates that meta is a real
    StrategyMeta so auto-created MagicMock attributes do not masquerade as metas.
    """
    from strategy.meta import StrategyMeta
    # Instance attribute first (mocks), then class attribute (production @register)
    meta = getattr(strategy, "meta", None)
    if not isinstance(meta, StrategyMeta):
        return "1m"
    return meta.bar_interval or "1m"


class HLTAAgent(BaseAgent):
    """HL Technical Analysis agent — strategies + signal publishing.

    Reads feature snapshots from hl:features:{symbol}:latest (written by HLDataPipelineAgent).
    Evaluates strategies on each new bar (detected by updated_ts_ms change).
    Publishes signals to hl:signals:{symbol} stream.

    Position sizing is NOT done here — placeholder size from strategy.
    Sizing is done by the consumer (monolith Mode C, or Risk agent in Phase 4).
    """

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        strategy_config: dict,
    ) -> None:
        super().__init__("hl_ta", config, redis_client)
        self._hl_config = hl_config
        self._strategy_config = strategy_config

        # Per-symbol strategy instances (stateful — persist across cycles)
        self._strategies: dict[str, list] = {}

        # Change detection: last-processed updated_ts_ms per symbol (1m path)
        self._last_processed_ts: dict[str, int] = {}
        # Change detection for HTF intervals: (symbol, interval) → ts
        self._last_processed_ts_htf: dict[tuple[str, str], int] = {}

        # Metrics
        self._metrics: MetricsEmitter | None = None

        sys_cfg = config.system
        self._heartbeat = HeartbeatPublisher(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            status_callback=lambda: self._status,
            interval_sec=sys_cfg.heartbeat_interval_sec,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._safe_state = SafeStateManager(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._redis_health = RedisHealthGuard(
            agent_name=self.name,
            redis_client=self.redis_client,
            base_delay_sec=sys_cfg.redis_reconnect_base_delay_sec,
            max_delay_sec=sys_cfg.redis_reconnect_max_delay_sec,
        )
        self._sync_loop = SyncCycleLoop(
            agent_name=self.name,
            shutdown_event=self._shutdown_event,
            run_cycle=self.run_cycle,
            interval_sec_callable=self._get_cycle_interval_sec,
            safe_state=self._safe_state,
            redis_health=self._redis_health,
            running_callback=lambda: self._running,
            pause_resume_callbacks=(self._pause, self._resume),
        )

    def _get_cycle_interval_sec(self) -> float:
        """1-second cadence for responsive bar-close detection."""
        return 1.0

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize(self) -> None:
        """Create per-symbol strategy instances and init metrics."""
        try:
            for symbol in self._hl_config.symbols:
                # Fresh instances per symbol — strategies are stateful (rolling windows).
                self._strategies[symbol] = build_enabled(self._strategy_config)
                self._last_processed_ts[symbol] = 0
                for interval in ("1h", "4h", "1d"):
                    # Seed the change-detect cursor from any HTF snapshot already in
                    # Redis at init (the startup HTF backfill output). This is the A3
                    # skip-backlog pattern: a snapshot present BEFORE the TA agent
                    # initializes is replayed history, so we mark it processed and the
                    # first live evaluation is the NEXT live close — no phantom signal
                    # on the 256 backfilled bars. A snapshot that appears LATER (a live
                    # bar close) has a strictly greater ts and fires normally.
                    self._last_processed_ts_htf[(symbol, interval)] = (
                        self._seed_htf_cursor(symbol, interval)
                    )
                # Warm stateful strategies (e.g. EWMAC's 256-bar slow EWMA) from the
                # closed-candle sorted set the data pipeline already populated. This
                # lifts the warmup guard on startup so the first live 1d bar can emit
                # a signal instead of waiting ~256 live trading days.
                warmup_bars = self._read_htf_warmup_bars(symbol, "1d")
                if warmup_bars:
                    for strat in self._strategies[symbol]:
                        strat.seed_rolling_state(warmup_bars)
                    logger.info(
                        "[hl_ta] seeded %d 1d warmup bars into %d strategies for %s",
                        len(warmup_bars),
                        len(self._strategies[symbol]),
                        symbol,
                    )
            strategy_count = len(next(iter(self._strategies.values()), []))
            self._metrics = MetricsEmitter(self.redis_ops)
            logger.info(
                "[hl_ta] Initialized with symbols=%s, strategies=%d per symbol",
                self._hl_config.symbols,
                strategy_count,
            )
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def _read_htf_warmup_bars(self, symbol: str, interval: str) -> list[tuple[int, float]]:
        """Return (open_ts_ms, close) pairs from the backfill sorted set, oldest-first.

        The data pipeline's _backfill_htf() populates hl:closed_candles:{symbol}:{interval}
        before the TA agent initializes. Reading it here lets seed_rolling_state() warm
        stateful strategies (e.g. EWMAC's 256-bar slow EWMA) without waiting months for
        live bars to accumulate. Best-effort: any failure returns [] (cold start).
        """
        try:
            raw_pairs = self.redis_ops.sorted_set_range(
                hl_closed_candles(symbol, interval), "-inf", "+inf"
            )
            if not raw_pairs:
                return []
            result = []
            for member, score in raw_pairs:
                try:
                    candle = json.loads(member)
                    result.append((int(score), float(candle["close"])))
                except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                    continue
            return result
        except Exception:
            logger.warning(
                "[hl_ta] warmup bars read failed for %s %s; cold start", symbol, interval
            )
            return []

    def _seed_htf_cursor(self, symbol: str, interval: str) -> int:
        """Return the updated_ts_ms of the HTF snapshot present at init, else 0.

        A snapshot already in Redis when the TA agent initializes is the startup
        backfill's replayed history (the data pipeline backfills synchronously in its
        own _initialize, which starts first). Seeding the cursor to its ts prevents a
        phantom signal on the backfilled bars. Fail-safe: a missing/malformed snapshot
        returns 0 (cold start — the first live close fires, as before A3).
        """
        raw = self.redis_ops.string_get(hl_features_interval(symbol, interval))
        if not raw:
            return 0
        try:
            return int(json.loads(raw).get("updated_ts_ms", 0) or 0)
        except (json.JSONDecodeError, TypeError, ValueError):
            return 0

    def _read_allocation(self) -> AllocationConfig:
        """Read hl:allocator:current_config; fail-safe to the floor config.

        WI-7: TA reads the SAME published key Risk reads so both see an identical
        active set without re-deriving regime logic here.  AllocationConfig.from_json
        returns the floor (is_active → True for everything) on a missing key or any
        parse/validation error, which guarantees TA is NEVER silenced by a missing
        allocator config (fail-open — the deadlock-avoidance guarantee).
        """
        try:
            raw = self.redis_ops.string_get(hl_allocator_config())
        except Exception:
            logger.warning("[hl_ta] allocator config read failed; using floor", exc_info=True)
            return AllocationConfig.floor()
        return AllocationConfig.from_json(raw)

    def run_cycle(self) -> None:
        """Read feature snapshots; evaluate strategies on new data."""
        if not is_data_fresh(self.redis_ops):
            logger.warning("[hl_ta] Data stale — skipping cycle")
            return
        allocation = self._read_allocation()
        for symbol in self._hl_config.symbols:
            self._run_symbol_1m(symbol, allocation)
            self._run_symbol_htf(symbol, allocation)

    def _run_symbol_1m(self, symbol: str, allocation: AllocationConfig) -> None:
        """Evaluate 1m-bound strategies when the 1m snapshot is new (unchanged path)."""
        raw = self.redis_ops.string_get(hl_features(symbol))
        if not raw:
            return

        features = json.loads(raw)
        updated_ts = features.get("updated_ts_ms", 0) or 0

        # Change detection: skip if already processed this snapshot
        if updated_ts <= self._last_processed_ts.get(symbol, 0):
            return

        self._last_processed_ts[symbol] = updated_ts

        # Story 213 (AGT-03): read Risk → TA feedback at cycle start and derive
        # the effective confidence threshold for this symbol this cycle.
        threshold = self._read_feedback_threshold(symbol)
        # Story 223 (AGT-06): read the open position side once per symbol per
        # cycle so the per-candidate contrarian gate can be computed below.
        open_side = self._read_open_position_side(symbol)

        strats_1m = self._get_strategies_for_interval(symbol, "1m")
        if strats_1m:
            self._evaluate_strategies(symbol, features, threshold, open_side, strats_1m, allocation)

    def _run_symbol_htf(self, symbol: str, allocation: AllocationConfig) -> None:
        """Evaluate HTF strategies on their interval's snapshot when it is new."""
        all_strats = self._strategies.get(symbol, [])
        if not all_strats:
            return

        # Group non-1m strategies by bar_interval and evaluate each group
        for interval, strats in self._group_htf_strategies(all_strats):
            raw = self.redis_ops.string_get(hl_features_interval(symbol, interval))
            if not raw:
                continue
            features = json.loads(raw)
            updated_ts = features.get("updated_ts_ms", 0) or 0
            key = (symbol, interval)
            if updated_ts <= self._last_processed_ts_htf.get(key, 0):
                continue
            self._last_processed_ts_htf[key] = updated_ts
            threshold = self._read_feedback_threshold(symbol)
            open_side = self._read_open_position_side(symbol)
            self._evaluate_strategies(symbol, features, threshold, open_side, strats, allocation)

    def _get_strategies_for_interval(self, symbol: str, interval: str) -> list:
        """Return strategies bound to the given interval for this symbol."""
        return [
            s for s in self._strategies.get(symbol, [])
            if _strategy_interval(s) == interval
        ]

    @staticmethod
    def _group_htf_strategies(strategies: list) -> list[tuple[str, list]]:
        """Return (interval, strategies) pairs for non-1m strategies."""
        groups: dict[str, list] = {}
        for s in strategies:
            iv = _strategy_interval(s)
            if iv != "1m":
                groups.setdefault(iv, []).append(s)
        return list(groups.items())

    def _read_feedback_threshold(self, symbol: str) -> float:
        """Derive the effective confidence threshold from Risk → TA feedback.

        Story 213 (AGT-03). Reads the hl:risk:feedback:{symbol} hash. The base is
        ``self.config.risk.min_confidence_threshold``. If a rejection landed within
        the last FEEDBACK_WINDOW_SEC (60s), the base is raised by one config delta
        (bounded by the config cap) via ``compute_feedback_threshold``; otherwise the
        base is returned unchanged.

        Fail-safe: an empty hash or a malformed ``ts_ms`` returns the base.
        """
        base = self.config.risk.min_confidence_threshold
        feedback = self.redis_ops.hash_get(hl_risk_feedback(symbol))
        if not feedback:
            return base
        try:
            ts_ms = int(feedback["ts_ms"])
        except (KeyError, ValueError, TypeError):
            return base
        if (int(time.time() * 1000) - ts_ms) <= FEEDBACK_WINDOW_SEC * 1000:
            return compute_feedback_threshold(
                base,
                delta=self.config.risk.risk_feedback_threshold_delta,
                cap=self.config.risk.risk_feedback_threshold_cap,
            )
        return base

    def _read_open_position_side(self, symbol: str) -> str | None:
        """Return the open position side ("LONG"/"SHORT") for ``symbol``, else None.

        Story 223 (AGT-06). Reads the shared hl:executor:positions JSON dict
        (written by HLExecutorAgent) and indexes it by ``symbol``. Used to apply a
        contrarian confidence bump when a candidate signal contradicts the open
        position direction.

        Fail-safe: a missing key, empty/malformed JSON, an absent symbol, or a
        missing ``side`` field all return ``None`` (no contrarian bump applied).
        """
        raw = self.redis_ops.string_get(hl_executor_positions())
        if not raw:
            return None
        try:
            positions = json.loads(raw)
            side = positions[symbol]["side"]
        except (json.JSONDecodeError, KeyError, TypeError):
            return None
        if not side:
            return None
        return str(side).upper()

    def _evaluate_strategies(
        self,
        symbol: str,
        features: dict,
        threshold: float,
        open_side: str | None,
        strategies: list | None = None,
        allocation: AllocationConfig | None = None,
    ) -> None:
        """Run strategies for a symbol; publish only the top-confidence signal.

        When more than one strategy fires in a cycle, the signals are ranked and
        only the winner is published to hl:signals:{symbol}; each suppressed
        signal is logged at INFO with its setup_id, the winner's setup_id, and
        the confidence delta. This gives downstream Risk a single, unambiguous
        setup per symbol per cycle (Story 212 / AGT-02).

        strategies: the subset to evaluate; defaults to all per-symbol strategies.
        allocation: WI-7 soft pre-filter. When supplied, signals for setups that
            are not active for this symbol in the published allocator config are
            suppressed BEFORE publication (and the ta_self_suppressed_total counter
            is incremented). FAIL-OPEN: a None allocation (or a floor config) means
            is_active → True for everything, so TA never goes silent due to a
            missing/unparseable allocator config.
        """
        if strategies is None:
            strategies = self._strategies.get(symbol, [])
        if not strategies:
            return

        # WI-7: resolve the allocation here so None is normalised to floor
        # (is_active → True for everything — the fail-open guarantee).
        _alloc: AllocationConfig = allocation if allocation is not None else AllocationConfig.floor()

        ref_px: float = features.get("mark_px") or features.get("oracle_px") or 1.0
        base = self.config.risk.min_confidence_threshold
        contrarian_delta = self.config.risk.contrarian_signal_delta

        # Collect all firing signals first; publication is gated to the winner.
        fired: list[Signal] = []
        for strat in strategies:
            try:
                signal: Signal | None = strat.on_bar(features)
                if signal is None:
                    continue

                # --- WI-7: allocator soft pre-filter -------------------------
                # Mirror the SAME is_active(setup_id, symbol) gate Risk applies
                # so mismatched setups are dropped before they reach the stream
                # rather than being emitted and immediately vetoed downstream.
                # Risk's hard veto is UNCHANGED — this is a SOFT pre-filter.
                # FAIL-OPEN: _alloc defaults to floor when the config is absent
                # or unparseable (is_active → True → nothing suppressed here).
                if not _alloc.is_active(signal.setup_id, symbol=symbol):
                    assert self._metrics is not None
                    self._metrics.increment("ta_self_suppressed_total")
                    logger.info(
                        "TA pre-filter: setup not active for symbol — suppressed "
                        "symbol=%s setup=%s",
                        symbol,
                        signal.setup_id,
                    )
                    continue
                # -----------------------------------------------------------

                # --- Story 213/223 confidence gate --------------------------
                # Risk → TA back-pressure (213): drop signals below the (possibly
                # feedback-raised) threshold before publication. Story 223 (AGT-06)
                # adds a contrarian bump: when this candidate's side contradicts
                # the open position side, the effective gate is the MAX of the
                # feedback threshold and base+contrarian_delta (NOT additive — the
                # 213 and 223 deltas express the same "be more selective now"
                # intent, so taking max keeps the gate bounded). A dropped signal
                # is NOT counted in signals_total and never reaches the Story 212
                # prioritization path below.
                is_contrarian = open_side is not None and signal.side.value != open_side
                if is_contrarian:
                    effective_threshold = max(threshold, base + contrarian_delta)
                else:
                    effective_threshold = threshold
                if signal.confidence < effective_threshold:
                    if is_contrarian:
                        logger.info(
                            "Contrarian signal suppressed: symbol=%s setup=%s "
                            "side=%s confidence=%.2f open_side=%s "
                            "effective_threshold=%.2f contrarian_delta=%.2f",
                            signal.symbol,
                            signal.setup_id,
                            signal.side.value,
                            signal.confidence,
                            open_side,
                            effective_threshold,
                            contrarian_delta,
                        )
                    continue
                # -----------------------------------------------------------

                assert self._metrics is not None
                self._metrics.increment("signals_total")

                # Enrich signal with reference price (no sizing — that's Phase 4 Risk agent)
                signal.price = ref_px
                fired.append(signal)

            except Exception:
                logger.error(
                    "_evaluate_strategies: error in %s for %s",
                    type(strat).__name__,
                    symbol,
                    exc_info=True,
                )

        if not fired:
            return

        if len(fired) == 1:
            self._publish(fired[0], ref_px)
            return

        winner, suppressed = self._select_top_signal(fired)
        self._publish(winner, ref_px)
        for sig in suppressed:
            logger.info(
                "Signal suppressed: symbol=%s setup=%s confidence=%.2f "
                "lost to setup=%s confidence=%.2f delta=%.2f",
                sig.symbol,
                sig.setup_id,
                sig.confidence,
                winner.setup_id,
                winner.confidence,
                winner.confidence - sig.confidence,
            )

    def _select_top_signal(
        self, signals: list[Signal]
    ) -> tuple[Signal, list[Signal]]:
        """Return (winner, suppressed). Rank by confidence desc, then setup_id asc.

        Deterministic and reproducible across runs (tie-break by setup_id
        alphabetical). Precondition: len(signals) >= 1. Does not mutate the
        input list.
        """
        ranked = sorted(signals, key=lambda s: (-s.confidence, s.setup_id))
        return ranked[0], ranked[1:]

    def _publish(self, signal: Signal, ref_px: float) -> None:
        """Publish the winning signal to the stream and emit the debug trace."""
        publish_signal(self.redis_ops, signal)
        logger.debug(
            "Signal: symbol=%s setup=%s side=%s confidence=%.2f price=%.2f",
            signal.symbol,
            signal.setup_id,
            signal.side.value,
            signal.confidence,
            ref_px,
        )

    def _cleanup(self) -> None:
        """Stop heartbeat; no other resources to release."""
        self._heartbeat.stop()
