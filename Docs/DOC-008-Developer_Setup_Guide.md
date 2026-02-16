# PolyScalper AI — Developer Setup Guide

**Purpose:** Get new developer running stack and tests quickly. No keys/secrets in repo.

**References:** S-008, S-000, DOC-007.

---

## 1. Prerequisites

| Requirement | Version | Purpose |
|-------------|---------|---------|
| **Python** | 3.10+ | Agent runtime |
| **Redis** | 6.x+ | Message bus and shared state |
| **Docker** (optional) | 20.x+ | Full-stack deployment; Redis + agents |
| **Node.js** (optional) | 18+ | Dashboard frontend build (for Docker) |
| **Git** | — | Repository |

**Optional (for full integration):** Polygon RPC URL, OpenRouter API key, Polymarket wallet (live execution only; paper mode doesn't need)

---

## 2. Repository Structure

```
AI_Trading_Bot/
├── Docs/                    # PRDs, specs, this guide
│   ├── DOC-000-PRD-Index.md … DOC-010-Snag_List.md
│   ├── Architecture_Specs/   # S-000 through S-008
│   └── Strategy_Specs/      # ST-001 through ST-005
├── src/                     # Implementation
│   ├── agents/              # TA, Risk, Executor, Narrative, Learner
│   ├── dashboard_api/       # FastAPI backend (SPEC-008)
│   ├── alerting/            # Alert sender (log, webhook)
│   ├── metrics/             # STRAT-005 success metrics
│   └── ...
├── dashboard/               # React frontend (Vite)
├── scripts/                 # run_agent.py, benchmark
├── tests/
├── docker-compose.yml       # Full stack (SPEC-008)
├── Dockerfile
├── .env.example             # Template; never commit .env
└── requirements.txt
```

---

## 3. Environment Variables

Create `.env` from `.env.example`. **Never commit `.env` or any file containing secrets.**

| Variable | Required | Description |
|----------|----------|-------------|
| `REDIS_URL` | Docker / override | Redis connection (e.g. `redis://localhost:6379/0` or `redis://redis:6379/0` in compose) |
| `POLYSCALPER_REDIS_HOST` | No (default localhost) | Override Redis host |
| `POLYSCALPER_REDIS_PORT` | No (default 6379) | Override Redis port |
| `OPENROUTER_API_KEY` | For Narrative | OpenRouter API key |
| `POLYGON_RPC_URL` | For Polymarket | Polygon RPC endpoint |
| `POLYMARKET_CLOB_API_URL` | For Executor (live) | CLOB API base URL |
| `WALLET_PRIVATE_KEY` | For live only | User wallet; paper mode does not need |
| `MODE` | No | `paper` (default) \| `backtest` \| `live` |
| `ALERT_WEBHOOK_URL` | No | Optional webhook for alerts (POST JSON payload) |
| `DASHBOARD_PORT` | No (default 8000) | Dashboard API port |

**Config file:** Per S-000, config uses canonical parameter names. Example: `config/defaults.yaml` or env overrides.

---

## 4. Local Setup (Development)

### Option A: Redis + Python (minimal)

1. **Install Redis**
   ```bash
   # macOS (Homebrew)
   brew install redis && brew services start redis
   
   # Linux (apt)
   sudo apt install redis-server && sudo systemctl start redis
   ```

2. **Clone and install**
   ```bash
   git clone <repo-url>
   cd AI_Trading_Bot
   python -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   pip install -r requirements-dev.txt   # for tests
   ```

3. **Set env**
   ```bash
   cp .env.example .env
   # Edit .env: set POLYSCALPER_REDIS_* or REDIS_URL, OPENROUTER_API_KEY (if using Narrative)
   ```

4. **Run agents**
   ```bash
   # Single agent (AGENT env selects which)
   AGENT=data_pipeline python scripts/run_agent.py
   AGENT=ta python scripts/run_agent.py
   AGENT=risk python scripts/run_agent.py
   AGENT=executor python scripts/run_agent.py
   AGENT=narrative python scripts/run_agent.py
   AGENT=learner python scripts/run_agent.py
   ```

5. **Run dashboard API**
   ```bash
   python -m dashboard_api.main
   # Open http://localhost:8000
   # API: http://localhost:8000/api/health, /api/metrics, /api/trade-log, etc.
   ```

### Option B: Docker (full stack)

```bash
# Build and bring up Redis + all agents + dashboard
docker compose up -d

# View logs
docker compose logs -f

# Dashboard at http://localhost:8000
# Paper mode is default (MODE=paper)
```

---

## 5. Running Tests

Per DOC-006-Testing_Strategy.md and S-000 NFR-08:

```bash
# All tests (unit + integration + e2e)
make test

# Unit only
make test-unit

# Integration
make test-integration

# Coverage
make coverage
```

- **Unit:** `tests/unit/` — use fakeredis, no real Redis
- **Integration:** `tests/integration/` — use fakeredis
- **E2E:** `tests/e2e/` — full pipeline, dashboard API

---

## 6. Paper Mode (Recommended for Dev)

- **Default:** `MODE=paper` — Full pipeline runs; Executor logs only; no CLOB submit.
- **Safe:** No real orders; Meta-Learner still receives trade log; learning loop exercises.
- **Gate:** 500+ paper trades before live (per S-000, ST-003).

---

## 7. Minimum Local Deployment

Per PRD §1.2 and S-008 NFR-02: **CPU:** Quad-core | **RAM:** 8GB | **Network:** Stable broadband

---

## 8. Common Issues

| Issue | Resolution |
|-------|------------|
| Redis connection refused | Ensure Redis is running; check `REDIS_URL` |
| OpenRouter timeout | Check API key; fallback to rule-based (LLM weight 0) |
| Polymarket data stale | Check Polygon RPC; `stale_data_threshold` (30s) triggers halt |
| Config not found | Use `config/defaults.yaml` or env; canonical names per S-000 §9.2 |
| Keys in repo | Never commit `.env`; use `.env.example` as template |

---

## 9. Where to Go Next

| Goal | Document |
|------|----------|
| **Config, keys, wallet, go-live** | [DOC-019 Readiness Checklist](DOC-019-Readiness-Checklist.md) |
| Understand system flows | DOC-007 Integration Technical Document |
| Implement an agent | Architecture_Specs/ (S-001 through S-008) |
| Strategy / signal contract | Strategy_Specs/, DOC-003 Strategy PRD |
| Testing at gates | DOC-006 Testing Strategy |
| Phase order | DOC-005 Roadmap |
| Technical decisions | ADRs/ |
