"""Pre-trade framework gate: completeness scoring and optional blocking.

PreTradeContextValidator validates that PreTradeContext has enough
non-placeholder fields before allowing execution. HL track only.
"""

from __future__ import annotations

from pre_trade.context import (
    DEFAULT_FTA_ZONE,
    DEFAULT_KEY_LEVEL,
    DEFAULT_NARRATIVE,
    DEFAULT_STOP_LOSS,
    DEFAULT_TRIGGER,
    PreTradeContext,
)


# Fields that count as "filled" if not default/placeholder
def _is_filled_narrative(ctx: PreTradeContext) -> bool:
    return bool(ctx.narrative and ctx.narrative.strip() and ctx.narrative != DEFAULT_NARRATIVE)


def _is_filled_bias(ctx: PreTradeContext) -> bool:
    return ctx.bias != "neutral"


def _is_filled_key_level(ctx: PreTradeContext) -> bool:
    return ctx.key_level > 0.0 and ctx.key_level != DEFAULT_KEY_LEVEL


def _is_filled_setup(ctx: PreTradeContext) -> bool:
    return bool(ctx.setup_type and ctx.setup_type.strip())


def _is_filled_trigger(ctx: PreTradeContext) -> bool:
    return bool(ctx.trigger and ctx.trigger.strip() and ctx.trigger != DEFAULT_TRIGGER)


def _is_filled_fta(ctx: PreTradeContext) -> bool:
    return ctx.fta_zone != DEFAULT_FTA_ZONE and (ctx.fta_zone[0] != 0 or ctx.fta_zone[1] != 0)


def _is_filled_stop_loss(ctx: PreTradeContext) -> bool:
    return ctx.stop_loss > 0.0 and ctx.stop_loss != DEFAULT_STOP_LOSS


def _is_filled_entry_rules(ctx: PreTradeContext) -> bool:
    return ctx.entry_rules.size_pct > 0 or ctx.entry_rules.confirmations > 1 or ctx.entry_rules.scale_in


def _is_filled_exit_rules(ctx: PreTradeContext) -> bool:
    return (
        len(ctx.exit_rules.targets) > 0
        or len(ctx.exit_rules.partials) > 0
        or ctx.exit_rules.invalidation_price > 0.0
    )


_COMPLETENESS_CHECKS = [
    _is_filled_narrative,
    _is_filled_bias,
    _is_filled_key_level,
    _is_filled_setup,
    _is_filled_trigger,
    _is_filled_fta,
    _is_filled_stop_loss,
    _is_filled_entry_rules,
    _is_filled_exit_rules,
]


def completeness_count(ctx: PreTradeContext) -> int:
    """Return number of framework fields that are non-default (1–9)."""
    return sum(1 for check in _COMPLETENESS_CHECKS if check(ctx))


def completeness_score(ctx: PreTradeContext) -> float:
    """Return score in [0.0, 1.0] (fraction of 9 fields filled)."""
    return completeness_count(ctx) / 9.0


class PreTradeContextValidator:
    """Validates PreTradeContext against a minimum completeness threshold.

    Config:
        min_completeness_fields: minimum number of non-placeholder fields (1–9). Default 5.
        blocking: if True, validate() returns passed=False when below threshold;
                  if False (LOG-ONLY), always returns passed=True but still returns score and reason.
    """

    def __init__(
        self,
        min_completeness_fields: int = 5,
        blocking: bool = False,
    ) -> None:
        self._min_fields = min(9, max(1, min_completeness_fields))
        self._blocking = blocking

    def validate(self, ctx: PreTradeContext) -> tuple[bool, float, str | None]:
        """Return (passed, score, block_reason).

        block_reason is non-None only when blocking=True and completeness < threshold.
        """
        count = completeness_count(ctx)
        score = completeness_score(ctx)
        if count < self._min_fields:
            reason = f"pre_trade_incomplete:{count}/9 below {self._min_fields}"
            if self._blocking:
                return False, score, reason
            return True, score, reason  # LOG-ONLY: pass but report reason
        return True, score, None
