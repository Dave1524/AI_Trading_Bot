"""Pure VOLATILE-regime gate for the HL risk pipeline.

ONE responsibility: decide whether a signal should be vetoed or size-reduced
because the RegimeClassifier labelled the symbol VOLATILE. No Redis, no agent
state, no I/O — the agent owns orchestration; this module owns only the decision.

Design fork controlled by the ``volatile_regime_mode`` knob in the risk config:

  veto   — hard reject while regime == VOLATILE (default). Fill analysis of 27
            closed trades shows VOLATILE is the net loser (−0.86R over 7 trades)
            even at SPEC-009's half-size — the relative-vol spike misses the
            absolute ATR lockout, producing wide-stop losses.
  reduce — allow entry but scale size further by ``volatile_size_mult`` (default
            0.5) on top of SPEC-009's widened stop. Conservative alternative if
            the small sample (N=27, one −0.59R trade ≈ 70% of the bucket) turns
            out to be noise.
  off    — gate disabled; regime is not consulted.

Fail-safe: never raises. A missing, None, or unparseable ``regime_json``, or
mode=off, returns None — consistent with the codebase's "do not lock out on
missing data" default.
"""

from __future__ import annotations

from strategy.regime_classifier import REGIME_VOLATILE


def volatile_regime_reason(regime_json: dict | None, config: dict) -> str | None:
    """Return 'volatile_regime_veto' in veto mode when regime is VOLATILE, else None."""
    if _extract_regime(regime_json) != REGIME_VOLATILE:
        return None
    mode = config.get("volatile_regime_mode", "off")
    if mode == "veto":
        return "volatile_regime_veto"
    return None


def volatile_regime_size_factor(regime_json: dict | None, config: dict) -> float | None:
    """Return a size multiplier in reduce mode when regime is VOLATILE, else None.

    The returned value is in (0, 1] and should be multiplied into the computed size
    by the caller. Returns None when no adjustment is needed (non-VOLATILE regime,
    mode is veto or off, or regime data is absent).
    """
    if _extract_regime(regime_json) != REGIME_VOLATILE:
        return None
    mode = config.get("volatile_regime_mode", "off")
    if mode == "reduce":
        return float(config.get("volatile_size_mult", 0.5))
    return None


def _extract_regime(regime_json: dict | None) -> str | None:
    """Pull the 'regime' string from a parsed regime dict; None on missing/non-dict."""
    if not isinstance(regime_json, dict):
        return None
    return regime_json.get("regime")
