You are executing the /fix workflow for PolyScalper AI.

## Your job

Fix a diagnosed bug. Read a diagnosis brief, write a regression test that fails,
implement the fix, verify the test passes, then verify the fix end-to-end including
browser verification where the bug involved the frontend.

## Arguments

`/fix` accepts an optional brief path:
- `/fix` (no args) — reads `.claude/briefs/current.md`
- `/fix .claude/briefs/fix-trade-visibility.md` — reads the named brief

## Steps

### 1. Read the diagnosis brief

Read the brief from the determined path. If it doesn't start with `# Diagnosis:`,
stop and say: "This doesn't look like a diagnosis brief — run /diagnose first."

Also read `tests/conftest.py` for shared fixtures.

### 2. Read affected source files

Read ONLY the files listed under "Affected files" in the brief. Do NOT browse
other files unless the fix clearly requires understanding an adjacent module.

### 3. Write the regression test FIRST

Before touching any implementation code, write a test that:
- Reproduces the exact bug described in the brief
- Fails with the current code (verify by running it)
- Will pass once the fix is applied

**Test naming convention:** `test_fix_<slug>` in the appropriate test file.

**Run the test to confirm it fails:**
- HL track: `PYTHONPATH=src pytest tests/unit/<test_file>.py::<test_name> -xvs`
- Poly track: `PYTHONPATH=src pytest tests/unit/<test_file>.py::<test_name> -xvs`

If the test passes (bug not reproduced), re-read the diagnosis and adjust the test.
Do not proceed until you have a failing test.

### 4. Implement the fix

Apply the minimal fix described in the brief. Rules:
- Change as few lines as possible
- Do not refactor surrounding code
- Do not add features beyond what's needed for the fix
- Preserve existing behaviour for all non-buggy paths
- Never bypass risk management checks or circuit breakers

### 5. Run the regression test

Run the specific test again. It must now pass.

Then run the full relevant suite to check for regressions:
- HL track: `make test-hl`
- Poly track: `make test`

All tests must pass before proceeding.

### 6. End-to-end verification

**Always do this step.** The scope depends on what the bug affected:

#### 6a. API verification (always)

If the fix touches an API route or data that flows to an API endpoint:
```bash
curl -s http://localhost:8000/api/<relevant-endpoint> | python -m json.tool
```
Verify the response contains the expected data with correct values.

#### 6b. Browser verification (when frontend is involved)

**If the diagnosis brief mentions any frontend symptom, UI issue, or the affected
files include anything in `frontend/` or `src/dashboard_api/routes/`, you MUST
verify with Playwright MCP.**

Steps:
1. Ensure dev server is running (check with `curl -s http://localhost:5173/ -o /dev/null -w '%{http_code}'`)
2. If not running, start it: `npm run dev` (background)
3. `browser_navigate` to the relevant page URL:
   | Area | URL |
   |---|---|
   | Trading terminal | http://localhost:5173/hyperliquid |
   | Agent health, metrics, logs | http://localhost:5173/command |
   | Market odds, signals | http://localhost:5173/polymarket |
   | Price charts | http://localhost:5173/charts |
   | Latency metrics | http://localhost:5173/latency |
   | Agent observability | http://localhost:5173/agents |
4. `browser_snapshot` — verify the fixed content now appears in the accessibility tree
5. `browser_console_messages` — confirm no JS errors
6. `browser_network_requests` — confirm API calls succeed (200 status)
7. `browser_take_screenshot` — capture visual proof the fix works

**Compare against the diagnosis:** If the diagnosis included a screenshot or snapshot
showing the broken state, explicitly compare the before/after.

#### 6c. Redis verification (when data layer is involved)

If the fix touches Redis operations or data flow:
```bash
redis-cli KEYS "relevant:pattern:*" | head -10
redis-cli HGETALL "relevant:key"
# or for streams:
redis-cli XRANGE "stream:name" - + COUNT 3
```

### 7. Declare done

When all verification passes:

```
Fix complete — [bug description]

Tests:
  ✓ Regression test: tests/unit/<file>::<test_name>
  ✓ Full suite: [make test | make test-hl] — all passing

Verification:
  ✓ API: [endpoint checked, status]
  ✓ Browser: [page checked, content verified] (or "N/A — no frontend impact")
  ✓ Redis: [keys checked] (or "N/A — no data layer impact")

→ Review the changes, then run /finish to update docs.
```
