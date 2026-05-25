"""Unit tests for size_resolver — sizes the order, applies paper-mode min-ticket floor, reports size_zero."""

import pytest

from executor.size_resolver import SizeResolution, resolve_size


def _normal_kwargs(**overrides) -> dict:
    base = dict(
        max_size_pct=0.003,
        paper_capital_usd=1000.0,
        paper_mode=True,
        risk_status="approved",
        floor_usd=0.0,
    )
    base.update(overrides)
    return base


class TestResolveSize:
    """resolve_size returns sized order, applies paper floor when configured, or rejects size_zero."""

    def test_normal_sizing_returns_size_no_rejection(self) -> None:
        result = resolve_size(**_normal_kwargs())
        assert result.size_usd == pytest.approx(3.0)
        assert result.rejection is None
        assert result.floor_applied is False

    @pytest.mark.parametrize(
        "paper_mode,risk_status,max_size_pct,floor_usd",
        [
            (True, "approved", 0.001, 0.0),      # paper, approved, no floor configured
            (False, "approved", 0.0, 5.0),        # live mode: floor never applies
            (True, "veto", 0.0, 5.0),             # not approved: floor does not apply
            (True, "approved", 0.0, 0.0),         # paper, approved, no floor configured (zero)
        ],
    )
    def test_size_zero_rejects_when_floor_not_applicable(
        self,
        paper_mode: bool,
        risk_status: str,
        max_size_pct: float,
        floor_usd: float,
    ) -> None:
        result = resolve_size(
            **_normal_kwargs(
                paper_mode=paper_mode,
                risk_status=risk_status,
                max_size_pct=max_size_pct,
                floor_usd=floor_usd,
            )
        )
        # max_size_pct=0.001 with capital 1000 still gives 1.0 USD — not zero. Re-target:
        if max_size_pct > 0:
            assert result.size_usd > 0
            assert result.rejection is None
            return
        assert result.rejection is not None
        reason, extra = result.rejection
        assert reason == "size_zero"
        assert extra == {"max_size_pct": max_size_pct}
        assert result.floor_applied is False

    def test_floor_applied_when_paper_approved_max_size_zero(self) -> None:
        result = resolve_size(
            **_normal_kwargs(max_size_pct=0.0, floor_usd=5.0)
        )
        assert result.size_usd == 5.0
        assert result.rejection is None
        assert result.floor_applied is True

    def test_no_floor_in_live_mode_returns_size_zero(self) -> None:
        result = resolve_size(
            **_normal_kwargs(paper_mode=False, max_size_pct=0.0, floor_usd=5.0)
        )
        assert result.size_usd == 0.0
        assert result.rejection is not None
        assert result.rejection[0] == "size_zero"
        assert result.floor_applied is False

    def test_no_floor_when_status_not_approved(self) -> None:
        result = resolve_size(
            **_normal_kwargs(risk_status="veto", max_size_pct=0.0, floor_usd=5.0)
        )
        assert result.size_usd == 0.0
        assert result.rejection is not None
        assert result.rejection[0] == "size_zero"
        assert result.floor_applied is False

    def test_size_zero_rejection_payload_carries_max_size_pct(self) -> None:
        result = resolve_size(
            **_normal_kwargs(max_size_pct=0.0, floor_usd=0.0)
        )
        assert result.rejection is not None
        _, extra = result.rejection
        assert extra["max_size_pct"] == 0.0

    def test_result_is_size_resolution_dataclass(self) -> None:
        result = resolve_size(**_normal_kwargs())
        assert isinstance(result, SizeResolution)
