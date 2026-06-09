"""Offline pre-live validation harness for the HL Exit Engine (SPEC-009 S11).

Monte-Carlo risk-of-ruin, walk-forward backtest, per-archetype expectancy, and a
rule-based pre-live gate. Pure-Python, HL-track only (no `contracts`, no Redis,
no live path). The gate certifies bounded risk-of-ruin + positive out-of-sample
expectancy BEFORE Story 06 lifts live enforcement.
"""
