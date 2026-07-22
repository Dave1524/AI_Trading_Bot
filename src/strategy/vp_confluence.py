"""Volume-profile confluence gate — the DoopieCash "structural level" confirmation
the APA plugins each document as their missing piece.

``v_reversal``, ``abrupte_ontsnapping`` and ``onderbreking`` all emit a structural
invalidation level (the V-trough, the broken range level, the interruption
extreme) and all carry a docstring gap for the confluence check they could not yet
make:

  - v_reversal:          "a clean void / retest zone" (confirmation #2)
  - abrupte_ontsnapping: "Volume profile at the retest level"
  - onderbreking:        "Structural S/R level confluence (key levels beyond EMA)"

This module answers the one shared question — does that level sit at the volume
node the pattern requires? — with a single pure predicate, so all three gate
identically (one concept, one owner). Consumes the ``vp_*`` snapshot keys published
by ``features/volume_profile.py``; it never computes a profile itself.

Node roles, relative to the profile POC:
  - LONG  wants support BELOW POC     → ``vp_{arm}_below``
  - SHORT wants resistance ABOVE POC  → ``vp_{arm}_above``
  ``arm`` = ``ARM_HVN`` for a volume shelf that should hold (a retest / a bounce),
  ``ARM_LVN`` for the low-volume "void" a sharp reversal snaps out of.

Fail-open is mandatory, not a nicety. The LVN ("void") arm is ``None`` on most
profiles by construction — a genuine low-volume void is rare (Snag #65) — so an
ABSENT node must never veto: the confirmation is simply unavailable and the plugin
keeps its pre-VP behaviour. Only a node that is PRESENT and too FAR from the level
vetoes — i.e. the pattern printed where the volume structure actively contradicts
it. A confirmation that vetoes on absence would silently disable the strategy it
was meant to sharpen.
"""

from __future__ import annotations

from domain.types import Side

_BPS = 10_000.0

ARM_HVN = "hvn"  # a high-volume shelf that should hold (retest / bounce confluence)
ARM_LVN = "lvn"  # a low-volume "void" a sharp reversal snaps out of

# FP slack so a level sitting exactly on the band edge passes (the docstring's
# inclusive "≤ band"). Without it, summation like ``100.2 - 100.0`` overshoots the
# band by ~1e-15 and a boundary level is spuriously vetoed. Same FP-robustness
# convention the volume-profile POC tie-break uses.
_BAND_REL_TOL = 1e-9


def required_node_px(features: dict, side: Side, arm: str) -> float | None:
    """The volume node ``side`` needs: support (below POC) for a LONG, resistance
    (above POC) for a SHORT. ``arm`` selects ``ARM_HVN`` (shelf) or ``ARM_LVN``
    (void).

    Returns the node price, or ``None`` when that node is absent from the snapshot
    — the common case for the sparse LVN arm, which the caller must fail-open on.
    """
    suffix = "below" if side == Side.LONG else "above"
    return features.get(f"vp_{arm}_{suffix}")


def confluence_band_bps(features: dict, price: float, *, floor_bps: float, k: float) -> float:
    """ATR-fraction confluence tolerance in bps: ``max(floor_bps, k × atr_pct)``.

    Mirrors the abrupte-ontsnapping retest band so the tolerance widens with
    interval volatility — a fixed bps band is far too tight on a 1d bar and would
    veto every daily signal. During ATR warmup (``atr_1m`` None or a bad price) the
    floor governs, so the 1m path is unchanged.
    """
    atr_1m = features.get("atr_1m")
    if atr_1m is None or price <= 0:
        return floor_bps
    atr_pct_bps = float(atr_1m) / price * _BPS
    return max(floor_bps, k * atr_pct_bps)


def level_confluent(level: float | None, node_px: float | None, band_bps: float) -> bool:
    """Whether ``level`` sits within ``band_bps`` of the required ``node_px``.

    Fail-open: a ``None`` node (unavailable — Snag #65 sparsity) or a ``None``
    level (nothing to test) PASSES. A present node vetoes only when the level lies
    outside the band.
    """
    if node_px is None or level is None:
        return True
    band = abs(node_px) * band_bps / _BPS
    return abs(level - node_px) <= band * (1.0 + _BAND_REL_TOL)


def passes_vp_confluence(
    features: dict,
    side: Side,
    level: float | None,
    *,
    arm: str,
    enabled: bool,
    floor_bps: float,
    k: float,
) -> bool:
    """The composed gate the APA plugins call in one line (only ``arm`` differs).

    Returns ``True`` (do not block) when the gate is disabled, when no usable price
    is available to size the band, or when :func:`level_confluent` passes. Returns
    ``False`` only when enabled AND a required node is present AND the structural
    level lies outside the ATR-scaled band. Never raises — an unparseable price
    fails open, matching the condition vocabulary's "incomplete snapshot does not
    trade" contract (here: does not block).
    """
    if not enabled:
        return True
    price = features.get("mark_px")
    if price is None:
        price = features.get("oracle_px")
    if price is None:
        return True  # no price → cannot size the band → fail-open
    try:
        price_f = float(price)
    except (TypeError, ValueError):
        return True  # unparseable price → fail-open
    band_bps = confluence_band_bps(features, price_f, floor_bps=floor_bps, k=k)
    node_px = required_node_px(features, side, arm)
    return level_confluent(level, node_px, band_bps)
