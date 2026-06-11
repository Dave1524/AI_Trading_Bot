"""Manual-intent contract parsing + risk gate (Phase 3 Slice C).

``parse_manual_intent`` turns raw stream fields into a typed ``ManualIntent``
(None when malformed — never raises). ``validate_manual_intent`` is the
HLRiskLimits-backed gate the executor runs inline: closes / partials / tightens
are risk-reducing by construction; a stop WIDEN needs the knob, a non-halted
system, and a passing daily-loss gate.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from domain.manual_intent import ManualIntent, ManualIntentAction, parse_manual_intent
from domain.types import Side
from risk.hl_limits import HLRiskLimits
from risk.hl_manual_intent_gate import validate_manual_intent


class TestParseManualIntent:
    def test_parses_full_close(self):
        intent = parse_manual_intent(
            {"intent_id": "i1", "action": "close", "ts_ms": "1700000000000"}
        )
        assert intent == ManualIntent(
            intent_id="i1", action=ManualIntentAction.CLOSE, ts_ms=1_700_000_000_000
        )

    def test_parses_partial_close_with_pct(self):
        intent = parse_manual_intent(
            {"intent_id": "i2", "action": "partial_close", "pct": "0.5"}
        )
        assert intent.action is ManualIntentAction.PARTIAL_CLOSE
        assert intent.pct == 0.5

    def test_parses_adjust_stop_and_target(self):
        stop = parse_manual_intent(
            {"intent_id": "i3", "action": "adjust_stop", "stop_px": "49900"}
        )
        target = parse_manual_intent(
            {"intent_id": "i4", "action": "adjust_target", "target_px": "0"}
        )
        assert stop.stop_px == 49_900.0
        assert target.target_px == 0.0

    @pytest.mark.parametrize(
        "fields",
        [
            {},
            {"action": "close"},  # no intent_id
            {"intent_id": "x"},  # no action
            {"intent_id": "x", "action": "self_destruct"},  # unknown action
            {"intent_id": "x", "action": "partial_close", "pct": "half"},  # bad float
        ],
    )
    def test_malformed_returns_none(self, fields):
        assert parse_manual_intent(fields) is None


def _intent(action: ManualIntentAction, **kw) -> ManualIntent:
    return ManualIntent(intent_id="i1", action=action, **kw)


def _validate(intent: ManualIntent, **overrides):
    params = dict(
        side=Side.LONG,
        current_stop_px=49_750.0,
        mark_px=50_200.0,
        candidate_stop_px=0.0,
        halted=False,
        widen_allowed=False,
        limits=HLRiskLimits({}),
        realized_pnl_usd=0.0,
        capital_usd=10_000.0,
    )
    params.update(overrides)
    return validate_manual_intent(intent, **params)


class TestValidateManualIntent:
    def test_close_approved(self):
        assert _validate(_intent(ManualIntentAction.CLOSE)).approved

    def test_no_position_rejected(self):
        decision = _validate(_intent(ManualIntentAction.CLOSE), side=None)
        assert not decision.approved
        assert decision.reason == "no_position"

    def test_mark_unavailable_rejected(self):
        decision = _validate(_intent(ManualIntentAction.CLOSE), mark_px=None)
        assert not decision.approved
        assert decision.reason == "mark_unavailable"

    @pytest.mark.parametrize("pct", [0.0, 1.0, 1.5, -0.25])
    def test_partial_close_invalid_pct_rejected(self, pct):
        decision = _validate(_intent(ManualIntentAction.PARTIAL_CLOSE, pct=pct))
        assert not decision.approved
        assert decision.reason == "invalid_pct"

    def test_partial_close_approved_even_while_halted(self):
        decision = _validate(
            _intent(ManualIntentAction.PARTIAL_CLOSE, pct=0.5), halted=True
        )
        assert decision.approved

    def test_close_approved_while_halted(self):
        assert _validate(_intent(ManualIntentAction.CLOSE), halted=True).approved

    def test_stop_tighten_approved(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=49_900.0),
            candidate_stop_px=49_900.0,
        )
        assert decision.approved

    def test_stop_tighten_approved_while_halted(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=49_900.0),
            candidate_stop_px=49_900.0,
            halted=True,
        )
        assert decision.approved

    def test_stop_widen_rejected_by_default(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=49_000.0),
            candidate_stop_px=49_000.0,
        )
        assert not decision.approved
        assert decision.reason == "stop_widen_blocked"

    def test_stop_widen_rejected_while_halted_even_when_allowed(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=49_000.0),
            candidate_stop_px=49_000.0,
            widen_allowed=True,
            halted=True,
        )
        assert not decision.approved
        assert decision.reason == "halted_risk_reducing_only"

    def test_stop_widen_allowed_passes_daily_loss_gate(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=49_000.0),
            candidate_stop_px=49_000.0,
            widen_allowed=True,
        )
        assert decision.approved

    def test_stop_widen_blocked_when_daily_loss_cap_breached(self):
        # 3% default cap on 10k = 300 USD; realized -400 breaches it.
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=49_000.0),
            candidate_stop_px=49_000.0,
            widen_allowed=True,
            realized_pnl_usd=-400.0,
        )
        assert not decision.approved
        assert decision.reason == "daily_loss_cap"

    def test_stop_crossing_mark_rejected(self):
        # LONG: a stop at/above the mark would fire instantly — reject.
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=50_300.0),
            candidate_stop_px=50_300.0,
        )
        assert not decision.approved
        assert decision.reason == "stop_crosses_mark"

    def test_short_side_widen_detection(self):
        # SHORT: a HIGHER stop is the widen direction.
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=50_800.0),
            side=Side.SHORT,
            current_stop_px=50_500.0,
            candidate_stop_px=50_800.0,
        )
        assert not decision.approved
        assert decision.reason == "stop_widen_blocked"

    def test_setting_stop_on_stopless_position_is_a_tighten(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=50_500.0),
            side=Side.SHORT,
            current_stop_px=0.0,
            candidate_stop_px=50_500.0,
        )
        assert decision.approved

    def test_invalid_stop_rejected(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_STOP, stop_px=0.0),
            candidate_stop_px=0.0,
        )
        assert not decision.approved
        assert decision.reason == "invalid_stop"

    def test_breakeven_beyond_current_stop_rejected(self):
        # Stop already trailed past breakeven — moving back would widen.
        decision = _validate(
            _intent(ManualIntentAction.STOP_BREAKEVEN),
            current_stop_px=50_100.0,
            candidate_stop_px=50_010.0,
        )
        assert not decision.approved
        assert decision.reason == "already_beyond_breakeven"

    def test_breakeven_tighten_approved(self):
        decision = _validate(
            _intent(ManualIntentAction.STOP_BREAKEVEN),
            current_stop_px=49_750.0,
            candidate_stop_px=50_010.0,
        )
        assert decision.approved

    def test_adjust_target_approved(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_TARGET, target_px=51_000.0)
        )
        assert decision.approved

    def test_clear_target_approved(self):
        decision = _validate(_intent(ManualIntentAction.ADJUST_TARGET, target_px=0.0))
        assert decision.approved

    def test_adjust_target_rejected_while_halted(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_TARGET, target_px=51_000.0), halted=True
        )
        assert not decision.approved
        assert decision.reason == "halted_risk_reducing_only"

    def test_target_crossing_mark_rejected(self):
        # LONG: a target at/below the mark would fire instantly — reject.
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_TARGET, target_px=50_100.0)
        )
        assert not decision.approved
        assert decision.reason == "target_crosses_mark"

    def test_negative_target_rejected(self):
        decision = _validate(
            _intent(ManualIntentAction.ADJUST_TARGET, target_px=-1.0)
        )
        assert not decision.approved
        assert decision.reason == "invalid_target"
