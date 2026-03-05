"""
PolyScalper — Paper Trade Monitor
==================================
Watches Redis in real time and prints the complete decision trail for each
paper trade cycle: signal → risk → entry → settlement.

Usage (from repo root):
    PYTHONPATH=src python scripts/monitor_paper_trades.py [--interval 5] [--log-file logs/paper_monitor.jsonl]

Output columns:
    [ENTRY]       paper position just opened
    [SETTLED]     trade settled — shows outcome, exit reason, P&L
    [OPEN]        position is open, waiting for settlement
    [NO_SIG]      no TA signal for this market this cycle
    [RISK_BLOCK]  risk manager vetoed
    [CYCLE_GUARD] executor already traded this cycle (skipped)
    WARN stale    data staleness flag is set — trading halted
    WARN orphan   position open for > time_horizon_sec * 2.5 (TTL risk)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import redis as redis_lib


# ── formatting helpers ─────────────────────────────────────────────────────

def ts_now() -> str:
    return datetime.now(tz=timezone.utc).strftime("%H:%M:%S")

def fmt_pct(val: str | float | None) -> str:
    if val is None:
        return "—"
    try:
        return f"{float(val) * 100:+.3f}%"
    except (ValueError, TypeError):
        return str(val)

def fmt_odds(val: str | float | None) -> str:
    if val is None:
        return "—"
    try:
        return f"{float(val):.4f}"
    except (ValueError, TypeError):
        return str(val)

def red(s: str) -> str:   return f"\033[31m{s}\033[0m"
def green(s: str) -> str: return f"\033[32m{s}\033[0m"
def yellow(s: str) -> str: return f"\033[33m{s}\033[0m"
def bold(s: str) -> str:  return f"\033[1m{s}\033[0m"


# ── Redis readers ──────────────────────────────────────────────────────────

def get_active_markets(r: redis_lib.Redis) -> list[str]:
    """Return market IDs with any known Redis state."""
    keys = r.keys("market:*:odds")
    ids = []
    for k in keys:
        parts = k.split(":")
        if len(parts) == 3:
            ids.append(parts[1])
    return sorted(ids)

def read_hash(r: redis_lib.Redis, key: str) -> dict[str, str]:
    try:
        return r.hgetall(key) or {}
    except Exception:
        return {}

def read_str(r: redis_lib.Redis, key: str) -> str | None:
    try:
        return r.get(key)
    except Exception:
        return None

def scan_keys(r: redis_lib.Redis, pattern: str) -> list[str]:
    keys = []
    cursor = 0
    while True:
        cursor, batch = r.scan(cursor, match=pattern, count=200)
        keys.extend(batch)
        if cursor == 0:
            break
    return keys


# ── event logger ──────────────────────────────────────────────────────────

class EventLogger:
    def __init__(self, log_file: str | None) -> None:
        self._fh = open(log_file, "a") if log_file else None

    def log(self, event: dict[str, Any]) -> None:
        event["ts"] = ts_now()
        if self._fh:
            self._fh.write(json.dumps(event) + "\n")
            self._fh.flush()

    def close(self) -> None:
        if self._fh:
            self._fh.close()


# ── state tracker ─────────────────────────────────────────────────────────

class MonitorState:
    """Tracks what we've already printed to avoid duplicate lines."""

    def __init__(self) -> None:
        self.seen_positions: dict[str, float] = {}   # market_id → entry_time
        self.seen_trade_logs: set[str] = set()       # trade_id keys already printed
        self.session_stats = defaultdict(int)        # outcome → count


# ── main poll loop ─────────────────────────────────────────────────────────

def poll(
    r: redis_lib.Redis,
    logger: EventLogger,
    state: MonitorState,
    interval: int,
    show_no_sig: bool,
) -> None:
    print(bold(f"\n{'─'*72}"))
    print(bold(f"  PolyScalper Paper Trade Monitor  |  {ts_now()}  |  interval={interval}s"))
    print(bold(f"{'─'*72}\n"))

    stale = read_str(r, "system:data_stale")
    if stale == "1":
        print(yellow("  WARN stale  data staleness flag is SET — executor is halted"))

    markets = get_active_markets(r)
    if not markets:
        print("  (no markets found in Redis — is the stack running?)")
        return

    now = time.time()

    for market_id in markets:
        # ── odds ──────────────────────────────────────────────────────────
        odds = read_hash(r, f"market:{market_id}:odds")
        current_mid = odds.get("mid")

        # ── TA signal ─────────────────────────────────────────────────────
        ta = read_hash(r, f"signal:ta:{market_id}")
        direction = ta.get("direction", "—")
        confidence = ta.get("confidence")
        setup_id = ta.get("setup_id", "—")

        # ── risk ──────────────────────────────────────────────────────────
        risk = read_hash(r, "risk:portfolio")
        risk_status = risk.get("status", "—")

        # ── open paper position ───────────────────────────────────────────
        pos = read_hash(r, f"paper:position:{market_id}")

        # ── trade logs for this market (settled) — stored as hashes ───────
        log_keys = scan_keys(r, f"trade:log:{market_id}:*")

        # Detect new settlements since last poll
        new_logs = [k for k in log_keys if k not in state.seen_trade_logs]

        for log_key in new_logs:
            log = read_hash(r, log_key)
            if not log:
                continue
            outcome = log.get("outcome", "—")    # lowercase: "win" | "loss"
            pnl = log.get("pnl_pct")
            exit_code = log.get("exit_reason_code", "—")  # lowercase: "filled_tp" etc.
            trade_id = log_key.split(":", 2)[-1] if ":" in log_key else log_key
            direction_logged = log.get("direction", "—")
            setup_logged = log.get("setup_id", "—")

            is_win = outcome == "win"
            colour = green if is_win else red
            pnl_str = colour(fmt_pct(pnl))
            print(
                f"  {ts_now()}  {bold('[SETTLED]')}  {market_id:<30}  "
                f"dir={direction_logged}  "
                f"pnl={pnl_str}  reason={colour(exit_code)}  "
                f"setup={setup_logged}  mid={fmt_odds(current_mid)}"
            )
            logger.log({
                "event": "SETTLED", "market_id": market_id, "trade_id": trade_id,
                "outcome": outcome, "pnl_pct": pnl, "exit_reason_code": exit_code,
                "direction": direction_logged, "setup_id": setup_logged,
            })
            state.seen_trade_logs.add(log_key)
            state.session_stats[outcome] += 1

        # Detect new open positions
        if pos:
            entry_time = float(pos.get("entry_time", 0))
            if market_id not in state.seen_positions:
                print(
                    f"  {ts_now()}  {bold(yellow('[ENTRY]'))}  {market_id:<30}  "
                    f"dir={pos.get('direction','—')}  "
                    f"entry_odds={fmt_odds(pos.get('entry_odds'))}  "
                    f"setup={pos.get('setup_id','—')}  "
                    f"horizon={pos.get('time_horizon_sec','—')}s"
                )
                logger.log({
                    "event": "ENTRY", "market_id": market_id,
                    "direction": pos.get("direction"), "entry_odds": pos.get("entry_odds"),
                    "setup_id": pos.get("setup_id"), "trade_id": pos.get("trade_id"),
                })
                state.seen_positions[market_id] = entry_time
            else:
                # Already logged — check for orphan
                age = now - entry_time
                horizon = int(pos.get("time_horizon_sec", 300))
                if age > horizon * 2.5:
                    print(yellow(
                        f"  {ts_now()}  WARN orphan  {market_id}  "
                        f"open for {age:.0f}s (expected TTL {horizon*2}s)"
                    ))
        else:
            # Position cleared — remove from seen so re-entry is detected
            state.seen_positions.pop(market_id, None)

        # Signal status (only when no open position and no new log)
        if not pos and not new_logs:
            if not ta:
                status = "[NO_SIG]"
            elif risk_status != "approved":
                status = f"[RISK_BLOCK status={risk_status}]"
            else:
                status = (
                    f"[NO_SIG] conf={fmt_pct(confidence)} "
                    f"dir={direction} setup={setup_id}"
                )
            # Optional noise filter: hide pure NO_SIG lines if caller requested it.
            if not show_no_sig and status.startswith("[NO_SIG]"):
                continue
            print(f"  {ts_now()}  {status:<55}  {market_id}  mid={fmt_odds(current_mid)}")

    # ── session summary ────────────────────────────────────────────────────
    wins = state.session_stats.get("win", 0)
    losses = state.session_stats.get("loss", 0)
    total = wins + losses
    wr = f"{wins/total*100:.1f}%" if total else "—"
    print(
        f"\n  Session: {bold(str(total))} settled  "
        f"{green(str(wins))} WIN / {red(str(losses))} LOSS  "
        f"win_rate={bold(wr)}\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper trade monitor")
    parser.add_argument("--interval", type=int, default=5, help="Poll interval in seconds")
    parser.add_argument("--log-file", type=str, default=None, help="JSONL log file path")
    parser.add_argument("--host", type=str, default="localhost")
    parser.add_argument("--port", type=int, default=6379)
    parser.add_argument(
        "--hide-no-sig",
        action="store_true",
        help="Do not print [NO_SIG] lines (only show entries, settlements, and risk blocks)",
    )
    args = parser.parse_args()

    r = redis_lib.Redis(host=args.host, port=args.port, decode_responses=True)
    logger = EventLogger(args.log_file)
    state = MonitorState()

    print(f"Connecting to Redis at {args.host}:{args.port}  (Ctrl-C to stop)")
    try:
        r.ping()
    except Exception as e:
        print(f"ERROR: cannot connect to Redis — {e}")
        sys.exit(1)

    try:
        while True:
            poll(r, logger, state, args.interval, show_no_sig=not args.hide_no_sig)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nMonitor stopped.")
    finally:
        logger.close()


if __name__ == "__main__":
    main()
