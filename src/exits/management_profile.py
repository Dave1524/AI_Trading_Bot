"""ManagementProfile — a strategy's declared exit behaviour (North Star M0.5).

The exit half of the strategy contract: which stop style the engine should run
(``trail`` legacy / ``ratchet`` DoopieCash, see ``stop_styles.py``) and which
TP-split scheme to scale out with (``tp_split_policy.py``; None = legacy single
net target). Strategies declare a profile per setup_id in their config's
``management_profiles`` dict; it rides the Signal onto the wire as JSON and is
consumed by the risk agent's planners.

Pure domain — no Redis, no agents. ``management_profile_from`` is fail-safe
(garbage → None = legacy behaviour); profiles never raise into a trading path.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from exits.stop_styles import STOP_STYLE_TRAIL, normalize_stop_style
from exits.tp_split_policy import TPSplitPolicy, tp_split_policy_from


@dataclass(frozen=True)
class ManagementProfile:
    """Stop style + TP split scheme; the default instance == legacy engine behaviour."""

    stop_style: str = STOP_STYLE_TRAIL
    tp_split: TPSplitPolicy | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "stop_style": self.stop_style,
            "tp_split": self.tp_split.to_dict() if self.tp_split else None,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict())


def management_profile_from(value: object) -> ManagementProfile | None:
    """Resolve a config/wire value to a profile; None means legacy at every hop.

    Accepts a ``to_dict`` payload, its JSON string, or an existing profile.
    Fail-safe: anything unknown or malformed returns None; an unknown stop
    style inside an otherwise valid payload normalizes to ``trail``.
    """
    if isinstance(value, ManagementProfile):
        return value
    if isinstance(value, str):
        return _from_json(value)
    if isinstance(value, dict):
        return _from_dict(value)
    return None


def _from_json(raw: str) -> ManagementProfile | None:
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return _from_dict(payload) if isinstance(payload, dict) else None


def _from_dict(d: dict[str, Any]) -> ManagementProfile | None:
    if "stop_style" not in d and "tp_split" not in d:
        return None
    return ManagementProfile(
        stop_style=normalize_stop_style(d.get("stop_style")),
        tp_split=tp_split_policy_from(d.get("tp_split")),
    )


def resolve_management_profile(config: dict, setup_id: str) -> ManagementProfile | None:
    """Per-strategy profile from the strategy config's ``management_profiles`` dict."""
    profiles = config.get("management_profiles")
    if not isinstance(profiles, dict):
        return None
    return management_profile_from(profiles.get(setup_id))
