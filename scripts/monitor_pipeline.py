"""
PolyScalper Pipeline Monitor
=============================================================
Continuously polls Redis and logs the full decision flow:

  Data Pipeline  →  TA Signal  →  Risk  →  Executor  →  Trade Log

Usage:
  # From repo root:
  PYTHONPATH=src python scripts/monitor_pipeline.py [--interval 10] [--log-file logs/monitor.log]

Flags printed next to each market:
  [SIG]  TA signal present with direction
  [NO_SIG]  no TA signal / abstain
  [CONSUMED] already traded this cycle (cycle guard active)
  [CONF_LOW] confidence below threshold
  [EV_LOW]   EV below min_buffer
  >>> TRADE  trade placed this cycle

Anomaly detection:
  WARN  burst — multiple trades for same market within cycle window
  WARN  stale — data stale flag is set
  WARN  no_trades — no trades in last 15 minutes
  WARN  lifecycle_stuck — lifecycle state unchanged for >10 min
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

# Allow running from repo root: PYTHONPATH=src
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import redis as redis_lib


# ── helpers ────────────────────────────────────────────────────────────────

def ts_str(epoch: float | None) -> str:
    if epoch is None:
        return "—"
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%H:%M:%S")


def ago(epoch: float | None, now: float) -> str:
    if epoch is None:
        return "—"
    secs = now - epoch
    if secs < 60:
        return f"{secs:.0f}s ago"
    return f"{secs/60:.1f}m ago"


def fmt_pct(val: str | float | None) -> str:
    if val is None:
        return "—"
    try:
        return f"{float(val)*100:.2f}%"
    except (ValueError, TypeError):
        return str(val)


def redis_connect(host: str = "localhost", port: int = 6379) -> redis_lib.Redis:
    return redis_lib.Redis(host=host, port=port, decode_responses=True)


# ── Redis readers ──────────────────────────────────────────────────────────

def read_lifecycle(r: redis_lib.Redis) -> dict:
    raw = r.get("pipeline:lifecycle")
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


def read_stale(r: redis_lib.Redis) -> str:
    return r.get("system:data_stale") or "?"


def read_risk(r: redis_lib.Redis) -> dict:
    return r.hgetall("risk:portfolio") or {}


def read_active_market_ids(r: redis_lib.Redis) -> list[str]:
    raw = r.get("pipeline:active_market_ids")
    if not raw:
        return []
    try:
        return json.loads(raw)
    except Exception:
        return []


def read_ta_signal(r: redis_lib.Redis, market_id: str) -> dict:
    return r.hgetall(f"signal:ta:{market_id}") or {}


def read_cycle_guard(r: redis_lib.Redis, market_id: str) -> bool:
    """True if market is already traded this cycle."""
    return r.exists(f"executor:last_trade:{market_id}") > 0


def read_agent_heartbeats(r: redis_lib.Redis) -> dict[str, dict]:
    agents = ["data_pipeline", "ta", "risk", "executor", "narrative", "learner", "strategist"]
    result = {}
    for agent in agents:
        raw = r.get(f"system:health:{agent}")
        if raw:
            try:
                result[agent] = json.loads(raw)
            except Exception:
                result[agent] = {"raw": raw}
        else:
            result[agent] = None
    return result


def read_recent_trades(r: redis_lib.Redis, since_sec: float = 900) -> list[dict]:
    """Return trade logs from the last since_sec seconds."""
    now = time.time()
    cutoff = now - since_sec
    trades = []
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor, match="trade:log:*", count=200)
        for key in keys:
            # Key format: trade:log:{market_id}:{ts_ms}
            parts = key.split(":")
            if len(parts) >= 4:
                try:
                    ts_ms = int(parts[-1])
                    ts = ts_ms / 1000.0
                    if ts >= cutoff:
                        data = r.hgetall(key)
                        data["_key"] = key
                        data["_ts"] = ts
                        trades.append(data)
                except (ValueError, IndexError):
                    pass
        if cursor == 0:
            break
    trades.sort(key=lambda t: t["_ts"])
    return trades


# ── Anomaly detection ──────────────────────────────────────────────────────

class AnomalyDetector:
    def __init__(self, cycle_sec: int = 300):
        self._cycle_sec = cycle_sec
        self._lifecycle_last_state: str | None = None
        self._lifecycle_state_since: float = time.time()
        self._last_trade_ts: float | None = None

    def check(
        self,
        now: float,
        stale: str,
        lifecycle_state: str,
        recent_trades: list[dict],
    ) -> list[str]:
        warnings = []

        # Data stale
        if stale == "1":
            warnings.append("STALE  data stale flag is set — trading halted")

        # Lifecycle stuck
        if lifecycle_state != self._lifecycle_last_state:
            self._lifecycle_last_state = lifecycle_state
            self._lifecycle_state_since = now
        elif now - self._lifecycle_state_since > 600:
            warnings.append(
                f"LIFECYCLE_STUCK  state '{lifecycle_state}' unchanged for "
                f"{(now - self._lifecycle_state_since)/60:.0f}m"
            )

        # No trades in 15 min (only warn if lifecycle is 'trading')
        if lifecycle_state == "trading" and recent_trades:
            newest = max(t["_ts"] for t in recent_trades)
            self._last_trade_ts = newest
        if lifecycle_state == "trading":
            no_trade_window = 900  # 15 min
            ref = self._last_trade_ts or (now - no_trade_window - 1)
            if now - ref > no_trade_window:
                warnings.append(
                    f"NO_TRADES  no trades in {(now - ref)/60:.0f}m while lifecycle=trading"
                )

        # Burst trading — same market traded >1 time in cycle window
        market_trade_times: dict[str, list[float]] = defaultdict(list)
        for t in recent_trades:
            mid = t.get("market_id", "")
            market_trade_times[mid].append(t["_ts"])
        for mid, times in market_trade_times.items():
            # Find any window of cycle_sec that contains >1 trade
            times_sorted = sorted(times)
            for i, t0 in enumerate(times_sorted):
                window = [t for t in times_sorted[i:] if t - t0 <= self._cycle_sec]
                if len(window) > 1:
                    short_id = mid[-8:]
                    warnings.append(
                        f"BURST  market ...{short_id} had {len(window)} trades "
                        f"within {self._cycle_sec}s window"
                    )
                    break

        return warnings


# ── Renderer ───────────────────────────────────────────────────────────────

def render_snapshot(
    now: float,
    lifecycle: dict,
    stale: str,
    risk: dict,
    heartbeats: dict,
    market_ids: list[str],
    r: redis_lib.Redis,
    recent_trades: list[dict],
    min_conf: float,
    min_buffer_bps: float,
    warnings: list[str],
) -> str:
    lines: list[str] = []
    sep = "─" * 72

    lines.append(sep)
    lines.append(f"  PolyScalper Monitor  {ts_str(now)} UTC")
    lines.append(sep)

    # ── System health ──
    lc_state = lifecycle.get("state", "?")
    lc_market = (lifecycle.get("current_market_id") or "none")[-12:]
    lc_res = lifecycle.get("resolution_time")
    lc_res_in = f"{(lc_res - now)/60:.1f}m" if lc_res and lc_res > now else "—"

    stale_flag = "STALE ⚠" if stale == "1" else "fresh"

    lines.append(
        f"  Lifecycle : {lc_state:<14}  market=...{lc_market}  "
        f"resolves_in={lc_res_in}"
    )
    lines.append(f"  Data      : {stale_flag}")

    # ── Risk ──
    r_status = risk.get("status", "?")
    r_reason = risk.get("reason", "?")
    r_size = fmt_pct(risk.get("max_size_pct"))
    r_ts = float(risk.get("timestamp", 0)) if risk.get("timestamp") else None
    lines.append(
        f"  Risk      : {r_status:<10}  reason={r_reason:<18}  "
        f"max_size={r_size}  ({ago(r_ts, now)})"
    )

    # ── Agent heartbeats ──
    hb_line = "  Agents    : "
    for agent, hb in heartbeats.items():
        if hb is None:
            hb_line += f"{agent}=DEAD  "
        else:
            hb_ts = hb.get("timestamp", 0)
            age = now - float(hb_ts) if hb_ts else 999
            status = hb.get("status", "?")
            marker = "✓" if age < 10 else "⚠"
            hb_line += f"{agent}={marker}  "
    lines.append(hb_line)

    lines.append("")
    lines.append("  MARKET SIGNALS & DECISION FLOW")
    lines.append(f"  {'Market':<14} {'State':<12} {'Dir':<5} {'Prob':>6} {'Conf':>6} {'EV_bps':>8}  {'Decision'}")
    lines.append("  " + "─" * 68)

    recent_market_ids = {t.get("market_id") for t in recent_trades}

    for mid in market_ids:
        sig = read_ta_signal(r, mid)
        consumed = read_cycle_guard(r, mid)
        short = f"...{mid[-10:]}"

        if not sig:
            lines.append(f"  {short:<14} {'NO_SIGNAL':<12} {'—':<5} {'—':>6} {'—':>6} {'—':>8}  [NO_SIG]")
            continue

        direction = sig.get("direction", "?")
        prob = sig.get("probability", "?")
        conf = sig.get("confidence", "?")
        ev = sig.get("ev_after_costs_bps", "?")
        mkt_state = sig.get("market_state", "?")

        try:
            prob_f = float(prob)
            conf_f = float(conf)
            ev_f = float(ev)
        except (ValueError, TypeError):
            prob_f = conf_f = ev_f = 0.0

        # Build decision label
        if consumed:
            decision = "[CONSUMED — cycle guard]"
        elif conf_f < min_conf:
            decision = f"[CONF_LOW {conf_f:.2f} < {min_conf}]"
        elif ev_f <= min_buffer_bps:
            decision = f"[EV_LOW {ev_f:.0f} <= {min_buffer_bps}]"
        elif r_status == "veto":
            decision = f"[RISK_VETO {r_reason}]"
        elif mid in recent_market_ids:
            decision = ">>> TRADED this window"
        else:
            decision = "[ELIGIBLE — awaiting cycle]"

        lines.append(
            f"  {short:<14} {mkt_state:<12} {direction:<5} "
            f"{prob_f:>6.3f} {conf_f:>6.3f} {ev_f:>8.0f}  {decision}"
        )

    # ── Recent trades ──
    lines.append("")
    lines.append(f"  RECENT TRADES (last 15 min) — {len(recent_trades)} total")
    lines.append(f"  {'Time':<10} {'Market':<14} {'Dir':<5} {'Size':>7} {'Out':<6}  {'Key'}")
    lines.append("  " + "─" * 68)

    if not recent_trades:
        lines.append("  (none)")
    else:
        for t in recent_trades[-10:]:  # last 10
            t_time = ts_str(t["_ts"])
            t_mid = f"...{(t.get('market_id','?'))[-10:]}"
            t_dir = t.get("direction", "?")
            t_size = f"${float(t.get('size', 0)):.4f}"
            t_out = t.get("outcome", "?")
            t_key = t["_key"][-20:]
            lines.append(
                f"  {t_time:<10} {t_mid:<14} {t_dir:<5} {t_size:>7} {t_out:<6}  ...{t_key}"
            )

    # ── Warnings ──
    if warnings:
        lines.append("")
        lines.append("  ANOMALIES DETECTED:")
        for w in warnings:
            lines.append(f"  ⚠  {w}")

    lines.append(sep)
    return "\n".join(lines)


# ── Main loop ──────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="PolyScalper pipeline monitor")
    parser.add_argument("--interval", type=int, default=10, help="Poll interval in seconds")
    parser.add_argument("--log-file", default="", help="Optional file to append logs to")
    parser.add_argument("--redis-host", default="localhost")
    parser.add_argument("--redis-port", type=int, default=6379)
    parser.add_argument("--min-conf", type=float, default=0.58)
    parser.add_argument("--min-buffer-bps", type=float, default=5.0)
    args = parser.parse_args()

    log_file = open(args.log_file, "a") if args.log_file else None  # noqa: SIM115
    detector = AnomalyDetector(cycle_sec=300)

    print(f"Connecting to Redis {args.redis_host}:{args.redis_port}…")
    r = redis_connect(args.redis_host, args.redis_port)
    try:
        r.ping()
        print("Redis OK. Starting monitor (Ctrl-C to stop).\n")
    except Exception as e:
        print(f"ERROR: cannot connect to Redis: {e}")
        sys.exit(1)

    try:
        while True:
            now = time.time()

            lifecycle = read_lifecycle(r)
            stale = read_stale(r)
            risk = read_risk(r)
            heartbeats = read_agent_heartbeats(r)
            market_ids = read_active_market_ids(r)
            recent_trades = read_recent_trades(r, since_sec=900)

            warnings = detector.check(
                now=now,
                stale=stale,
                lifecycle_state=lifecycle.get("state", "?"),
                recent_trades=recent_trades,
            )

            output = render_snapshot(
                now=now,
                lifecycle=lifecycle,
                stale=stale,
                risk=risk,
                heartbeats=heartbeats,
                market_ids=market_ids,
                r=r,
                recent_trades=recent_trades,
                min_conf=args.min_conf,
                min_buffer_bps=args.min_buffer_bps,
                warnings=warnings,
            )

            print(output)
            if log_file:
                log_file.write(output + "\n")
                log_file.flush()

            time.sleep(args.interval)

    except KeyboardInterrupt:
        print("\nMonitor stopped.")
    finally:
        if log_file:
            log_file.close()


if __name__ == "__main__":
    main()
