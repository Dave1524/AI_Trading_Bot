#!/usr/bin/env python3
"""Diagnose the signal → trade execution chain from Redis.

Follows the path: Pipeline (markets, lifecycle, staleness) → TA (signals) →
Risk (portfolio) → Executor (fuse, consumption rule, place).

Usage (from project root, same Redis as agents):
  python scripts/diagnose_signal_chain.py
  REDIS_URL=redis://redis:6379/0 python scripts/diagnose_signal_chain.py  # from host to Docker Redis
"""

import json
import sys

sys.path.insert(0, "src")

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from redis_layer.keys import (
    pipeline_active_market_ids,
    pipeline_lifecycle,
    system_data_stale,
    risk_portfolio,
    signal_ta,
    signal_narrative,
    executor_last_trade,
)


def main() -> None:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    ops = RedisOperations(client)

    try:
        print("=== Signal → Trade chain (Redis snapshot) ===\n")

        # 1. Pipeline: active markets
        raw_ids = ops.string_get(pipeline_active_market_ids())
        market_ids = []
        if raw_ids:
            try:
                market_ids = json.loads(raw_ids)
                if not isinstance(market_ids, list):
                    market_ids = []
            except (TypeError, json.JSONDecodeError):
                pass
        print(f"1. Pipeline")
        print(f"   pipeline:active_market_ids: {len(market_ids)} markets")
        if not market_ids:
            print("   ⚠ BLOCKER: No market IDs — pipeline may not be publishing (check data_pipeline / Gamma / market_slug_contains).")
        else:
            for i, mid in enumerate(market_ids[:3]):
                short = (mid[:16] + "…") if len(mid) > 16 else mid
                print(f"      [{i}] {short}")
            if len(market_ids) > 3:
                print(f"      ... and {len(market_ids) - 3} more")

        # 2. Pipeline: lifecycle
        raw_lc = ops.string_get(pipeline_lifecycle())
        lc_state = "missing"
        if raw_lc:
            try:
                lc = json.loads(raw_lc)
                lc_state = lc.get("state", "?")
            except (TypeError, json.JSONDecodeError):
                pass
        print(f"   pipeline:lifecycle state: {lc_state}")
        if lc_state == "trading":
            print("   ✓ Lifecycle allows trading.")
        elif lc_state == "transitioning":
            print("   ⚠ BLOCKER: Executor skips when state is 'transitioning' (T-30s: no new orders until next market).")
        elif lc_state != "missing":
            print("   ⚠ BLOCKER: Executor only runs when state is 'trading'.")
        else:
            print("   (no lifecycle key — executor assumes trading allowed)")

        # 3. Data staleness
        stale = ops.string_get(system_data_stale())
        stale_ok = stale != "1"
        print(f"   system:data_stale: {'0 (fresh)' if stale_ok else '1 (stale)'}")
        if not stale_ok:
            print("   ⚠ BLOCKER: Data stale — all agents skip cycles until pipeline marks fresh.")

        # 4. Risk
        risk_data = ops.hash_get(risk_portfolio())
        risk_status = "missing"
        risk_reason = ""
        max_size_pct = 0.0
        if risk_data:
            risk_status = risk_data.get("status", "?")
            risk_reason = risk_data.get("reason", "")
            try:
                max_size_pct = float(risk_data.get("max_size_pct", 0))
            except (TypeError, ValueError):
                pass
        print(f"\n2. Risk")
        print(f"   risk:portfolio status: {risk_status} (max_size_pct={max_size_pct:.6f})")
        if risk_status == "veto":
            print(f"   ⚠ BLOCKER: Risk veto — reason: {risk_reason}")
        elif risk_status == "approved" and max_size_pct == 0:
            print("   ⚠ Likely no orders: size = max_size_pct * paper_capital = 0. Set executor.paper_dev_min_ticket_usd (e.g. 5) for paper warmup to use a min ticket.")
        elif risk_status != "approved" and risk_status != "missing":
            print(f"   Note: reason={risk_reason}")

        # 5. TA signals (sample first 2 markets)
        min_conf = getattr(config.risk, "min_confidence_threshold", 0.58)
        min_buffer_bps = getattr(config.playbook, "min_edge_buffer_bps", 5.0)
        print(f"\n3. TA signals (min_conf={min_conf}, min_edge_buffer_bps={min_buffer_bps})")
        if not market_ids:
            print("   (no markets to check)")
        else:
            for mid in market_ids[:2]:
                short = (mid[:14] + "…") if len(mid) > 14 else mid
                ta_hash = ops.hash_get(signal_ta(mid))
                if not ta_hash:
                    print(f"   {short}: no signal:ta — TA may abstain or not yet written.")
                    continue
                prob = ta_hash.get("probability", "")
                conf = ta_hash.get("confidence", "")
                ev_bps = ta_hash.get("ev_after_costs_bps", "")
                setup = ta_hash.get("setup_id", "")
                try:
                    ev_val = float(ev_bps) if ev_bps else 0.0
                    conf_val = float(conf) if conf else 0.0
                except (TypeError, ValueError):
                    ev_val = 0.0
                    conf_val = 0.0
                pass_consumption = ev_val > min_buffer_bps
                pass_conf = conf_val > min_conf
                print(f"   {short}: prob={prob} conf={conf} ev_after_costs_bps={ev_bps} setup={setup}")
                if not pass_consumption:
                    print(f"      → EV below buffer ({ev_val:.1f} <= {min_buffer_bps}) → executor rejects.")
                if not pass_conf:
                    print(f"      → Confidence below threshold ({conf_val:.3f} <= {min_conf}) → fused abstain.")

        # 6. Executor guards (last trade)
        if market_ids:
            mid = market_ids[0]
            last = ops.string_get(executor_last_trade(mid))
            print(f"\n4. Executor")
            print(f"   executor:last_trade:{mid[:14]}…: {'set (skip this cycle)' if last else 'not set'}")

        # Summary
        print("\n--- Summary ---")
        blockers = []
        if not market_ids:
            blockers.append("No pipeline markets")
        if lc_state == "transitioning":
            blockers.append("Lifecycle transitioning (T-30s — wait for next market)")
        elif lc_state not in ("trading", "missing"):
            blockers.append("Lifecycle not trading")
        if not stale_ok:
            blockers.append("Data stale")
        if risk_status == "veto":
            blockers.append("Risk veto")
        if blockers:
            print("Blockers:", ", ".join(blockers))
        else:
            print("No hard blockers. If still no trades: TA may be writing abstain (no playbook signal),")
            print("or confidence/EV may be below threshold; check agent logs for event=signal_abstain / event=signal_rejected.")
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
