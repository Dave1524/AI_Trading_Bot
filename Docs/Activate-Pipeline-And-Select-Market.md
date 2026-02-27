# Activate the Data Pipeline and Select a Market (Step by Step)

Novice-friendly runbook: choose which market(s) to trade, then start the pipeline.

---

## Part 1: Select a market (config)

All settings are in **`config/defaults.yaml`** under the `data_pipeline:` section.

### Option A — Trade only Bitcoin markets (default, recommended to start)

No edits needed. The project is already set to Bitcoin-only:

- **`market_ids: []`** — leave empty.
- **`market_slug_contains: ["btc"]`** — keeps only markets whose name/slug contains “btc” (e.g. “BTC Up or Down 5 min”).

So you’re already “selecting” Bitcoin markets by slug.

---

### Option B — Trade all active Polymarket markets

1. Open **`config/defaults.yaml`**.
2. Find **`data_pipeline:`**.
3. Set **`market_slug_contains: []`** (empty list).
4. Keep **`market_ids: []`**.
5. Save the file.

The pipeline will then use every market from the first 100 active events (mixed topics).

---

### Option C — Trade specific markets by ID

1. Get **condition IDs** for the markets you want (see DOC-019 “Where to get market IDs”).
2. Open **`config/defaults.yaml`**.
3. Under **`data_pipeline:`**, set **`market_ids:`** to a list of those IDs, for example:

   ```yaml
   market_ids:
     - "0x19ee98e348c0ccb341d1b9566fa14521566e9b2ea7aed34dc407a0ec56be36a2"
     - "0x8213d395e079614d6c4d7f4cbb9be9337ab51648a21cc2a334ae8f1966d164b4"
   ```

4. You can leave **`market_slug_contains: []`** or leave it as `["btc"]`; when **`market_ids`** is non-empty, the pipeline uses only those IDs and ignores the slug filter.
5. Save the file.

---

## Part 2: Activate the data pipeline

You need **Redis** running, then start the **data pipeline** agent (and optionally the rest of the stack).

### Step 1: Start Redis

**If you use Docker (easiest):**

```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
docker compose up -d
```

This starts Redis and all agents (including the data pipeline). Skip to **Step 4** if you want to use the dashboard.

**If you run locally:**

**macOS (Homebrew):**
```bash
brew services start redis
```

**Linux:**
```bash
sudo systemctl start redis
```

Check: run **`redis-cli ping`** — you should see **`PONG`**.

---

### Step 2: Prepare the project (local only; skip if you used Docker)

```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
```

If you don’t have a venv yet:

```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

---

### Step 3: Start the data pipeline (local only)

**Easiest — start all agents (pipeline runs first):**

```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
make run-local
```

Press **Ctrl+C** to stop.

**Or run only the data pipeline** (one terminal):

```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
AGENT=data_pipeline python scripts/run_agent.py
```

Leave this running. The pipeline will:

- Fetch markets from Polymarket (filtered by your config),
- Write odds/liquidity to Redis,
- Publish the list of active market IDs so TA, Risk, and Executor can use them.

To run the full trading loop, use **`make run-local`** so TA, Risk, Executor (and optionally Narrative, Learner) also run.

---

### Step 4: Confirm it’s working

- **Dashboard:** If the API is running, open **http://localhost:8000** and check health/metrics.
- **Redis:** Run `redis-cli keys "market:*"` — you should see keys like `market:0x...:odds` for the selected markets.
- **Logs:** With `make run-local` or `AGENT=data_pipeline python scripts/run_agent.py`, watch the terminal for “[Pipeline]” messages and no repeated errors.

---

## Quick checklist

| Step | Action |
|------|--------|
| 1 | Choose market selection: (A) Bitcoin-only — leave config as-is. (B) All markets — set `market_slug_contains: []`. (C) Specific IDs — set `market_ids: ["0x...", ...]`. |
| 2 | Start Redis (`docker compose up -d` or `brew services start redis`). |
| 3 | Activate venv and run pipeline: `make run-local` or `AGENT=data_pipeline python scripts/run_agent.py`. |
| 4 | Check Redis keys (`redis-cli keys "market:*"`) or dashboard at http://localhost:8000. |

For full startup (Docker, all agents, dashboard), see **First-Time-Startup.md**.
