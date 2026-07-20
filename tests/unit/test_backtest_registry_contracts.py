"""P4/P6: harness coverage is derived from the REGISTRY, not a hand-kept list.

The failure mode this closes: a strategy gets registered, becomes runnable through
``scripts/run_backtest.py``, and quietly acquires the ability to produce promotable
numbers — without anyone ever proving the harness can drive it to a closed trade.
A hand-maintained list of setup_ids cannot catch that, because the person adding
the strategy is the same person who would have to remember to extend the list.

So the universe here is ``registry.list_registered()`` and the config comes from
the canonical runtime-default builder. The contract catalogue
(``tests/unit/backtest_contract_cases.py``) must match that universe EXACTLY —
a missing entry and a stale entry are both CI failures.

P4 also forbids a case that "only proves construction/no exception": every case
must reach an entry, close through the exit policy, and land a journal row whose
accounting is asserted. ``TestEveryRegisteredStrategyClosesATrade`` enforces that
for real, per strategy.
"""

from __future__ import annotations

import os
import sys

import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from scripts import run_backtest as rb_mod  # noqa: E402

import strategy.plugins  # noqa: F401,E402 — registration side effect
from backtest import run_metrics  # noqa: E402
from strategy import registry  # noqa: E402
from tests.unit.backtest_contract_cases import (  # noqa: E402
    CONTRACT_CASES,
    CONTRACT_VARIANT,
    ContractCase,
    run_contract_case,
)

_EXIT_REASONS = {
    "stop_hit",
    "target_hit",
    "ratchet_stop",
    "breakeven_stop",
    "runner_trail_stop",
    "time_stop",
    "end_of_data",
}


def _registered_ids() -> set[str]:
    return {meta.setup_id for meta in registry.list_registered()}


class TestStrategyCliValidation:
    """P6: an unknown or unsupported ``--strategy`` must fail BEFORE a manifest
    (or a network fetch, or a DB write) can happen."""

    def test_unknown_strategy_exits_nonzero_without_touching_the_db(
        self, tmp_path, capsys
    ) -> None:
        db_path = tmp_path / "never_created.db"

        rc = rb_mod.main([
            "--strategy", "hl_definitely_not_registered",
            "--source", "yahoo", "--symbols", "BTC-USD",
            "--start", "2020-01-01", "--end", "2020-01-02",
            "--db", str(db_path),
        ])

        assert rc == 1
        out = capsys.readouterr().out
        assert "hl_definitely_not_registered" in out
        assert not db_path.exists(), "an invalid run must not create a journal database"

    def test_the_error_names_the_registered_alternatives(self, tmp_path, capsys) -> None:
        rb_mod.main([
            "--strategy", "typo_here", "--source", "yahoo", "--symbols", "BTC-USD",
            "--start", "2020-01-01", "--end", "2020-01-02",
            "--db", str(tmp_path / "x.db"),
        ])

        out = capsys.readouterr().out
        for setup_id in sorted(_registered_ids()):
            assert setup_id in out, f"{setup_id} missing from the CLI's guidance"

    def test_a_registered_strategy_passes_validation(self) -> None:
        """The complement — otherwise a validator that rejected EVERYTHING would
        satisfy the two tests above."""
        for setup_id in sorted(_registered_ids()):
            assert rb_mod._validate_strategy(setup_id) is None

    def test_validation_rejects_an_unregistered_id(self) -> None:
        assert rb_mod._validate_strategy("nope") is not None


class TestCatalogueTracksTheRegistry:
    """P4/P6: exact set equality between the registry and the contract catalogue."""

    def test_every_registered_strategy_has_a_contract_case(self) -> None:
        missing = _registered_ids() - {case.setup_id for case in CONTRACT_CASES}

        assert not missing, (
            f"registered but uncovered: {sorted(missing)}. A new strategy must not "
            "become backtestable without an explicit contract case — add one to "
            "tests/unit/backtest_contract_cases.py."
        )

    def test_no_stale_catalogue_entry_survives_deregistration(self) -> None:
        stale = {case.setup_id for case in CONTRACT_CASES} - _registered_ids()

        assert not stale, f"catalogue entries for unregistered strategies: {sorted(stale)}"

    def test_the_catalogue_has_no_duplicate_entries(self) -> None:
        ids = [case.setup_id for case in CONTRACT_CASES]

        assert len(ids) == len(set(ids)), "a duplicated setup_id would mask a missing one"

    def test_a_newly_registered_strategy_fails_as_uncovered(self) -> None:
        """The guard is only worth anything if it actually fires. Registers a
        throwaway strategy, asserts the coverage check goes red, then removes it.

        Mutates the process-global registry, so the cleanup is unconditional —
        a leak here would corrupt every later test in the session.
        """
        from strategy.base import BaseStrategy
        from strategy.meta import StrategyMeta

        setup_id = "hl_contract_probe_temporary"
        meta = StrategyMeta(
            setup_id=setup_id,
            display_name="Contract coverage probe",
            family="probe",
            valid_regimes=frozenset({"RANGE"}),
            capital_pct=0.0,
            management_profile_key="default",
            bar_interval="1d",
        )

        @registry.register(meta)
        class _ProbeStrategy(BaseStrategy):
            def on_bar(self, features):
                return None

        try:
            assert setup_id in _registered_ids()
            uncovered = _registered_ids() - {case.setup_id for case in CONTRACT_CASES}
            # Only that the PROBE is now uncovered — whether anything else is
            # uncovered is the other test's job, and coupling the two here makes
            # this one's failure message misleading.
            assert setup_id in uncovered
        finally:
            registry._REGISTRY.pop(setup_id, None)

        assert setup_id not in _registered_ids()


class TestEveryRegisteredStrategyClosesATrade:
    """P4/P6(c): each case must reach an entry AND close through the exit policy,
    landing a journal row whose accounting is asserted.

    'Constructs without raising' is explicitly NOT sufficient — that is the
    hollow-scenario failure P4 names. Every assertion below is about a real
    closed trade's money.
    """

    @pytest.mark.parametrize("case", CONTRACT_CASES, ids=lambda c: c.setup_id)
    def test_case_produces_a_closed_trade_with_coherent_accounting(
        self, case: ContractCase
    ) -> None:
        outcome = run_contract_case(case)

        assert outcome.closed_trades >= 1, (
            f"{case.setup_id}: the fixture never closed a trade — a contract case "
            "that only proves construction does not satisfy P4"
        )
        assert outcome.rows, f"{case.setup_id}: no journal row persisted"
        for row in outcome.rows:
            assert row["setup_id"] == case.setup_id
            assert row["net_pnl_usd"] is not None
            assert row["net_realized_R"] is not None
            assert row["r_unit"] > 0.0
            assert row["exit_reason"] in _EXIT_REASONS
            assert row["net_realized_R"] < row["realized_R"], (
                f"{case.setup_id}: net must sit below gross — the run charges "
                "fees, so an equal pair means a cost leg stopped being applied"
            )

    @pytest.mark.parametrize("case", CONTRACT_CASES, ids=lambda c: c.setup_id)
    def test_case_reconciles_dollars_against_the_run_metrics_service(
        self, case: ContractCase
    ) -> None:
        """P6(c)'s reconciliation half: the DB-side Σnet_pnl_usd must equal the
        simulator's own equity delta, for every registered strategy."""
        outcome = run_contract_case(case)

        metrics = run_metrics.load_completed_run_metrics(
            outcome.db, outcome.run_id, variant=CONTRACT_VARIANT,
            require_clean_revision=False,
        )
        run_metrics.reconcile(
            metrics,
            final_equity_usd=float(outcome.result.equity_curve.iloc[-1]),
            capital_usd=outcome.capital_usd,
        )

        assert metrics.n_trades == outcome.closed_trades

    @pytest.mark.parametrize("case", CONTRACT_CASES, ids=lambda c: c.setup_id)
    def test_case_config_disposition_comes_from_the_canonical_builder(
        self, case: ContractCase
    ) -> None:
        """P6(b): a case may deviate from the shipped preset only through
        explicitly-named overrides, each carrying a reason."""
        assert case.why.strip(), f"{case.setup_id}: every case must say why it fires"
        for key in case.config_overrides:
            assert key in case.override_reasons, (
                f"{case.setup_id}: override {key!r} has no recorded reason"
            )


class TestSourceModeCoverage:
    """P4: every supported source mode is covered at the adapter/preset level.

    Not a claim that each mode has been replayed end-to-end here — it is a claim
    that each mode RESOLVES to a preset, and that the archive preset differs from
    the OHLC one in exactly the two ways that matter for cost honesty and gate
    fidelity. A new ``--source`` choice without a preset disposition fails here.
    """

    def test_the_two_source_default_tables_stay_in_step(self) -> None:
        """``_SOURCE_CHOICES`` is DERIVED from ``_DEFAULT_INTERVAL``, so asserting
        those two agree would be a tautology that pins nothing. The real invariant
        is between the two independently-maintained dicts: a source added to one
        and forgotten in the other is selectable but has no variant tag."""
        assert set(rb_mod._DEFAULT_INTERVAL) == set(rb_mod._DEFAULT_VARIANT)

    def test_every_cli_source_choice_resolves_to_a_usable_preset(self) -> None:
        for source in sorted(_source_choices()):
            args = _cli_args(source=source)
            config = rb_mod._build_config(args, rb_mod._DEFAULT_INTERVAL[source])

            assert config["taker_fee_bps"] is not None, source
            assert "require_microstructure_gates" in config, source

    def test_archive_runs_the_gates_on_with_recorded_l2_unlike_ohlc(self) -> None:
        """The one fidelity question the archive answers that OHLC cannot."""
        archive = rb_mod._build_config(_cli_args(source="archive"), "1m")
        ohlc = rb_mod._build_config(_cli_args(source="yahoo"), "1d")

        assert archive["require_microstructure_gates"] is True
        assert ohlc["require_microstructure_gates"] is False

    def test_archive_pays_the_honest_round_trip_while_ohlc_zeroes_slippage(self) -> None:
        archive = rb_mod._build_config(_cli_args(source="archive"), "1m")
        ohlc = rb_mod._build_config(_cli_args(source="yahoo"), "1d")

        assert float(archive["slippage_bps"]) > 0.0
        assert float(ohlc["slippage_bps"]) == 0.0
        archive_round_trip = 2.0 * (archive["taker_fee_bps"] + archive["slippage_bps"])
        assert archive_round_trip == pytest.approx(12.0)


def _source_choices() -> set[str]:
    return set(rb_mod._SOURCE_CHOICES)


def _cli_args(*, source: str):
    import argparse

    return argparse.Namespace(
        strategy="hl_v_reversal",
        source=source,
        symbols="BTC",
        start="2020-01-01",
        end="2020-01-02",
        interval=None,
        data_dir="data/raw",
        capital=10_000.0,
        taker_fee_bps=None,
        slippage_bps=None,
        variant=None,
        gates_off=False,
        exit_style="ratchet",
        db="unused.db",
        report=False,
    )
