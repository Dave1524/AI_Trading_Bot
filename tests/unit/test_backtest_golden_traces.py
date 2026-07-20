"""P7 golden traces: the committed reference run, compared byte-for-byte.

The failure this exists to catch is a SILENT one — a refactor of the exit
resolver, the fee accounting, or the ladder that keeps every behavioural test
green while quietly re-pricing history. Named assertions cannot catch that class,
because the thing that changed is the number nobody thought to assert.

Regenerating is a deliberate act::

    PYTHONPATH=src .venv/bin/python -m tests.unit.test_backtest_golden_traces

Do that ONLY when you intend the fill model to change, and review the resulting
diff line by line — it is a restatement of previously reported results.

The regeneration escape hatch is also why :meth:`test_no_gapped_trace_fills_at_or
_better_than_its_stop` exists: it asserts a SEMANTIC invariant over whatever the
golden file currently says, so a careless regeneration cannot launder an
optimistic fill into the reference data.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.unit.backtest_golden_traces import SCENARIOS, build_traces

GOLDEN_PATH = Path(__file__).with_name("golden") / "backtest_exit_traces.json"

_REGENERATE_HINT = (
    "Golden exit traces changed. If this is intentional, review the diff as a "
    "restatement of past results, then regenerate:\n"
    "  PYTHONPATH=src .venv/bin/python -m tests.unit.test_backtest_golden_traces"
)


def _serialize(traces: list[dict]) -> str:
    return json.dumps(traces, indent=2, sort_keys=True) + "\n"


def test_golden_traces_match_byte_for_byte() -> None:
    assert GOLDEN_PATH.exists(), f"missing golden file: {GOLDEN_PATH}"

    assert _serialize(build_traces()) == GOLDEN_PATH.read_text(encoding="utf-8"), _REGENERATE_HINT


def test_golden_file_covers_every_scenario_in_the_catalogue() -> None:
    """A scenario added to the catalogue but absent from the golden file would
    otherwise silently go unpinned."""
    committed = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    assert [row["scenario"] for row in committed] == [s.name for s in SCENARIOS]


def test_the_golden_run_is_reproducible_within_a_process() -> None:
    """No PER-CALL nondeterminism (uuid, clock, unseeded RNG) reaches a trace.

    Scoped deliberately: two calls in ONE process cannot detect cwd, git state,
    or env, because those are constant for the process's lifetime. Those sources
    are excluded by CONSTRUCTION instead — ``_run_scenario`` drives the
    backtester white-box and emits no run_id, timestamp, or code_revision field
    — not by this assertion. (An earlier docstring claimed it covered git and
    cwd; it never could.)
    """
    assert build_traces() == build_traces()


class TestGoldenDataObeysTheConservativePolicy:
    """Semantic invariants asserted over the COMMITTED data, so regenerating the
    file cannot quietly install an optimistic fill."""

    @pytest.fixture
    def committed(self) -> list[dict]:
        return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

    def test_every_gapped_trace_fills_strictly_worse_than_its_active_stop(
        self, committed: list[dict]
    ) -> None:
        """Compares the CLOSING leg against the stop ACTIVE at exit.

        Not ``exit_px_blended`` vs ``initial_stop_px``: on a ladder the former is
        a VWAP across profitable rungs and the latter is not the level that was
        breached, so that pairing is meaningless (it produced a false failure the
        first time this was written).
        """
        gapped = [row for row in committed if row["assumption_flags"]["adverse_stop_gaps"] > 0]
        assert gapped, "the golden catalogue must exercise adverse stop gaps at all"

        for row in gapped:
            stop, fill = row["stop_px_at_exit"], row["final_leg_fill_px"]
            if row["side"] == "LONG":
                assert fill < stop, f"{row['scenario']}: long gap filled at/above its stop"
            else:
                assert fill > stop, f"{row['scenario']}: short gap filled at/below its stop"

    def test_no_ungapped_stop_trace_fills_away_from_its_stop(
        self, committed: list[dict]
    ) -> None:
        """The complement: a stop exit NOT flagged as gapped must fill exactly AT
        the active stop. Without this, dropping the gap detection entirely would
        leave the test above vacuous (no rows would be flagged, so nothing
        checked) — the exact shape of survivable mutation this pass is meant to
        catch."""
        stop_reasons = {"stop_hit", "ratchet_stop", "breakeven_stop", "runner_trail_stop"}
        ungapped = [
            row
            for row in committed
            if row["exit_reason"] in stop_reasons
            and row["assumption_flags"]["adverse_stop_gaps"] == 0
        ]
        assert ungapped, "the golden catalogue must exercise ungapped stops too"

        for row in ungapped:
            assert row["final_leg_fill_px"] == row["stop_px_at_exit"], row["scenario"]

    def test_every_gapped_single_exit_trace_loses_more_than_one_r(
        self, committed: list[dict]
    ) -> None:
        """A gapped stop with no banked tranche must be WORSE than -1R net.

        -1R is the no-gap, no-cost floor; a gap plus fees can only take it
        further. If any such trace ever reads better than -1R, the fill model has
        drifted back toward optimism.
        """
        for row in committed:
            is_gapped_single = (
                row["assumption_flags"]["adverse_stop_gaps"] > 0 and row["n_exits"] == 1
            )
            if is_gapped_single:
                assert row["net_realized_R"] < -1.0, row["scenario"]

    def test_no_trace_reports_an_impossible_exit_count(self, committed: list[dict]) -> None:
        for row in committed:
            assert row["n_exits"] >= 1, row["scenario"]

    def test_every_stop_that_can_move_has_a_trace_where_it_did(
        self, committed: list[dict]
    ) -> None:
        """``_advance_breakeven`` and ``_advance_trail`` were EACH replaceable by
        a bare ``return`` with the full suite green — no fixture ever enabled
        them, so the golden catalogue could not reach either reason and the
        ``stop_reasons`` set below listed a ``breakeven_stop`` no row carried.

        A stop that never leaves its initial level is precisely the
        deleted-function symptom, so assert the movement, not just the label.
        """
        by_reason: dict[str, list[dict]] = {}
        for row in committed:
            by_reason.setdefault(row["exit_reason"], []).append(row)

        for reason in ("breakeven_stop", "runner_trail_stop"):
            rows = by_reason.get(reason, [])
            assert rows, f"no golden trace reaches {reason} — that path is unpinned"
            for row in rows:
                start, moved = row["initial_stop_px"], row["stop_px_at_exit"]
                assert moved != start, f"{row['scenario']}: {reason} never moved the stop"
                if row["side"] == "LONG":
                    assert moved > start, f"{row['scenario']}: long stop moved the wrong way"
                else:
                    assert moved < start, f"{row['scenario']}: short stop moved the wrong way"

        # TWO different functions emit ``runner_trail_stop``: ``_advance_trail``
        # on a plain position, and ``_advance_ladder_runner`` once a ladder's
        # rungs are exhausted. Requiring only "a runner_trail_stop row exists"
        # let the LADDER row satisfy the check while ``_advance_trail`` was dead
        # — that mutant survived regeneration until this split was added.
        # ``n_exits`` is the structural tell: 1 = no ladder, >1 = banked tranches.
        trailed = by_reason["runner_trail_stop"]
        assert any(row["n_exits"] == 1 for row in trailed), (
            "no NON-ladder trail trace — `_advance_trail` is unpinned even though "
            "`_advance_ladder_runner` covers the same exit_reason"
        )
        assert any(row["n_exits"] > 1 for row in trailed), (
            "no ladder-runner trail trace — `_advance_ladder_runner` is unpinned"
        )

    def test_a_breakeven_stop_lands_exactly_on_entry(self, committed: list[dict]) -> None:
        """The specific claim `_advance_breakeven` makes: the stop becomes the
        ENTRY price. 'Moved somewhere tighter' would also satisfy the test above,
        so pin the destination too."""
        breakeven = [row for row in committed if row["exit_reason"] == "breakeven_stop"]
        assert breakeven, "no breakeven trace to check"

        for row in breakeven:
            assert row["stop_px_at_exit"] == row["entry_px"], row["scenario"]
            # Exiting AT entry is still a loss: the round trip's costs are unrecoverable.
            assert row["net_realized_R"] < 0.0, row["scenario"]

    def test_costs_always_make_net_worse_than_gross(self, committed: list[dict]) -> None:
        """Net R must sit below gross R in every trace — the fee/slippage legs are
        never zero here, so an equal pair would mean a cost leg stopped being
        charged."""
        for row in committed:
            assert row["net_realized_R"] < row["realized_R_gross"], row["scenario"]


def _regenerate() -> None:
    GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_PATH.write_text(_serialize(build_traces()), encoding="utf-8")
    print(f"wrote {GOLDEN_PATH}")


if __name__ == "__main__":
    _regenerate()
