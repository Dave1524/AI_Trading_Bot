You are executing the /diagnose workflow for PolyScalper AI.

## Permission note

This command runs many compound bash commands (curl, redis-cli, docker, pipes). To
avoid constant permission prompts, start Claude with:
```bash
claude --dangerously-skip-permissions
```

## Your job

Investigate a bug or unexpected behaviour and produce a diagnosis brief. This is a
**read-only** session — you must NOT modify any source code. Your deliverable is a
diagnosis brief that `/fix` will consume.

## Arguments

The user invoked this as: /diagnose $ARGUMENTS

$ARGUMENTS can be:
- A symptom description ("trades not showing on frontend", "TA agent heartbeat stale")
- An error message or stack trace
- A failing test name ("test_hl_stream_writer::test_write_trade")
- A trade ID or Redis key to inspect

## Steps

### 1. Classify the track

Determine whether this is a **Polymarket** or **Hyperliquid** issue:
- If $ARGUMENTS mentions HL, Hyperliquid, perps, WS feed, L2Book, or any `hl:*` Redis key → **HL track**
- If $ARGUMENTS mentions Polymarket, CLOB, odds, narrative, or Poly-specific agents → **Polymarket track**
- If unclear, check both tracks but start with the one most likely based on the symptom

This determines which test suite to use for reproduction and which source paths to search.

### 2. Reproduce the issue

Try to reproduce the issue using the least invasive method:

1. **If a test name is given:** Run that specific test:
   - HL: `make test-hl` or `PYTHONPATH=src pytest tests/unit/<test_file>.py::<test_name> -xvs`
   - Poly: `PYTHONPATH=src pytest tests/unit/<test_file>.py::<test_name> -xvs`

2. **If an API endpoint is involved:** Hit the endpoint directly:
   ```bash
   curl -s http://localhost:8000/api/<endpoint> | python -m json.tool
   ```

3. **If a frontend issue is described:** Use Playwright MCP to verify:
   - Navigate to the relevant page (see §2a below)
   - Take a snapshot (`browser_snapshot`) to see rendered content
   - Check `browser_console_messages` for JS errors
   - Check `browser_network_requests` for failed API calls

4. **If a Redis state issue:** Inspect Redis directly:
   ```bash
   redis-cli KEYS "pattern:*" | head -20
   redis-cli HGETALL "key:name"
   redis-cli XRANGE "stream:name" - + COUNT 5
   ```

5. **If a runtime issue:** Check logs:
   ```bash
   docker compose logs --tail=50 <service>
   ```

If you cannot reproduce the issue, document what you tried and what you observed.

### 2a. Playwright MCP browser verification (when frontend is involved)

When the symptom involves anything visible in the UI (data not showing, wrong values,
broken layout, missing components), you MUST verify with the browser:

**Page URL mapping:**
| Symptom area | URL | View |
|---|---|---|
| Trading terminal, charts | http://localhost:5173/hyperliquid | HyperliquidTerminalView |
| Agent health, metrics, logs | http://localhost:5173/command | CommandCenter |
| Market odds, signals | http://localhost:5173/polymarket | PolymarketView |
| Price charts | http://localhost:5173/charts | ChartsView |
| Latency metrics | http://localhost:5173/latency | LatencyView |
| Agent observability | http://localhost:5173/agents | AgentObservabilityView |

**Browser investigation steps:**
1. `browser_navigate` to the relevant URL
2. `browser_snapshot` — get the accessibility tree (shows what's actually rendered)
3. `browser_console_messages` — check for JS errors or failed fetches
4. `browser_network_requests` — check for 4xx/5xx API responses or missing requests
5. `browser_take_screenshot` — visual evidence for the diagnosis brief
6. If an element should exist but doesn't appear in the snapshot, check:
   - Is the API returning data? (hit the endpoint directly with curl)
   - Is the hook polling? (check network requests for the expected `/api/` calls)
   - Is there a JS error blocking render? (check console messages)
   - Is the component conditionally rendered? (read the view source code)

### 3. Trace the data flow

Follow the data through the system, starting from the symptom and working backwards:

**Typical trace paths:**

**Frontend not showing data:**
```
Frontend view → React hook → API endpoint → FastAPI route → Redis/SQLite query → source data
```

**Agent not producing output:**
```
Agent output key → agent run loop → input signals → upstream agent → data pipeline
```

**Trade not executing:**
```
trade:log:{id} → executor → risk approval → signal fusion → TA signal → market data
```

**HL pipeline issue:**
```
hl:stream:{symbol}:{type} → StreamWriter → FeedParser → WsClient → Hyperliquid WS
```

At each hop, check:
- Is the data present? (Redis key exists, has expected fields)
- Is it fresh? (timestamp within expected range)
- Is it correct? (values make sense, types match)

### 4. Narrow to root cause

By now you should know WHERE the data flow breaks. Read the source code at that point:
- Read only the files in the broken section (don't browse the whole codebase)
- Check for: wrong key names, missing fields, type mismatches, stale data, race conditions,
  missing error handling, wrong import paths

### 5. Write the diagnosis brief

Write to `.claude/briefs/fix-<slug>.md` AND `.claude/briefs/current.md`:

```markdown
# Diagnosis: [Short description of the bug]
**Track:** [Polymarket | Hyperliquid]  **Date:** [today's date]
**Reported symptom:** [What the user described]

## Reproduction
[How to reproduce — command, URL, steps]
[Include screenshot path if Playwright was used]

## Root cause
[Specific explanation: which file, which function, what's wrong and why]

## Data flow trace
[Show the path you traced, marking where it breaks]
```
Source → hop1 (OK) → hop2 (OK) → hop3 (BROKEN: field X is null) → hop4 (never reached)
```

## Affected files
- src/path/to/broken_file.py:NN — [what's wrong on this line]
- src/path/to/related_file.py — [why this file is involved]

## Suggested fix
[Specific, actionable fix — not vague. "Change line 45 of foo.py to use bar instead of baz"]

## Regression test
- tests/unit/test_xxx.py::test_yyy — [what the test should assert]

## Related concerns
[Any other issues discovered during investigation — these go to DOC-010]
```

### 6. Print summary

```
Diagnosis written to:
  .claude/briefs/fix-<slug>.md  (permanent)
  .claude/briefs/current.md     (for /fix)

Root cause: [one-line summary]
Affected files: [count]
  [list]

Reproduction: [command or URL]

→ Review the diagnosis, then run /clear and /fix
```
