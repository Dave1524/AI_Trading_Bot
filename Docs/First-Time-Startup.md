# PolyScalper AI — First-Time Startup

Simple step-by-step commands to run the application. Pick **Option A** (Docker) or **Option B** (local).

**First time?** For a short guide on **selecting a market** (Bitcoin-only vs all vs specific IDs) and **activating the data pipeline**, see **[Activate-Pipeline-And-Select-Market.md](./Activate-Pipeline-And-Select-Market.md)**.

---

## Option A: Docker (simplest — one command)

If you have [Docker](https://docs.docker.com/get-docker/) installed:

```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
docker compose up -d
```

- **Redis + all agents + dashboard** start together.
- Dashboard: **http://localhost:8000**
- Logs: `docker compose logs -f`
- Stop: `docker compose down`

No Python or Redis install needed on your machine.

---

## Option B: Local (Redis + Python)

### Step 1: Start Redis

**macOS (Homebrew):**
```bash
brew install redis
brew services start redis
```

**Linux (apt):**
```bash
sudo apt install redis-server
sudo systemctl start redis
```

Check it’s running: `redis-cli ping` → should print `PONG`.

---

### Step 2: Go to the project and create a virtual environment

```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
python3 -m venv .venv
source .venv/bin/activate
```

On **Windows** (Command Prompt): `.venv\Scripts\activate.bat`  
On **Windows** (PowerShell): `.venv\Scripts\Activate.ps1`

You should see `(.venv)` in your prompt.

---

### Step 3: Install dependencies

```bash
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

---

### Step 4: Environment file

```bash
cp .env.example .env
```

You can leave `.env` as-is for local paper mode. Optional: set `POLYSCALPER_OPENROUTER_API_KEY` in `.env` if you use the Narrative agent.

---

### Step 5: Run the pipeline

**Option A — Single terminal (easiest):**
```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
make run-local
```
Starts all 6 agents in the background. Press **Ctrl+C** to stop them all.

**Option B — Separate terminals** (if you prefer individual logs):

Open **6 terminal windows/tabs**. In each, activate the venv and run one agent:

**Terminal 1 — Data pipeline (must start first):**
```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
AGENT=data_pipeline python scripts/run_agent.py
```

**Terminal 2 — Technical Analyst:**
```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
AGENT=ta python scripts/run_agent.py
```

**Terminal 3 — Risk:**
```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
AGENT=risk python scripts/run_agent.py
```

**Terminal 4 — Executor:**
```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
AGENT=executor python scripts/run_agent.py
```

**Terminal 5 — Narrative (optional):**
```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
AGENT=narrative python scripts/run_agent.py
```

**Terminal 6 — Learner:**
```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
AGENT=learner python scripts/run_agent.py
```

Order: start **data_pipeline** first, then the others (any order). With `make run-local`, this order is handled for you.

---

### Step 6: Dashboard API (optional)

In a **7th terminal**:

```bash
cd /Users/davehamelink/dev/AI_Trading_Bot
source .venv/bin/activate
python -m dashboard_api.main
```

Then open **http://localhost:8000** in your browser.

---

## Quick reference

| What              | Command / URL                                      |
|-------------------|----------------------------------------------------|
| Run everything (Docker) | `docker compose up -d` (from project root)     |
| Run everything (local) | `make run-local` (Redis + venv required)          |
| Dashboard         | http://localhost:8000                              |
| View Docker logs  | `docker compose logs -f`                           |
| Stop Docker       | `docker compose down`                              |
| Run tests         | `make test` (with venv active)                     |

---

## If something fails

- **“Connection refused” to Redis** → Start Redis (Step 1) or use Docker.
- **“AGENT env var required”** → You must set `AGENT=...` when running `scripts/run_agent.py`.
- **Module not found** → Ensure you’re in the project root, venv is activated, and you ran `pip install -r requirements.txt`.

More: `Docs/DOC-008-Developer_Setup_Guide.md` and “Common Issues” there.
