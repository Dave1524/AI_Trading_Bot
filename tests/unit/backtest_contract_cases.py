"""P4/P6 backtest contract catalogue — one deterministic case per registered strategy.

Test data and test machinery. NOT production strategy metadata, and never imported
by ``src/``: nothing here describes how a strategy SHOULD behave, only a synthetic
event stream that provably drives it through entry → management → exit.

Each case must earn its place. ``test_backtest_registry_contracts`` refuses a case
that merely constructs a strategy without raising — P4 names that explicitly as
insufficient — so every entry below has to reach a real closed trade with real
money in ``hl_trade_journal``.

Two strategies genuinely cannot fire from a candle-only stream, and their cases
say so in ``why`` rather than working around it:
  * ``hl_breakout`` reads ``spread_bps``, which only ``L2Book`` events populate;
  * ``hl_funding_carry`` reads ``funding_rate``, which only ``OI`` events populate.
Neither gate is bypassed by ``require_microstructure_gates=False``. Their cases
interleave the corresponding events — which is exactly the "archive-only gates
require L2/OI input" allowance in P4, made concrete.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from backtest.pipeline_backtester import PipelineBacktester, default_backtest_config
from domain.events import OI, Candle, L2Book
from domain.types import Timeframe
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager

CONTRACT_VARIANT = "bt_contract"
CONTRACT_CAPITAL_USD = 10_000.0


@dataclass(frozen=True)
class ContractCase:
    """One registered strategy's deterministic backtest contract.

    ``config_overrides`` deviates from the canonical preset only where the case
    documents WHY in ``override_reasons`` — the coverage test asserts every
    override key has a reason, so a silently-tuned fixture cannot pass.
    """

    setup_id: str
    build_events: Callable[[], Sequence[Any]]
    why: str
    config_overrides: dict[str, Any] = field(default_factory=dict)
    override_reasons: dict[str, str] = field(default_factory=dict)


@dataclass
class ContractOutcome:
    """What one contract case actually produced — the assertion surface."""

    db: DatabaseManager
    run_id: str
    closed_trades: int
    rows: list
    result: Any
    capital_usd: float


class _StaticSource:
    """Minimal ``BacktestDataSource``: replays a fixed, in-memory event list."""

    def __init__(self, events: Sequence[Any]) -> None:
        self._events = events

    def events(self):
        return iter(self._events)


def contract_config(case: ContractCase) -> dict[str, Any]:
    """The canonical OHLC preset plus this case's named overrides (P6(b)).

    ``vol_atr_percentile`` is raised for every case so the relative-spike VOLATILE
    path cannot fire on an engineered series — the same determinism lever the
    shipped e2e fixture uses, not a per-strategy tweak.
    """
    config = {
        **default_backtest_config(),
        "vol_atr_percentile": 101.0,
        **case.config_overrides,
    }
    return config


def run_contract_case(case: ContractCase) -> ContractOutcome:
    """Replay one case end-to-end and hand back everything worth asserting on.

    Uses an in-memory SQLite database: offline, isolated, and incapable of
    touching the canonical ``data/hl_trading.db``.
    """
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    backtester = PipelineBacktester(
        config=contract_config(case),
        capital_usd=CONTRACT_CAPITAL_USD,
        variant=CONTRACT_VARIANT,
    )
    result = backtester.run(case.setup_id, _StaticSource(case.build_events()), db=db)
    return ContractOutcome(
        db=db,
        run_id=backtester.run_id,
        closed_trades=backtester.closed_trades,
        rows=journal_repo.get_journal_entries(db),
        result=result,
        capital_usd=CONTRACT_CAPITAL_USD,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Shared synthetic-market builders
# ─────────────────────────────────────────────────────────────────────────────

# Day-aligned so 5m/15m/1h/1d bucket boundaries land on exact multiples of the
# candle spacing. An unaligned base shifts every HTF warmup count by a few bars
# and makes these fixtures quietly sensitive to the constant.
BASE_TS_MS = 1_577_836_800_000  # 2020-01-01T00:00:00Z
SPACING_MS = 60_000


def candle(index: int, open_px: float, high: float, low: float, close: float,
           *, volume: float = 10.0) -> Candle:
    return Candle(
        exchange_ts=BASE_TS_MS + index * SPACING_MS,
        market="BTC",
        timeframe=Timeframe.M1,
        open=open_px,
        high=high,
        low=low,
        close=close,
        volume=volume,
        trades=0,
    )


def flat_candle(index: int, close: float, *, spread: float = 0.4,
                volume: float = 10.0) -> Candle:
    """A bar centred on ``close`` — the workhorse for warmup series."""
    return candle(index, close, close + spread, close - spread, close, volume=volume)


def _book(index: int, mid: float, *, spread_bps: float = 1.0, imbalance: float = 0.7) -> L2Book:
    """A one-level book quoting a tight spread around ``mid``."""
    half_spread = mid * spread_bps / 10_000.0 / 2.0
    return L2Book(
        exchange_ts=BASE_TS_MS + index * SPACING_MS,
        market="BTC",
        bids=[[mid - half_spread, 10.0 * imbalance]],
        asks=[[mid + half_spread, 10.0 * (1.0 - imbalance)]],
    )


def _oi(index: int, funding_rate: float, *, mark: float) -> OI:
    return OI(
        exchange_ts=BASE_TS_MS + index * SPACING_MS,
        market="BTC",
        open_interest=1000.0,
        funding_rate=funding_rate,
        mark_px=mark,
        oracle_px=mark,
    )


def warmup_closes(count: int, *, start: float = 100.0, step: float = 0.5) -> list[float]:
    """A steady uptrend long enough to warm the feature engine.

    The risk layer needs ``atr_1m`` (14 bars) before any stop plan resolves, and
    the structural features most cases read need 61 (range_*) or ~71 (atr_5m).
    """
    return [start + i * step for i in range(count)]


# ─────────────────────────────────────────────────────────────────────────────
# Per-strategy cases
# ─────────────────────────────────────────────────────────────────────────────


def _v_reversal_events() -> list[Candle]:
    """110 warmup bars, a clean V, then a bar that pierces the V-trough stop.

    The shipped end-to-end shape (``test_backtest_pipeline_e2e``): the strategy
    enters on the 3-bar impulse out of the trough and sets its protective stop
    just below it, so the final bar resolves through the exit policy.
    """
    closes = warmup_closes(110)
    closes += [152.5, 150.5, 148.5]  # monotonic descent into the trough
    closes += [150.5, 152.5, 154.5]  # impulse out — entry on the last
    candles = [flat_candle(i, c) for i, c in enumerate(closes)]
    candles.append(candle(len(candles), 154.5, 154.5, 140.0, 142.0))
    return candles


def _oscillating_range(count_cycles: int, start_index: int = 0) -> list[Candle]:
    """A stable 90–110 band — enough cycles to warm ``RollingRangeLevels`` (61 bars).

    Both range-aware strategies need a real range to exist before they can place
    price within it, and an oscillation (rather than a drift) keeps ``range_high``
    / ``range_low`` stationary while it warms.
    """
    band = (110.0, 105.0, 100.0, 95.0, 90.0, 95.0, 100.0, 105.0)
    return [
        flat_candle(start_index + offset, close)
        for offset, close in enumerate(band * count_cycles)
    ]


def _sustained_trend(count: int, *, start: float = 100.0, step: float = 1.5) -> list[Candle]:
    """A clean directional run.

    150 bars is the binding number for the two EMA-cross strategies, and it is a
    5m-aggregation constraint rather than a 1m one: ``ema21_5m`` needs 21 five-
    minute bars, i.e. ~105 one-minute candles, before it is non-None at all. At
    90 bars both strategies silently never fire — the snapshot key is simply
    absent, and nothing raises.
    """
    return [flat_candle(i, start + i * step) for i in range(count)]


V_REVERSAL_CASE = ContractCase(
    setup_id="hl_v_reversal",
    build_events=_v_reversal_events,
    why=(
        "A monotonic 3-bar descent followed by a 3-bar up impulse is the V the "
        "detector looks for; the final bar's low pierces the trough-derived stop, "
        "closing through the exit policy."
    ),
)


def _range_reversion_events() -> list[Candle]:
    """A warmed 90–110 range, then price parked at its low (``range_pct`` <= 0.20)."""
    candles = _oscillating_range(9)
    index = len(candles)
    candles += [flat_candle(index + k, 91.0) for k in range(4)]
    index = len(candles)
    candles.append(candle(index, 91.0, 91.5, 85.0, 86.0))
    return candles


RANGE_REVERSION_CASE = ContractCase(
    setup_id="hl_range_reversion",
    build_events=_range_reversion_events,
    why=(
        "Price sits in the bottom fifth of a warmed rolling range, which is the "
        "LONG fade condition; the closing bar breaks the Level-2 stop below the "
        "range low."
    ),
)


def _trend_continuation_events() -> list[Candle]:
    """A 150-bar uptrend (long enough for ``ema21_5m``), then a sharp reversal."""
    candles = _sustained_trend(150)
    last = 100.0 + 149 * 1.5
    index = len(candles)
    candles.append(flat_candle(index, last + 1.0))
    candles.append(candle(index + 1, last + 1.0, last + 1.2, last - 60.0, last - 55.0))
    candles.append(candle(index + 2, last - 55.0, last - 54.0, last - 70.0, last - 65.0))
    return candles


TREND_CONTINUATION_CASE = ContractCase(
    setup_id="hl_trend_continuation",
    build_events=_trend_continuation_events,
    why=(
        "A sustained trend drives ADX above the trend floor and separates the 5m "
        "EMAs, which is the whole entry condition; the position then rides to the "
        "end of the data."
    ),
)


def _onderbreking_events() -> list[Candle]:
    """Trend, a 3-bar impulse, a strictly counter-trend 2-bar stutter, resumption."""
    candles = _sustained_trend(150)
    base = 100.0 + 149 * 1.5
    index = len(candles)
    for offset, close in enumerate((base + 2, base + 4, base + 6)):   # impulse
        candles.append(flat_candle(index + offset, close))
    index = len(candles)
    for offset, close in enumerate((base + 5, base + 4)):             # stutter
        candles.append(flat_candle(index + offset, close))
    index = len(candles)
    candles.append(flat_candle(index, base + 5.5))                    # resumption
    candles.append(candle(index + 1, base + 5.5, base + 6.0, base - 60.0, base - 55.0))
    candles.append(candle(index + 2, base - 55.0, base - 54.0, base - 70.0, base - 65.0))
    return candles


ONDERBREKING_CASE = ContractCase(
    setup_id="hl_onderbreking",
    build_events=_onderbreking_events,
    why=(
        "The stutter segment is strictly counter-trend and the next bar resumes "
        "the impulse direction — the interruption-then-continuation shape the "
        "detector requires (no stutter means no signal at all)."
    ),
)


def _mean_reversion_events() -> list[Candle]:
    """Tight chop (low ADX, low realized vol), then a dip below VWAP.

    The chop is deliberately narrow: ``atr_1m / price`` must stay under the
    100 bps realized-vol cap, and a wider oscillation trips it (128 bps measured)
    while every other condition reads as satisfied — the failure is silent.
    """
    candles: list[Candle] = []
    for cycle in range(25):
        for close in (100.1, 99.9):
            candles.append(flat_candle(len(candles), close, spread=0.05))
    for _ in range(3):
        candles.append(flat_candle(len(candles), 99.0, spread=0.05))
    candles.append(candle(len(candles), 99.0, 99.2, 96.0, 96.5))
    return candles


MEAN_REVERSION_CASE = ContractCase(
    setup_id="hl_mean_reversion",
    build_events=_mean_reversion_events,
    why=(
        "A ranging ADX plus price stretched more than the z-band below VWAP is "
        "the LONG fade; the closing bar pierces the stop."
    ),
)


def _abrupte_ontsnapping_events() -> list[Candle]:
    """A warmed range, a high-volume break above it, then a retest of the level."""
    candles = _oscillating_range(9)
    index = len(candles)
    candles.append(candle(index, 108.0, 118.0, 107.0, 117.0, volume=100.0))
    candles.append(candle(index + 1, 111.0, 111.5, 110.0, 110.2))
    candles.append(candle(index + 2, 110.2, 110.5, 100.0, 101.0))
    return candles


ABRUPTE_ONTSNAPPING_CASE = ContractCase(
    setup_id="hl_abrupte_ontsnapping",
    build_events=_abrupte_ontsnapping_events,
    why=(
        "The break bar clears the range high on relative volume above the "
        "threshold, and the next bar retests inside the level band — the "
        "break-then-retest pair the strategy records and then acts on."
    ),
)


def _ewmac_events() -> list[Candle]:
    """A long directional run, then a reversal that takes the trailed runner."""
    candles = [flat_candle(i, 100.0 + i * 2.0) for i in range(60)]
    last = 100.0 + 59 * 2.0
    candles.append(candle(60, last, last + 1.0, last - 60.0, last - 55.0))
    return candles


EWMAC_CASE = ContractCase(
    setup_id="hl_ewmac",
    build_events=_ewmac_events,
    why=(
        "A sustained run drives the fast/slow EWMA spread past the forecast "
        "threshold; the reversal bar takes out the Chandelier-trailed runner."
    ),
    config_overrides={"ewmac_fast_span": 8, "ewmac_slow_span": 32},
    override_reasons={
        "ewmac_fast_span": (
            "Shortened purely to keep the fixture small. The strategy hard-gates on "
            "bars_seen >= slow_span, so production spans (64/256) would need a "
            "257-bar fixture to prove the same entry path."
        ),
        "ewmac_slow_span": (
            "Same reason as ewmac_fast_span — the ratio, not the absolute span, is "
            "what the forecast/threshold comparison exercises."
        ),
    },
)


def _breakout_events() -> list[Candle | L2Book]:
    """Volatile bars, then ATR compression — with an L2 book on every bar.

    ``spread_bps`` comes only from ``L2Book`` and is read UNCONDITIONALLY (no
    ``require_microstructure_gates`` bypass), so a candle-only stream can never
    fire this strategy. Interleaving a book is the fixture, not a workaround.
    """
    events: list[Candle | L2Book] = []
    for index in range(90):
        close = 100.0 + (index % 5) * 2.0
        events.append(candle(index, close, close + 3.0, close - 3.0, close))
        events.append(_book(index, close))
    for offset in range(15):
        index = 90 + offset
        events.append(candle(index, 108.0, 108.05, 107.95, 108.0))
        events.append(_book(index, 108.0))
    events.append(candle(105, 108.0, 108.2, 100.0, 101.0))
    events.append(_book(105, 104.0))
    return events


BREAKOUT_CASE = ContractCase(
    setup_id="hl_breakout",
    build_events=_breakout_events,
    why=(
        "ATR compresses below the compression ratio after a volatile stretch while "
        "the book quotes a spread under the cap — the two conditions that gate "
        "entry. Requires L2Book events: spread_bps has no OHLC fallback."
    ),
)


def _funding_carry_events() -> list[Candle | OI]:
    """Candles interleaved with OI events carrying a funding rate.

    ``funding_rate`` reaches the snapshot only via ``OI`` — a candle-only stream
    leaves it None forever and the strategy returns early.
    """
    events: list[Candle | OI] = []
    for index in range(30):
        close = 100.0 + index * 0.1
        events.append(_oi(index, 0.0009, mark=close))
        events.append(flat_candle(index, close))
    events.append(_oi(30, 0.0009, mark=103.0))
    events.append(candle(30, 103.0, 112.0, 102.5, 111.0))
    return events


FUNDING_CARRY_CASE = ContractCase(
    setup_id="hl_funding_carry",
    build_events=_funding_carry_events,
    why=(
        "A positive funding rate makes SHORT the collecting side, and the expected "
        "carry over the hold clears the round-trip cost floor; the rally then "
        "stops the short out."
    ),
    config_overrides={"carry_hold_bars": 1440},
    override_reasons={
        "carry_hold_bars": (
            "The OHLC preset's synthetic_bar_spacing overlay forces "
            "carry_bar_interval_ms to 60_000, which collapses the hold window to "
            "minutes and would demand an absurd ~8%/8h funding rate to clear the "
            "cost gate. Lengthening the hold restores a realistic rate instead of "
            "faking the rate."
        ),
    },
    # The `bar_interval: "1m"` override that used to sit here was a hand-correction
    # for the 1440x funding bug, not a fixture property: the preset declared "1d"
    # while these candles are 60 s apart, and `_accrue_funding` divided by the
    # DECLARED interval ($182.34 against the honest $0.13). PR-28 derives the
    # spacing from the stream, so the case now tests the SHIPPED preset unmodified
    # — which is the point of a contract case. Its removal is load-bearing: put the
    # bug back and this case fails on its own, with no override to mask it.
)


CONTRACT_CASES: tuple[ContractCase, ...] = (
    V_REVERSAL_CASE,
    RANGE_REVERSION_CASE,
    TREND_CONTINUATION_CASE,
    ONDERBREKING_CASE,
    MEAN_REVERSION_CASE,
    ABRUPTE_ONTSNAPPING_CASE,
    EWMAC_CASE,
    BREAKOUT_CASE,
    FUNDING_CARRY_CASE,
)
