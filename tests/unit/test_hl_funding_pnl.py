"""Funding accrual is ONE concept with ONE owner: ``features/funding.py`` (B2).

Before B2 the concept had two independent implementations whose math disagreed —
live priced the WHOLE hold once, at close, at whatever spot ``funding_rate`` sat
in the feature snapshot at that moment; the harness accrued per bar. On a hold
spanning a rate sign-flip (routine on perps) the two engines disagreed in SIGN.
Plus ``_FUNDING_INTERVAL_HOURS = 8.0`` was redeclared in three modules while
``config/schema.py`` said ``1.0`` — an 8x contradiction in plain sight.

Now: ``accrue_funding_usd`` owns sign convention, the rate-period constant and
the span arithmetic; live accrues INCREMENTALLY per management cycle exactly as
the harness accrues per bar, so a mid-hold sign flip lands in the number; and
``_paper_close_accounting`` reads the accumulated fact instead of recomputing a
terminal guess. The parity test here is the load-bearing one — it is what makes
Phase E's fees+funding reconciliation mean anything (backtest trap #7).
"""

from __future__ import annotations

import json
import time

import fakeredis
import pytest

from agents.hl_executor_agent import HLExecutorAgent, _OpenPosition
from backtest.pipeline_backtester import PipelineBacktester
from backtest.pipeline_backtester import _OpenPosition as _BtPosition
from config.loader import load_config
from config.schema import RedisConfig, ValidationConfig
from domain.types import Side
from features.funding import (
    FUNDING_ACCRUAL_INTERVAL_HOURS,
    FUNDING_RATE_PERIOD_HOURS,
    accrue_funding_usd,
    funding_side_sign,
)
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_trade_log
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig

_NOTIONAL = 50_000.0  # 1.0 BTC at 50k
_RATE = 0.0001        # per-8h HL rate
_HOUR = 3600.0


# --- the owner: sign + magnitude (AC1) -------------------------------------


class TestOwnerSignAndMagnitude:
    @pytest.mark.parametrize(
        ("side", "rate", "expected_sign"),
        [
            (Side.LONG, _RATE, -1.0),    # LONG pays positive funding
            (Side.SHORT, _RATE, 1.0),    # SHORT collects positive funding
            (Side.LONG, -_RATE, 1.0),    # LONG collects negative funding
            (Side.SHORT, -_RATE, -1.0),  # SHORT pays negative funding
        ],
    )
    def test_all_four_sign_combinations(self, side, rate, expected_sign) -> None:
        accrued = accrue_funding_usd(
            side=side, notional_usd=_NOTIONAL, funding_rate=rate,
            elapsed_seconds=FUNDING_RATE_PERIOD_HOURS * _HOUR,
        )
        # One full rate period accrues exactly rate x notional, signed.
        assert accrued == pytest.approx(expected_sign * abs(rate) * _NOTIONAL)

    def test_magnitude_is_rate_times_notional_times_periods(self) -> None:
        two_periods = 2 * FUNDING_RATE_PERIOD_HOURS * _HOUR
        accrued = accrue_funding_usd(
            side=Side.SHORT, notional_usd=_NOTIONAL, funding_rate=_RATE,
            elapsed_seconds=two_periods,
        )
        assert accrued == pytest.approx(2 * _RATE * _NOTIONAL)

    def test_elapsed_scales_linearly(self) -> None:
        one = accrue_funding_usd(
            side=Side.SHORT, notional_usd=_NOTIONAL, funding_rate=_RATE,
            elapsed_seconds=_HOUR,
        )
        two = accrue_funding_usd(
            side=Side.SHORT, notional_usd=_NOTIONAL, funding_rate=_RATE,
            elapsed_seconds=2 * _HOUR,
        )
        assert two == pytest.approx(2 * one)

    def test_notional_scales_linearly(self) -> None:
        f1 = accrue_funding_usd(
            side=Side.SHORT, notional_usd=_NOTIONAL, funding_rate=_RATE,
            elapsed_seconds=_HOUR,
        )
        f2 = accrue_funding_usd(
            side=Side.SHORT, notional_usd=2 * _NOTIONAL, funding_rate=_RATE,
            elapsed_seconds=_HOUR,
        )
        assert f2 == pytest.approx(2 * f1)

    @pytest.mark.parametrize("side_raw", ["LONG", "BUY", Side.LONG])
    def test_long_aliases_share_a_sign(self, side_raw) -> None:
        assert funding_side_sign(side_raw) == -1.0

    @pytest.mark.parametrize("side_raw", ["SHORT", "SELL", Side.SHORT])
    def test_short_aliases_share_a_sign(self, side_raw) -> None:
        assert funding_side_sign(side_raw) == 1.0


class TestOwnerFailSafe:
    @pytest.mark.parametrize(
        ("rate", "elapsed", "notional"),
        [
            (None, _HOUR, _NOTIONAL),    # unknown rate
            (0.0, _HOUR, _NOTIONAL),     # zero rate
            (_RATE, 0.0, _NOTIONAL),     # no elapsed time
            (_RATE, -_HOUR, _NOTIONAL),  # backward clock
            (_RATE, _HOUR, 0.0),         # no notional
        ],
    )
    def test_degenerate_inputs_accrue_nothing(self, rate, elapsed, notional) -> None:
        assert accrue_funding_usd(
            side=Side.LONG, notional_usd=notional, funding_rate=rate,
            elapsed_seconds=elapsed,
        ) == 0.0

    def test_malformed_rate_accrues_nothing(self) -> None:
        assert accrue_funding_usd(
            side=Side.LONG, notional_usd=_NOTIONAL, funding_rate="garbage",
            elapsed_seconds=_HOUR,
        ) == 0.0


# --- one constant (AC4) ----------------------------------------------------


class TestOneConstant:
    def test_no_second_interval_declaration_exists(self) -> None:
        """The 8h rate period and the hourly accrual cadence are DIFFERENT
        quantities; both live in features/funding.py and nowhere else."""
        import pathlib

        offenders = []
        for path in pathlib.Path("src").rglob("*.py"):
            if path.as_posix().endswith("features/funding.py"):
                continue
            for lineno, line in enumerate(path.read_text().splitlines(), 1):
                if (
                    "_FUNDING_INTERVAL_HOURS =" in line
                    or "_FUNDING_PERIODS_PER_DAY =" in line
                    or "FUNDING_RATE_PERIOD_HOURS =" in line
                    or "FUNDING_ACCRUAL_INTERVAL_HOURS =" in line
                ):
                    offenders.append(f"{path}:{lineno}: {line.strip()}")
        assert not offenders, f"second funding-interval declaration(s): {offenders}"

    def test_schema_agrees_with_the_owner(self) -> None:
        assert ValidationConfig().funding_interval_hours == FUNDING_ACCRUAL_INTERVAL_HOURS

    def test_the_two_quantities_are_distinct(self) -> None:
        # HL charges hourly (1/8 of the 8h-quoted rate per hour) — conflating
        # the two is the 8x error the old four-copy layout invited.
        assert FUNDING_RATE_PERIOD_HOURS == 8.0
        assert FUNDING_ACCRUAL_INTERVAL_HOURS == 1.0


# --- live incremental accrual (AC2: the sign-flip regression) --------------


def _executor() -> HLExecutorAgent:
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    hl_config = HLConfig(
        mainnet_api="http://mainnet", testnet_api="http://testnet",
        mainnet_ws="ws://mainnet", testnet_ws="ws://testnet",
        testnet=True, symbols=["BTC"],
    )
    return HLExecutorAgent(load_config(), hl_config, client, {"risk_pct": 0.01})


def _live_position(side: Side = Side.LONG, trade_id: str = "t_fund") -> _OpenPosition:
    return _OpenPosition(
        symbol="BTC", side=side, size=1.0, entry_px=_NOTIONAL,
        filled_ts=time.time(), trade_id=trade_id,
    )


def _set_rate(agent: HLExecutorAgent, rate: float | None) -> None:
    ops = RedisOperations(agent.redis_client)
    feats: dict = {"mark_px": _NOTIONAL, "updated_ts_ms": int(time.time() * 1000)}
    if rate is not None:
        feats["funding_rate"] = rate
    ops.string_set(hl_features("BTC"), json.dumps(feats))


class TestLiveIncrementalAccrual:
    def test_sign_flip_lands_in_the_number(self) -> None:
        """A hold spanning a rate sign-flip accrues the schedule-integrated
        result, NOT final_rate x total_hold. This is the regression that
        distinguishes B2 from the status quo terminal-spot estimate."""
        agent = _executor()
        pos = _live_position(Side.LONG)
        # Hour 1 at +rate: LONG pays.
        _set_rate(agent, _RATE)
        pos.funding_last_accrual_ts = time.time() - _HOUR
        agent._accrue_position_funding(pos)
        # Hours 2-3 at -rate: LONG collects, twice as long.
        _set_rate(agent, -_RATE)
        pos.funding_last_accrual_ts = time.time() - 2 * _HOUR
        agent._accrue_position_funding(pos)
        per_hour = _RATE / FUNDING_RATE_PERIOD_HOURS * _NOTIONAL
        # -1h at +rate, +2h at -rate → net +1 per-hour unit. The terminal-spot
        # estimate would have said final_rate x 3h = +3 units (3x too large);
        # with the flip reversed it would even carry the wrong sign.
        assert pos.funding_usd == pytest.approx(per_hour, rel=1e-2)

    def test_close_reads_the_accumulated_fact(self) -> None:
        """AC5: the close row's funding_usd is the accrued value and net keeps
        the identity net = gross - fee - slippage + funding."""
        agent = _executor()
        ops = RedisOperations(agent.redis_client)
        pos = _live_position(Side.SHORT, trade_id="t_close")
        agent._open_positions["BTC"] = pos
        ops.hash_set(
            hl_trade_log("t_close"),
            {
                "symbol": "BTC", "side": "SHORT", "size": "1.0",
                "fill_px": str(_NOTIONAL), "filled_ts": str(pos.filled_ts),
                "fee_usd": "1.25", "slippage_bps": "3.5",
            },
        )
        _set_rate(agent, _RATE)
        pos.funding_last_accrual_ts = time.time() - 4 * _HOUR
        agent._accrue_position_funding(pos)
        accrued = pos.funding_usd
        assert accrued > 0.0  # SHORT collects positive funding
        agent._close_position("BTC", _NOTIONAL, "target_hit", "")
        row = ops.hash_get(hl_trade_log("t_close"))
        assert float(row["funding_usd"]) == pytest.approx(accrued, rel=1e-2)
        net = float(row["gross_pnl_usd"]) - float(row["fee_usd"]) - float(
            row["slippage_usd"]
        ) + float(row["funding_usd"])
        assert float(row["net_pnl_usd"]) == pytest.approx(net)

    def test_absent_feed_accrues_nothing_and_never_raises(self) -> None:
        """AC6: no funding feed → 0.0, never an exception into the cycle."""
        agent = _executor()
        pos = _live_position()
        _set_rate(agent, None)
        pos.funding_last_accrual_ts = time.time() - _HOUR
        agent._accrue_position_funding(pos)
        assert pos.funding_usd == 0.0

    def test_unknown_rate_leaves_the_clock_so_a_later_rate_covers_the_gap(self) -> None:
        agent = _executor()
        pos = _live_position(Side.SHORT)
        _set_rate(agent, None)
        anchor = time.time() - 2 * _HOUR
        pos.funding_last_accrual_ts = anchor
        agent._accrue_position_funding(pos)
        assert pos.funding_last_accrual_ts == anchor  # clock NOT advanced
        _set_rate(agent, _RATE)
        agent._accrue_position_funding(pos)
        per_hour = _RATE / FUNDING_RATE_PERIOD_HOURS * _NOTIONAL
        assert pos.funding_usd == pytest.approx(2 * per_hour, rel=1e-2)

    def test_funding_survives_publish_and_rehydrate(self) -> None:
        agent = _executor()
        pos = _live_position(Side.SHORT)
        pos.funding_usd = 1.23
        pos.funding_last_accrual_ts = time.time() - 60.0
        payload = agent._position_payload(pos)
        restored = agent._position_from_payload("BTC", payload)
        assert restored is not None
        assert restored.funding_usd == pytest.approx(1.23)
        assert restored.funding_last_accrual_ts == pytest.approx(
            pos.funding_last_accrual_ts
        )


# --- live/harness parity (AC3 — closes backtest trap #7) -------------------


class TestLiveHarnessParity:
    def test_same_schedule_same_hold_same_funding_to_the_cent(self) -> None:
        """Feed both engines one funding schedule; assert ONE number.

        Schedule: three 1h steps at +r, -r, -r on a LONG of 1 BTC at 50k.
        """
        schedule = [(_RATE, _HOUR), (-_RATE, _HOUR), (-_RATE, _HOUR)]

        # Live: per-management-cycle incremental accrual.
        agent = _executor()
        live_pos = _live_position(Side.LONG)
        for rate, span in schedule:
            _set_rate(agent, rate)
            live_pos.funding_last_accrual_ts = time.time() - span
            agent._accrue_position_funding(live_pos)

        # Harness: per-bar accrual, pro-rated by observed spacing.
        from backtest.observed_spacing import ObservedBarSpacing

        bt = PipelineBacktester(config={"taker_fee_bps": 2.5}, capital_usd=10_000.0)
        bt._spacing = ObservedBarSpacing()  # normally seeded by _reset() in run()
        bt_pos = _BtPosition(
            trade_id="bt", symbol="BTC", side=Side.LONG, setup_id="s",
            entry_px=_NOTIONAL, entry_ts_ms=0, size=1.0, initial_stop_px=49_000.0,
            r_distance=1_000.0, stop_px=49_000.0, stop_reason="atr",
            target_px=None, regime="RANGE", risk_pct=0.01, entry_fee=0.0,
            entry_slippage=0.0, breakeven_enabled=False, breakeven_at_r=1.0,
            trail=None,
        )
        ts = 0
        bt._spacing.observe(ts)
        candle = None
        for rate, span in schedule:
            ts += int(span * 1000)
            bt._spacing.observe(ts)
            bt._accrue_funding(bt_pos, candle, {"funding_rate": rate})

        assert bt_pos.funding_usd == pytest.approx(live_pos.funding_usd, abs=0.01)
        # And both equal the owner's schedule integral.
        expected = sum(
            accrue_funding_usd(
                side=Side.LONG, notional_usd=_NOTIONAL, funding_rate=r,
                elapsed_seconds=s,
            )
            for r, s in schedule
        )
        assert live_pos.funding_usd == pytest.approx(expected, rel=1e-2)
        assert bt_pos.funding_usd == pytest.approx(expected)
