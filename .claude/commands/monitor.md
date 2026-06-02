You are executing the /monitor workflow for PolyScalper AI.

## Permission note

This command runs many compound bash commands (pipes, loops, chains). To avoid
constant permission prompts, start Claude with:
```bash
claude --dangerously-skip-permissions
```

## Your job

Perform a live health check of the running system — agent heartbeats, data freshness,
recent decisions, trade activity, and pipeline status. Report anomalies and suggest
actions. This is a point-in-time snapshot; use `/loop 5m /monitor` for continuous
monitoring.

## Arguments

The user invoked this as: /monitor $ARGUMENTS

$ARGUMENTS can be:
- Empty — full system check (Polymarket + HL)
- "poly" or "polymarket" — Polymarket pipeline only
- "hl" or "hyperliquid" — Hyperliquid pipeline only
- "trades" — focus on recent trade activity and decisions
- "health" — agent health and connectivity only
- "pipeline" — data pipeline freshness and throughput only

## Steps

### 1. Check system connectivity

```bash
# Redis
redis-cli ping 2>/dev/null && echo "Redis: UP" || echo "Redis: DOWN"

# API server
curl -sf http://localhost:8000/api/health -o /dev/null && echo "API: UP" || echo "API: DOWN"

# Docker containers (if applicable)
docker compose ps --format "table {{.Name}}\t{{.Status}}" 2>/dev/null || echo "Docker: not running or not available"
```

If Redis is down, stop immediately: "Redis is unreachable — the system cannot function. Check `docker compose up` or `redis-server`."

### 2. Agent health check

```bash
# Get all agent heartbeats
redis-cli KEYS "system:health:*" 2>/dev/null
```

For each agent key, get the last heartbeat and compute age:
```bash
redis-cli GET "system:health:<agent>"
```

**Healthy:** heartbeat < 10s old
**Warning:** heartbeat 10-30s old
**Critical:** heartbeat > 30s old or missing

Also check:
```bash
# Bot state
redis-cli GET "system:bot_state"

# Data staleness
redis-cli GET "system:data_stale"
```

**If `system:data_stale` = "1":** This is a critical alert — trading is halted.
Check clock skew and data pipeline health.

### 3. Data pipeline status

#### 3a. Polymarket pipeline (skip if $ARGUMENTS is "hl")
```bash
# Recent market data
redis-cli KEYS "market:*:odds" | head -5
redis-cli KEYS "market:*:liquidity" | head -5

# Price data freshness
redis-cli ZRANGEBYSCORE "price:btc:1m" -inf +inf LIMIT 0 1 WITHSCORES 2>/dev/null
redis-cli ZCARD "price:btc:1m" 2>/dev/null

# Check if data pipeline agent is producing
redis-cli GET "system:health:data_pipeline"
```

#### 3b. Hyperliquid pipeline (skip if $ARGUMENTS is "poly")
```bash
# Stream lengths — indicates throughput
for symbol in BTC ETH SOL; do
  for type in trade l2book candle; do
    len=$(redis-cli XLEN "hl:stream:${symbol}:${type}" 2>/dev/null)
    echo "hl:stream:${symbol}:${type} = ${len:-0}"
  done
done

# Latest entry timestamp in a stream (check freshness)
redis-cli XREVRANGE "hl:stream:BTC:trade" + - COUNT 1 2>/dev/null

# Monitoring metrics
redis-cli HGETALL "hl:monitoring:metrics" 2>/dev/null

# WS connection status
redis-cli GET "hl:ws:connected" 2>/dev/null
```

### 4. Decision and signal check (skip if $ARGUMENTS is "health" or "pipeline")

#### 4a. Current signals
```bash
# TA signals
redis-cli KEYS "signal:ta:*" 2>/dev/null | head -5
# For the first signal found, inspect it:
# redis-cli HGETALL "signal:ta:<market_id>"

# Narrative signals (async)
redis-cli KEYS "signal:narrative:*" 2>/dev/null | head -5

# Risk portfolio state
redis-cli HGETALL "risk:portfolio" 2>/dev/null

# Current learner weights
redis-cli HGETALL "learner:weights:current" 2>/dev/null
```

#### 4b. HL signals (skip if $ARGUMENTS is "poly")
HL uses Redis Stream `hl:signals:{symbol}` (not hash `hl:signal:ta:*`). Check presence and length:
```bash
redis-cli KEYS "hl:signals:*" 2>/dev/null | head -10
for k in $(redis-cli KEYS "hl:signals:*" 2>/dev/null); do echo -n "$k: "; redis-cli XLEN "$k" 2>/dev/null; done
redis-cli HGETALL "hl:monitoring:metrics" 2>/dev/null
```
Note: The decomposed HL agents DO publish `system:health:hl_{data_pipeline,ta,risk,executor}` (via BaseAgent) — check those heartbeats directly. HL still runs as a separate `python scripts/run_hl.py` process (not in docker-compose), so absent `hl_*` health keys mean the HL stack isn't started, not a crash. See `Docs/Trading-Tracks-Reality-Check.md`.

### 5. Trade activity (skip if $ARGUMENTS is "health" or "pipeline")

```bash
# Polymarket: trade:log:*
trade_count=$(redis-cli KEYS "trade:log:*" 2>/dev/null | wc -l)
echo "Polymarket trades in Redis: ${trade_count}"

# Most recent trade
latest=$(redis-cli KEYS "trade:log:*" 2>/dev/null | sort -t: -k3 -rn | head -1)
if [ -n "$latest" ]; then
  redis-cli HGETALL "$latest"
fi

# Hit the API for a formatted view
curl -sf http://localhost:8000/api/trade-log?limit=5 | python3 -c "
import sys, json
trades = json.load(sys.stdin)
if isinstance(trades, list):
    for t in trades[:5]:
        side = t.get('side', '?')
        market = t.get('market_slug', t.get('market_id', '?'))[:30]
        pnl = t.get('pnl_usd', '?')
        ts = t.get('timestamp', '?')
        print(f'  {ts}  {side:4s}  {market:30s}  PnL: {pnl}')
else:
    print(f'  Unexpected response: {trades}')
" 2>/dev/null || echo "  API unavailable"

# Open positions
curl -sf http://localhost:8000/api/positions | python3 -c "
import sys, json
pos = json.load(sys.stdin)
if isinstance(pos, list) and pos:
    for p in pos:
        print(f'  {p.get(\"market_slug\", \"?\"):30s}  side={p.get(\"side\",\"?\")}  size={p.get(\"size\",\"?\")}')
elif isinstance(pos, list):
    print('  No open positions')
else:
    print(f'  {pos}')
" 2>/dev/null || echo "  API unavailable"

# Hyperliquid: hl:trade_log:* (when scope is full or hl)
hl_trade_count=$(redis-cli KEYS "hl:trade_log:*" 2>/dev/null | wc -l)
echo "Hyperliquid trades in Redis: ${hl_trade_count}"
curl -sf http://localhost:8000/api/hl/fills?limit=3 2>/dev/null | python3 -c "
import sys, json
try:
    data = json.load(sys.stdin)
    items = data.get('items', data) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    for t in (items or [])[:3]:
        print('  HL fill:', t.get('symbol','?'), t.get('side','?'), t.get('size','?'), t.get('pnl_usd','?'))
except Exception: pass
" 2>/dev/null || true
```

### 6. Latency check (skip if $ARGUMENTS is "trades")

```bash
# Polymarket latency
curl -sf http://localhost:8000/api/metrics/latency/summary | python3 -c "
import sys, json
data = json.load(sys.stdin)
if isinstance(data, dict):
    for stage, vals in data.items():
        p50 = vals.get('p50', '?')
        p95 = vals.get('p95', '?')
        p99 = vals.get('p99', '?')
        print(f'  {stage:20s}  p50={p50}ms  p95={p95}ms  p99={p99}ms')
" 2>/dev/null || echo "  Latency data unavailable"

# HL latency (if applicable)
curl -sf http://localhost:8000/api/hl/metrics/latency/summary 2>/dev/null | python3 -c "
import sys, json
data = json.load(sys.stdin)
if isinstance(data, dict):
    for stage, vals in data.items():
        p50 = vals.get('p50', '?')
        budget = vals.get('budget_ms', '?')
        breach = vals.get('breach_pct', '?')
        print(f'  {stage:20s}  p50={p50}ms  budget={budget}ms  breach={breach}%')
" 2>/dev/null || echo "  HL latency data unavailable"
```

### 7. Quick frontend spot-check (full mode only)

If $ARGUMENTS is empty (full check) and the frontend is reachable, do a fast
browser verification to catch rendering issues:

1. `browser_navigate` to `http://localhost:5173/command`
2. `browser_snapshot` — verify command center renders (agent cards, metrics, log)
3. `browser_console_messages` — flag any JS errors
4. `browser_network_requests` — flag any failed API calls

This is a quick sanity check, not a full `/e2e` audit. Report only FAIL items.

### 8. Print monitoring report

```
# System Monitor — [date] [time]
Scope: [full | poly | hl | trades | health | pipeline]
When scope is full: both Polymarket and Hyperliquid are checked. Which track you are "trading" depends on what you run: Docker = Poly; run_hl.py = HL. See Docs/Trading-Tracks-Reality-Check.md.

## Connectivity
- Redis:     [UP/DOWN]
- API:       [UP/DOWN]
- Docker:    [running N containers / DOWN / N/A]

## Agent Health
| Agent | Status | Last Heartbeat | Age |
|-------|--------|----------------|-----|
| data_pipeline | OK | 12:05:03 | 2s |
| ta | OK | 12:05:02 | 3s |
| risk | WARN | 12:04:45 | 20s |
| executor | OK | 12:05:04 | 1s |
| narrative | OK | 12:04:55 | 10s |
| learner | CRITICAL | 12:03:00 | 125s |
| strategist | OK | 12:05:01 | 4s |
| hl_data_pipeline | OK | 12:05:03 | 1s |
| hl_ta | OK | 12:05:02 | 2s |
| hl_risk | OK | 12:05:03 | 1s |
| hl_executor | OK | 12:05:04 | 1s |

Bot state: [running/stopped/starting]
Data stale: [no/YES — TRADING HALTED]
(The hl_* rows come from system:health:hl_* — the decomposed HL agents publish heartbeats via BaseAgent; include them only when scope is full/hl. HL still runs via scripts/run_hl.py separately, so absent hl_* keys mean the HL stack isn't started, not a crash.)

## Data Pipeline
- Polymarket: [N markets tracked, data age: Xs]
- HL streams: [BTC: N entries, ETH: N entries, ...]
- HL WS: [connected/disconnected]

## Signals & Decisions (last cycle)
- Polymarket: TA signals [N], Risk state [approved/vetoed], Learner weights [ta=X, narrative=Y, ...]
- HL: hl:signals:{symbol} stream lengths [per symbol]; hl:monitoring:metrics (signals_total, fills_total, rejects_total)

## Trade Activity
- Polymarket: total trade:log:* [N]; last trade [timestamp, side, market, PnL]; open positions [N]
- HL: total hl:trade_log:* [N]; recent HL fills (API /api/hl/fills) if any

## Latency (critical path)
| Stage | p50 | p95 | SLA |
|-------|-----|-----|-----|
| pipeline | Xms | Xms | OK/BREACH |
| ta | Xms | Xms | OK/BREACH |
| risk | Xms | Xms | OK/BREACH |
| executor | Xms | Xms | OK/BREACH |
Total: Xms (budget: 500ms)

## Alerts
- [CRITICAL] Learner agent heartbeat stale (125s) — check logs: `docker compose logs learner`
- [WARNING] Risk agent heartbeat aging (20s) — may recover next cycle
- [INFO] No trades in last 30 minutes — market may be quiet or signals below threshold

## Actions
- [if critical issues] → Investigate with /diagnose
- [if all healthy] → System nominal. Next check: /monitor or /loop 5m /monitor
```
