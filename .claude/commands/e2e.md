You are executing the /e2e workflow for PolyScalper AI.

## Permission note

This command runs many compound bash commands (pipes, loops, chains). To avoid
constant permission prompts, start Claude with:
```bash
claude --dangerously-skip-permissions
```

## Your job

Run a comprehensive end-to-end verification of the system — API endpoints, frontend
rendering, data flow, and agent health. This combines automated test execution with
live browser verification via Playwright MCP to catch issues that unit tests miss.

## Arguments

The user invoked this as: /e2e $ARGUMENTS

$ARGUMENTS can be:
- Empty or "full" — run all checks
- A view name: "command", "hyperliquid", "polymarket", "charts", "latency", "agents"
- A flow name: "trade-flow", "signal-pipeline", "hl-pipeline", "data-freshness"
- "api-only" — skip browser checks, API endpoints only

## Steps

### 1. Check prerequisites

Verify the system is reachable before running any checks:

```bash
# Check API server
curl -sf http://localhost:8000/api/health -o /dev/null && echo "API: UP" || echo "API: DOWN"

# Check frontend dev server
curl -sf http://localhost:5173/ -o /dev/null && echo "Frontend: UP" || echo "Frontend: DOWN"

# Check Redis
redis-cli ping 2>/dev/null || echo "Redis: DOWN"
```

If API is down, stop and say:
"API server not reachable at :8000. Start it with `docker compose up` or
`PYTHONPATH=src uvicorn dashboard_api.main:app --reload`"

If frontend is down and browser checks are needed, attempt to start it:
```bash
cd /Users/davehamelink/dev/AI_Trading_Bot && npm run dev &
sleep 3
```

### 2. API endpoint verification

Hit every critical endpoint and check for errors. Classify results as PASS/FAIL/WARN.

**Core endpoints (always check):**
```bash
# Health & status
curl -sf http://localhost:8000/api/health | python3 -c "import sys,json; d=json.load(sys.stdin); print('redis:', d.get('redis','?')); print('agents:', list(d.get('agents',{}).keys()))"

# Bot state
curl -sf http://localhost:8000/api/bot/status | python3 -m json.tool

# Metrics
curl -sf http://localhost:8000/api/metrics | python3 -m json.tool
```

**Trade data endpoints:**
```bash
curl -sf http://localhost:8000/api/trade-log | python3 -c "import sys,json; d=json.load(sys.stdin); items=d.get('items',[]) if isinstance(d,dict) else d; print(f'trades: {len(items)} total={d.get(\"total\",\"?\")}' if isinstance(d,dict) else f'trades: {len(d)}')"
curl -sf http://localhost:8000/api/positions | python3 -m json.tool
curl -sf http://localhost:8000/api/trade-log/latest-events | python3 -m json.tool
```

**Signal & decision endpoints:**
```bash
curl -sf http://localhost:8000/api/signal/current | python3 -m json.tool
curl -sf http://localhost:8000/api/risk | python3 -m json.tool
curl -sf http://localhost:8000/api/learner | python3 -m json.tool
curl -sf http://localhost:8000/api/executor/metrics | python3 -m json.tool
```

**Latency endpoints:**
```bash
curl -sf http://localhost:8000/api/metrics/latency/summary | python3 -m json.tool
```

**HL-specific endpoints (if HL track or full check):**
```bash
curl -sf http://localhost:8000/api/hl/status | python3 -m json.tool
curl -sf http://localhost:8000/api/hl/meta | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'assets: {len(d) if isinstance(d,list) else d}')"
```

For each endpoint, record:
- Status code (200 = PASS, 4xx = FAIL, 5xx = FAIL, timeout = FAIL)
- Whether response body is non-empty and valid JSON
- Whether response contains expected fields (not just `{}` or `[]` when data is expected)

### 3. Browser verification with Playwright MCP

**Skip this section only if $ARGUMENTS is "api-only".**

For each view, perform a structured check. The goal is to catch what unit tests miss:
data that exists in Redis/SQLite but doesn't render on screen.

#### 3a. Global checks (run once before view-specific checks)

1. `browser_navigate` to `http://localhost:5173/`
2. `browser_console_messages` — flag any errors (ignore React dev-mode warnings)
3. `browser_network_requests` — flag any failed fetches (4xx/5xx)

#### 3b. View-specific checks

**For each relevant view** (all views if "full", or just the specified view):

**Command Center** (`/command`):
1. `browser_navigate` to `http://localhost:5173/command`
2. `browser_wait_for` — wait for data to load (network idle or specific element)
3. `browser_snapshot` — verify:
   - Agent health cards are present (look for agent names: data_pipeline, ta, risk, executor, etc.)
   - Metrics cards show values (not "N/A" or "loading" or "0" when system is running)
   - Trade log table has rows (if trades exist)
   - System logs section populated
4. `browser_console_messages` — no errors
5. `browser_network_requests` — verify `/api/health`, `/api/metrics`, `/api/trade-log` all return 200

**Hyperliquid Terminal** (`/hyperliquid`):
1. `browser_navigate` to `http://localhost:5173/hyperliquid`
2. `browser_snapshot` — verify:
   - TradingView chart widget loaded (or chart container present)
   - Order book / L2 data displayed (if connected)
   - Status indicators present
3. `browser_network_requests` — verify `/api/hl/*` calls succeed

**Polymarket** (`/polymarket`):
1. `browser_navigate` to `http://localhost:5173/polymarket`
2. `browser_snapshot` — verify:
   - Market cards or list rendered
   - Odds values displayed
   - Signal indicators present
3. `browser_network_requests` — verify `/api/polymarket/*` and `/api/signal/*` calls

**Charts** (`/charts`):
1. `browser_navigate` to `http://localhost:5173/charts`
2. `browser_snapshot` — verify:
   - Chart container rendered
   - Timeframe selector present
   - Asset selector present
3. `browser_network_requests` — verify `/api/market-data/*` calls

**Latency** (`/latency`):
1. `browser_navigate` to `http://localhost:5173/latency`
2. `browser_snapshot` — verify:
   - Latency table/cards present
   - p50/p95/p99 values shown (not all zeros when system active)
   - SLA breach indicators
3. `browser_network_requests` — verify `/api/metrics/latency/*` calls

**Agent Observability** (`/agents`):
1. `browser_navigate` to `http://localhost:5173/agents`
2. `browser_snapshot` — verify:
   - Risk events section present
   - Learner weights displayed
   - Executor metrics shown
3. `browser_network_requests` — verify `/api/risk/events`, `/api/learner`, `/api/executor/metrics` calls

#### 3c. Cross-cutting browser checks

After all view checks:
1. **Data consistency:** Compare API response values with what's rendered on screen.
   If the API returns 15 trades but the UI shows 0, that's a FAIL.
2. **Error states:** Check that error/empty states are handled gracefully
   (shows "No data" message, not a blank screen or stack trace)
3. **Responsive check (optional):** `browser_resize` to mobile width (375px),
   take screenshot, verify layout doesn't break catastrophically

### 4. Data flow verification

Check that data is flowing correctly through the pipeline:

#### 4a. Data freshness
```bash
# Check data staleness flag
redis-cli GET system:data_stale

# Check agent heartbeats (should be within last 30s if running)
redis-cli KEYS "system:health:*"
# For each key, GET and compare to current time
```

#### 4b. Signal pipeline (if "full" or "signal-pipeline")
```bash
# Check for recent TA signals
redis-cli KEYS "signal:ta:*" | head -5

# Check for recent risk evaluations
redis-cli GET risk:portfolio

# Check for recent trade logs
redis-cli KEYS "trade:log:*" | head -5
```

#### 4c. HL pipeline (if "full" or "hl-pipeline")
```bash
# Check HL streams have recent data
redis-cli XLEN "hl:stream:BTC:trade" 2>/dev/null || echo "No BTC trade stream"
redis-cli XLEN "hl:stream:ETH:trade" 2>/dev/null || echo "No ETH trade stream"

# Check monitoring metrics
redis-cli HGETALL "hl:monitoring:metrics" 2>/dev/null
```

### 5. Run automated test suites

Based on scope:
- Full or Polymarket flow: `make test`
- HL flow only: `make test-hl`
- If any tests fail, report them but continue with the rest of the e2e checks

### 6. Generate report

Print a structured report:

```
# E2E Verification Report — [date] [time]
Scope: [full | view-name | flow-name]

## Prerequisites
- API server:    [UP/DOWN]
- Frontend:      [UP/DOWN]
- Redis:         [UP/DOWN]

## API Endpoints ([pass]/[total])
| Endpoint | Status | Notes |
|----------|--------|-------|
| /api/health | PASS | redis: ok, 5 agents |
| /api/trade-log | WARN | returns [] (no trades yet) |
| /api/hl/status | FAIL | 500 Internal Server Error |
...

## Browser Verification ([pass]/[total])
| View | Status | Issues |
|------|--------|--------|
| /command | PASS | All panels rendered, data loaded |
| /hyperliquid | WARN | Chart loaded but no live data |
| /latency | FAIL | All values show "0ms" despite active system |
...

## Data Flow
- Data staleness: [fresh/stale]
- Agent heartbeats: [N/M agents alive]
- Signal pipeline: [active/empty]
- HL pipeline: [active/empty/N/A]

## Automated Tests
- make test: [PASS/FAIL — N passed, M failed]
- Failures: [list if any]

## Issues Found
1. [CRITICAL] [description] — [which check caught it]
2. [WARNING] [description] — [which check caught it]
3. [INFO] [description] — [which check caught it]

## Recommended Actions
- [Fix X by doing Y — can use /diagnose for root cause]
- [Investigate Z — check logs with `docker compose logs <service>`]
```

### 7. Optionally save issues

If critical or warning issues were found, ask the user:
"Found [N] issues. Want me to add them to DOC-010-Snag_List.md?"
