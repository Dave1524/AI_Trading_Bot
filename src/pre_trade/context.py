"""PreTradeContext and playbook dataclasses for the 9-question framework.

Serialization to/from dict for Redis and JSON. HL track only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    # One-way dependency: stop_engine / target_planner import nothing from here
    # at runtime (they import these dataclasses under their own TYPE_CHECKING).
    from exits.management_profile import ManagementProfile
    from exits.stop_engine import StopPlan
    from exits.target_planner import TargetPlan

# Placeholder / default values for "missing" framework fields (Phase 1)
DEFAULT_NARRATIVE = "unknown"
DEFAULT_TRIGGER = "strategy_on_bar"
DEFAULT_KEY_LEVEL = 0.0
DEFAULT_STOP_LOSS = 0.0
# FTA zone (low, high); (0, 0) means not set
DEFAULT_FTA_ZONE: tuple[float, float] = (0.0, 0.0)


@dataclass
class EntryPlaybook:
    """Entry rules: size, confirmation, scale-in (minimal for Phase 1)."""

    size_pct: float = 0.0
    confirmations: int = 1
    scale_in: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "size_pct": self.size_pct,
            "confirmations": self.confirmations,
            "scale_in": self.scale_in,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> EntryPlaybook:
        if not d:
            return cls()
        return cls(
            size_pct=float(d.get("size_pct", 0.0)),
            confirmations=int(d.get("confirmations", 1)),
            scale_in=bool(d.get("scale_in", False)),
        )


@dataclass
class ExitPlaybook:
    """Exit rules: targets, partials, invalidation (minimal for Phase 1).

    ``tranche_mode`` (M0.1): True ONLY when the target planner materialized a
    TPSplitPolicy ladder — ``targets``/``partials`` are then a priced scale-out
    ladder (fractions of initial size) the executor fills tranche by tranche.
    False keeps the legacy semantics (full close at ``targets[0]``; ``partials``
    historically carried a never-executed advisory fraction). The explicit flag
    prevents a silent semantic flip for legacy signals.
    """

    targets: list[float] = field(default_factory=list)
    partials: list[float] = field(default_factory=list)
    invalidation_price: float = 0.0
    tranche_mode: bool = False
    # M0.3: "" = legacy trail behavior; "ratchet" = DoopieCash manual ratchet
    # (stop moves only on tranche fills). Routed from the management profile (M0.5).
    stop_style: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "targets": list(self.targets),
            "partials": list(self.partials),
            "invalidation_price": self.invalidation_price,
            "tranche_mode": self.tranche_mode,
            "stop_style": self.stop_style,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> ExitPlaybook:
        if not d:
            return cls()
        return cls(
            targets=[float(x) for x in d.get("targets") or []],
            partials=[float(x) for x in d.get("partials") or []],
            invalidation_price=float(d.get("invalidation_price", 0.0)),
            tranche_mode=bool(d.get("tranche_mode", False)),
            stop_style=str(d.get("stop_style", "")),
        )


@dataclass
class PreTradeContext:
    """Structured decision object: all 9 framework fields + metadata.

    Populated before order placement; persisted on HL trade records.
    """

    # Framework fields (9 questions)
    narrative: str
    bias: Literal["bullish", "bearish", "neutral"]
    key_level: float
    setup_type: str
    trigger: str
    fta_zone: tuple[float, float]
    stop_loss: float
    entry_rules: EntryPlaybook
    exit_rules: ExitPlaybook

    # Metadata
    symbol: str
    timeframe: str
    confidence_score: float
    generated_at: str  # ISO datetime
    agent_sources: dict[str, str] = field(default_factory=dict)
    # Phase 1 (HL structural-R) instrumentation: how the live stop/target were
    # derived, for the paper-soak attribution. "" = unset (no plan). stop_basis ∈
    # {atr, structure, strategy_hint}; target_basis ∈ {arithmetic, structure}.
    stop_basis: str = ""
    target_basis: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "narrative": self.narrative,
            "bias": self.bias,
            "key_level": self.key_level,
            "setup_type": self.setup_type,
            "trigger": self.trigger,
            "fta_zone": list(self.fta_zone),
            "stop_loss": self.stop_loss,
            "entry_rules": self.entry_rules.to_dict(),
            "exit_rules": self.exit_rules.to_dict(),
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "confidence_score": self.confidence_score,
            "generated_at": self.generated_at,
            "agent_sources": dict(self.agent_sources),
            "stop_basis": self.stop_basis,
            "target_basis": self.target_basis,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict())

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> PreTradeContext:
        fta = d.get("fta_zone")
        if isinstance(fta, (list, tuple)) and len(fta) >= 2:
            fta_tuple = (float(fta[0]), float(fta[1]))
        else:
            fta_tuple = DEFAULT_FTA_ZONE
        return cls(
            narrative=str(d.get("narrative", DEFAULT_NARRATIVE)),
            bias=_parse_bias(d.get("bias", "neutral")),
            key_level=float(d.get("key_level", DEFAULT_KEY_LEVEL)),
            setup_type=str(d.get("setup_type", "")),
            trigger=str(d.get("trigger", DEFAULT_TRIGGER)),
            fta_zone=fta_tuple,
            stop_loss=float(d.get("stop_loss", DEFAULT_STOP_LOSS)),
            entry_rules=EntryPlaybook.from_dict(d.get("entry_rules")),
            exit_rules=ExitPlaybook.from_dict(d.get("exit_rules")),
            symbol=str(d.get("symbol", "")),
            timeframe=str(d.get("timeframe", "1m")),
            confidence_score=float(d.get("confidence_score", 0.0)),
            generated_at=str(d.get("generated_at", "")),
            agent_sources=dict(d.get("agent_sources") or {}),
            stop_basis=str(d.get("stop_basis", "")),
            target_basis=str(d.get("target_basis", "")),
        )

    @classmethod
    def from_json(cls, s: str) -> PreTradeContext:
        return cls.from_dict(json.loads(s))


def _parse_bias(v: Any) -> Literal["bullish", "bearish", "neutral"]:
    if isinstance(v, str) and v.lower() in ("bullish", "bearish", "neutral"):
        return v.lower()
    return "neutral"


def _coerce_float(value: Any) -> float | None:
    """Float a feature value, or None when absent/None/non-numeric (warmup-safe)."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _key_level_from_structure(side: str, features: dict[str, Any]) -> float:
    """The side-relevant published range level, else the oracle/mark fallback.

    LONG -> range_key_lower (support below); SHORT -> range_key_upper (resistance
    above). Falls back to the legacy ``oracle_px``/``mark_px`` heuristic when the
    structural level is absent or non-positive (warmup), preserving the prior
    behaviour for structure-blind snapshots.
    """
    key = "range_key_lower" if side.upper() == "LONG" else "range_key_upper"
    level = _coerce_float(features.get(key))
    if level is not None and level > 0:
        return level
    return float(features.get("oracle_px") or features.get("mark_px") or DEFAULT_KEY_LEVEL)


def _fta_zone_from_structure(features: dict[str, Any]) -> tuple[float, float]:
    """The no-trade-zone band in price [low + 0.40*span, low + 0.60*span].

    Returns the stub ``DEFAULT_FTA_ZONE`` when range_low/range_high are absent
    (warmup) or degenerate (zero/negative span) — additive, never raising.
    """
    low = _coerce_float(features.get("range_low"))
    high = _coerce_float(features.get("range_high"))
    if low is None or high is None:
        return DEFAULT_FTA_ZONE
    span = high - low
    if span <= 0:
        return DEFAULT_FTA_ZONE
    return (low + 0.40 * span, low + 0.60 * span)


def build_context_from_signal(
    symbol: str,
    setup_id: str,
    side: str,
    confidence: float,
    exchange_ts: int,
    features: dict[str, Any] | None = None,
    stop_plan: "StopPlan | None" = None,
    target_plan: "TargetPlan | None" = None,
    management_profile: "ManagementProfile | None" = None,
) -> PreTradeContext:
    """Build a PreTradeContext from a Signal and optional features (Phase 1 defaults).

    When ``stop_plan`` is provided (Story 02), populate the real protective stop:
    ``stop_loss`` and ``exit_rules.invalidation_price`` are set to
    ``stop_plan.stop_px``. When ``target_plan`` is provided (Story 04), populate
    ``exit_rules.targets`` (net target price) and ``exit_rules.partials`` (the
    partial scale-out fraction as a single-element list — or the full tranche
    ladder, M0.1). When ``management_profile`` is provided (M0.5), stamp the
    strategy's stop style onto the exit rules (M0.3 ratchet selector). Each arg
    is additive: when None, the existing behaviour is unchanged.
    """
    features = features or {}
    # Bias from side: LONG -> bullish, SHORT -> bearish
    bias: Literal["bullish", "bearish", "neutral"] = (
        "bullish" if side.upper() == "LONG" else "bearish" if side.upper() == "SHORT" else "neutral"
    )
    # Key level (Phase 1 structural-R): the side-relevant published range level —
    # support below a LONG (range_key_lower), resistance above a SHORT
    # (range_key_upper) — so the persisted context is structurally truthful. Falls
    # back to oracle/mark when range levels are absent (warmup), unchanged.
    key_level = _key_level_from_structure(side, features)
    # Trigger: placeholder until strategies emit explicit trigger strings
    trigger = DEFAULT_TRIGGER
    # Stop loss: 0 = not set (Phase 1)
    stop_loss = DEFAULT_STOP_LOSS
    # FTA zone (Phase 1 structural-R): the no-trade-zone band in price
    # [low + 0.40*span, low + 0.60*span] when range levels are present; the stub
    # otherwise. Same range data the no-trade-zone veto reads — computed once.
    fta_zone = _fta_zone_from_structure(features)
    # Entry/exit: minimal playbooks
    entry_rules = EntryPlaybook(size_pct=0.0, confirmations=1, scale_in=False)
    exit_rules = ExitPlaybook(targets=[], partials=[], invalidation_price=0.0)

    generated_at = datetime.now(timezone.utc).isoformat()
    agent_sources = {"setup": setup_id, "trigger": "strategy"}

    ctx = PreTradeContext(
        narrative=DEFAULT_NARRATIVE,
        bias=bias,
        key_level=key_level,
        setup_type=setup_id,
        trigger=trigger,
        fta_zone=fta_zone,
        stop_loss=stop_loss,
        entry_rules=entry_rules,
        exit_rules=exit_rules,
        symbol=symbol,
        timeframe="1m",
        confidence_score=confidence,
        generated_at=generated_at,
        agent_sources=agent_sources,
    )
    if stop_plan is not None:
        ctx.stop_loss = stop_plan.stop_px
        ctx.exit_rules.invalidation_price = stop_plan.stop_px
        ctx.stop_basis = stop_plan.basis
    if target_plan is not None:
        _apply_target_plan(ctx.exit_rules, target_plan)
        ctx.target_basis = target_plan.target_basis
    if management_profile is not None:
        ctx.exit_rules.stop_style = management_profile.stop_style
    return ctx


def _apply_target_plan(exit_rules: ExitPlaybook, target_plan: "TargetPlan") -> None:
    """Populate exit targets/partials from a TargetPlan (Story 04, additive).

    M0.1: a plan carrying a TP-split ladder writes the full rung list + per-rung
    fractions and flips ``tranche_mode`` on. A legacy plan keeps the single net
    target (and the historical advisory ``partials``) with ``tranche_mode`` off.
    """
    if target_plan.targets_px:
        exit_rules.targets = list(target_plan.targets_px)
        exit_rules.partials = list(target_plan.tranche_fractions)
        exit_rules.tranche_mode = True
        return
    exit_rules.targets = [target_plan.net_target_1_px]
    if target_plan.partial_size_pct > 0:
        exit_rules.partials = [target_plan.partial_size_pct]
