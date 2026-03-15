 # DOC-022 Hyperliquid Backend Readiness Checklist

 **Date:** [run date] **Tester:** [name] **Version:** HEAD  

 ---

 ## 1. Environment & Prerequisites

 - [ ] **E-01 Python env active**
   - **Command**
     - `cd /Users/davehamelink/dev/AI_Trading_Bot`
     - `source .venv/bin/activate` *(or your usual venv)*
   - **Expected**
     - `which python` points into the project venv.

 - [ ] **E-02 Redis reachable**
   - **Command**
     - `redis-cli PING`
   - **Expected**
     - Output: `PONG`.

 - [ ] **E-03 Hyperliquid config present & testnet**
   - **Command**
     - `ls config/hyperliquid.yaml`
     - ```bash
       python - << 'PY'
       from venues.hyperliquid.config import load_hl_config
       cfg = load_hl_config("config/hyperliquid.yaml")
       print(cfg)
       print("testnet?", cfg.testnet)
       PY
       ```
   - **Expected**
     - `config/hyperliquid.yaml` exists.
     - Printed config shows `testnet=True` and sensible `api_url` / `ws_url`.

 - [ ] **E-04 Keys / secrets sanity (no prod keys)**
   - **Command (example)**
     - `env | grep -E 'HL_(API_KEY|API_SECRET|ADDRESS|PRIVATE_KEY)' || echo "no HL_* env vars"`
   - **Expected**
     - Either no HL secrets (pure paper / mock), **or** only **testnet-only** keys.
     - No known production / mainnet private keys in use.

 ---

 ## 2. Static Tests

 - [ ] **T-01 Hyperliquid unit & integration tests**
   - **Command**
     - `make test-hl`
   - **Expected**
     - All `tests/unit/test_hl_*.py` and HL integration tests pass.

 - [ ] **T-02 Wider unit tests (optional sanity)**
   - **Command**
     - `make test-unit`
   - **Expected**
     - No new HL-related failures.

 Notes:
 - ______________________________________________________

 ---

 ## 3. REST Client & Metadata (HLInfoClient)

 - [ ] **R-01 Info client basic calls**
   - **Command**
     - ```bash
       python - << 'PY'
       from venues.hyperliquid.config import load_hl_config
       from venues.hyperliquid.info_client import HLInfoClient

       cfg = load_hl_config("config/hyperliquid.yaml")
       print("Loaded cfg:", cfg)
       client = HLInfoClient(cfg)

       meta = client.get_meta()
       print("Meta symbols:", list(meta.keys())[:5])

       sym = cfg.symbols[0]
       mid = client.get_mid_price(sym)
       print("Mid price for", sym, "=", mid)
       PY
       ```
   - **Expected**
     - No exceptions.
     - `meta` returns several symbols.
     - `mid` is a float > 0 for the first configured symbol.

 Notes:
 - ______________________________________________________

 ---

 ## 4. Start HL Backend (Paper Mode)

 - [ ] **S-01 Start HL trading agent**
   - **Command**
     - ```bash
       cd /Users/davehamelink/dev/AI_Trading_Bot
       ./scripts/start_hl.sh --config config/hyperliquid.yaml --capital 10000 --symbols "BTC ETH"
       ```
   - **Expected**
     - Script exits with status 0.
     - `.hl/hl_agent.pid` is created.

 - [ ] **S-02 Verify process running**
   - **Command**
     - ```bash
       cat .hl/hl_agent.pid
       ps -p "$(cat .hl/hl_agent.pid)" -o pid,cmd
       ```
   - **Expected**
     - A Python process for `scripts/run_hl.py` (or equivalent) is listed.

 - [ ] **S-03 Tail logs**
   - **Command**
     - `tail -n 100 -f logs/hl_agent.log`
   - **Expected (within 30–60s)**
     - Startup messages: config loaded, Redis connected.
     - WS client connecting to HL testnet URL and subscribing to channels.
     - No unhandled tracebacks.

 Notes:
 - ______________________________________________________

 ---

 ## 5. WebSocket Feed, Parsing, and Redis Streams

 - [ ] **W-01 Stream keys appear**
   - **Command**
     - `redis-cli KEYS "hl:stream:*"`
   - **Expected**
     - Keys such as `hl:stream:BTC:trade`, `hl:stream:BTC:l2book`, etc. exist.

 - [ ] **W-02 Inspect recent trade events**
   - **Command**
     - `redis-cli XREVRANGE "hl:stream:BTC:trade" + - COUNT 5`
   - **Expected**
     - 3–5 recent entries with fields matching the `Trade` schema:
       - `symbol`, `price`, `size`, `side`, `exchange_ts` (int ms), etc.
     - `exchange_ts` values are plausible current timestamps.

 - [ ] **W-03 Stream trimming**
   - **Command** (after 10–15 minutes)
     - `redis-cli XLEN "hl:stream:BTC:trade"`
   - **Expected**
     - Stream length remains at or below the configured max (e.g. ≤ 10000).

 Notes:
 - ______________________________________________________

 ---

 ## 6. SystemClock & `system:data_stale`

 - [ ] **C-01 Normal skew OK**
   - **Command**
     - `redis-cli GET system:data_stale`
     - ```bash
       python - << 'PY'
       from domain.clock import SystemClock
       print("skew_ok? ->", SystemClock.skew_ok(threshold_ms=100))
       PY
       ```
   - **Expected**
     - `system:data_stale` is `"0"`.
     - `skew_ok? -> True`.

 - [ ] **C-02 (Optional) Simulated skew / failure hook**
   - **Action**
     - If a debug/test hook exists, trigger a skew or failure condition.
   - **Expected**
     - `system:data_stale` becomes `"1"` under the condition.
     - Agents/runner respond by halting trading / refusing new actions.
     - When the condition is cleared, `system:data_stale` returns to `"0"`.

 Notes:
 - ______________________________________________________

 ---

 ## 7. HL Agent Pipeline: TA → Risk → Executor (Paper)

 *(Run this after HL has been up for at least 5–10 minutes in paper mode.)*

 - [ ] **P-01 Trading signals**
   - **Command**
     - `redis-cli KEYS "hl:signals:*"`
     - `redis-cli XREVRANGE "hl:signals:BTC" + - COUNT 5` *(adjust symbol as needed)*
   - **Expected**
     - At least one `hl:signals:{symbol}` Stream key exists.
     - Stream entries contain fields: `exchange_ts`, `setup_id`, `side`, `confidence`, `symbol`.
     - Values look sane (side is LONG/SHORT, confidence in [0,1]).
   - **Note**: Signals are written as Redis Streams (not Hashes) by `publish_signal()` in `src/strategy/base.py`. A separate `hl:risk:portfolio` hash will be added when the HL Risk Agent is implemented (see HL-Architecture.md §2).

 - [ ] **P-02 Paper trades**
   - **Command**
     - `redis-cli KEYS "hl:trade_log:*"`
     - `redis-cli HGETALL "hl:trade_log:<some_trade_id>"`
   - **Expected**
     - In paper mode, trade log hashes appear when signals pass OMS checks.
     - Trade log fields include `symbol`, `size`, `price`, `side`, `mode=paper`, etc.
   - **Note**: `hl:position:*` keys are not yet implemented; position tracking will be added with the HL Risk Agent.

 Notes:
 - ______________________________________________________

 ---

 ## 8. UAT Scenarios

 ### 8.1 Scenario A — 1–2h Happy Path Paper Session

 - [ ] **A-01 Run duration**
   - **Action**
     - Let HL run for at least 1–2 hours.
   - **Expected**
     - Process stays alive; no crashes.
     - `system:data_stale` remains `"0"` in normal conditions.
     - Streams, TA signals, risk state, and trade logs all advance over time.

 ### 8.2 Scenario B — WS Disconnect & Reconnect

 - [ ] **B-01 Network blip**
   - **Action**
     - Temporarily interrupt network (e.g. disable Wi‑Fi for ~1 minute), then restore.
   - **Expected**
     - Logs show WS disconnect and reconnect with exponential backoff (≤ 60s).
     - Subscriptions are re‑established.
     - Redis streams resume without long gaps (> 5s) once network is back.
     - `system:data_stale` may briefly flip to `"1"` but returns to `"0"`.

 ### 8.3 Scenario C — Redis Restart

 - [ ] **C-01 Controlled Redis restart**
   - **Action**
     - Restart Redis in your dev environment while HL is running.
   - **Expected**
     - HL detects loss of Redis connection and reconnects.
     - Stream writer resumes; new events appear after Redis comes back.

 ### 8.4 Scenario D — Config Error Handling

 - [ ] **D-01 Missing config**
   - **Command**
     - `./scripts/start_hl.sh --config config/does_not_exist.yaml`
   - **Expected**
     - Script fails fast with a clear error message.
     - No HL process started, no orphaned PID file created.

 ### 8.5 Scenario E — Risk Guard Behaviour (optional)

 - [ ] **E-01 Tight risk limits**
   - **Action**
     - Temporarily set very small `max_position_pct` or `daily_loss_cap_pct` in config.
     - Restart HL and observe behaviour during paper trading.
   - **Expected**
     - Risk decisions switch to “halt” / reject once thresholds are breached.
     - Executor stops placing new paper orders; may still manage existing ones.
     - Logs clearly indicate the risk guard triggering.

 Notes:
 - ______________________________________________________

 ---

 ## 9. Order Client Signing Path (Testnet Only)

 *(Run only with dedicated **testnet** keys and tiny order sizes.)*

 - [ ] **O-01 Dry-run sign-only**
   - **Command (adapt to real API)**
     - ```bash
       python - << 'PY'
       from venues.hyperliquid.config import load_hl_config
       from venues.hyperliquid.order_client import HLOrderClient

       cfg = load_hl_config("config/hyperliquid.yaml")
       client = HLOrderClient(cfg)

       order = client.build_limit_order(symbol="BTC", size=0.001, price=10000, side="buy")
       signed = client.sign_order(order)
       print("Signed order payload:", signed)
       PY
       ```
   - **Expected**
     - No exceptions.
     - Signed payload contains an EIP‑712 signature and correct fields.
     - Uses testnet key material.

 - [ ] **O-02 Actual tiny testnet order (optional)**
   - **Command (adapt to real API)**
     - ```bash
       python - << 'PY'
       from venues.hyperliquid.config import load_hl_config
       from venues.hyperliquid.order_client import HLOrderClient

       cfg = load_hl_config("config/hyperliquid.yaml")
       client = HLOrderClient(cfg)

       resp = client.place_limit_order(symbol="BTC", size=0.001, price=10000, side="buy")
       print(resp)
       PY
       ```
   - **Expected**
     - Response includes order ID / ack fields.
     - Corresponding `Fill` / `OrderAck` domain events appear in HL streams and trade logs.

 Notes:
 - ______________________________________________________

 ---

 ## 10. Shutdown & Cleanup

 - [ ] **X-01 Stop HL agent**
   - **Command**
     - `./scripts/start_hl.sh --stop`
   - **Expected**
     - Process is terminated cleanly.
     - `.hl/hl_agent.pid` removed or clearly marked stale.

 - [ ] **X-02 Verify no stray process**
   - **Command**
     - `ps aux | grep run_hl.py | grep -v grep || echo "no HL process"`
   - **Expected**
     - No HL backend process remains.

 ---

 ## 11. Backend Ready Sign-Off

 - [ ] All sections 1–10 completed with expected outcomes.

 | Role           | Name | Date | Signature |
 |----------------|------|------|-----------|
 | Operator / QA  |      |      |           |
 | Developer      |      |      |           |
 | Product Owner  |      |      |           |

