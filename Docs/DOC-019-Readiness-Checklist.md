# PolyScalper AI — Readiness Checklist

**Purpose:** Consolidated action list for finalizing the snag list, configuration, keys, wallet setup, and security. Use as a runbook before going live or onboarding new developers.

---

## 1. Finalizing the Snag List (DOC-010)

### Open items to triage / close

| # | Severity | Action | Notes |
|---|----------|--------|-------|
| 21 | Info | Wire alert sender into callers | OpenRouter >5min unreachable, Executor place failure, Risk drawdown; LogAlertSender + WebhookAlertSender exist; add calls in agents |
| 1–5 | Low | Optional: improve redis_layer, base, utils coverage | 57–79% coverage; error-handling branches; low priority |
| 6 | Low | Verify Gamma API `condition_ids` format | When market_ids used, `/markets` param format; test against real Gamma API |
| 7 | Low | Optional E2E with real Gamma + Binance | Integration tests use mocks; optional for MVP |
| 8–20 | Info | Document / defer | Break-even formula, hypothesis thresholds, slippage cross-market, exposure decay, trade:log index, etc.; many are post-MVP |

### Resolved items

See DOC-010 §Resolved. No action needed.

---

## 2. Open Configuration Items

### Required to run trading (paper or live)

| Config / Env | Location | Action | Default / example |
|--------------|----------|--------|-------------------|
| **market_ids** | `config/defaults.yaml` `data_pipeline.market_ids` | Add Polymarket condition IDs to trade | `[]` (empty → no-op) |
| **stale_data_threshold_sec** | `config/defaults.yaml` or `POLYSCALPER_STALE_DATA_THRESHOLD_SEC` | 30s default; adjust if needed | 30 |
| **MODE** | env | `paper` \| `backtest` \| `live` | `paper` |

### Optional tuning (post-MVP)

| Config | Purpose |
|--------|---------|
| `risk.max_position_pct`, `daily_loss_cap_pct`, `drawdown_circuit_breaker` | Position sizing, loss caps |
| `hypotheses.odds_lag_min_move_bps`, `wyckoff_min_sweep_bps` | Hypothesis thresholds; tune on live data |
| `cost_model.payoff_fraction`, `gas_usd_per_trade` | Calibrate to live Polymarket |

---

## 3. Keys to Provide

| Key | Required for | Where to set | Notes |
|-----|--------------|--------------|-------|
| **POLYSCALPER_OPENROUTER_API_KEY** | Narrative agent, LLM calls | `.env` | Get at [openrouter.ai](https://openrouter.ai); $1/day cap default |
| **POLYGON_RPC_URL** | Data pipeline (Polymarket chain reads) | `.env` | e.g. Alchemy, Infura, public Polygon RPC |
| **POLYMARKET_CLOB_API_URL** | Live Executor (CLOB orders) | `.env` | Polymarket CLOB API base URL; paper mode does not need |
| **WALLET_PRIVATE_KEY** | Live Executor (sign orders) | `.env` | EIP-712 signing; **never commit**; paper mode does not need |
| **ALERT_WEBHOOK_URL** | Optional alerts | `.env` | Webhook for drawdown, failures, etc. |

**Paper mode:** Only `POLYSCALPER_OPENROUTER_API_KEY` needed for Narrative; others optional.

**Live mode:** All keys above required (except `ALERT_WEBHOOK_URL`).

---

## 4. Wallet Setup (Live Only)

| Step | Action |
|------|--------|
| 1 | Create or use existing Ethereum wallet compatible with Polymarket (MetaMask, etc.) |
| 2 | Fund wallet with MATIC (Polygon) for gas |
| 3 | Fund wallet with USDC on Polygon for trading |
| 4 | Export private key (secure method) and set `WALLET_PRIVATE_KEY` in `.env` |
| 5 | **Never** commit `.env` or any file containing the key |
| 6 | Consider hardware wallet / HSM for production (post-MVP) |

**Docs:** DOC-007 (Integration Technical Document), SPEC-004 (Executor), Polymarket docs for CLOB/EIP-712.

---

## 5. Security

| Item | Rule | Reference |
|------|------|-----------|
| No keys in repo | `.env` in `.gitignore`; use `.env.example` as template | CONTRIBUTING.md, DOC-008 |
| Keys from env only | Config loader and adapters read from `os.environ` | SPEC-000, SPEC-007 NFR-03 |
| No keys in images | Docker builds do not embed secrets; mount or inject at runtime | SPEC-008 NFR-04 |
| API key rotation | Document procedure; OpenRouter allows key rotation; wallet key rotation = new wallet | DEV-PLAN-002 Phase 5 |
| Audit | Executor logs trades; Risk/Executor state auditable via Redis | SPEC-004 NFR-03 |
| First live runs | Human oversight recommended; 500+ paper trades before live gate | S-000, ST-003 |

---

## 6. Quick Checklist Before Live

- [ ] Snag list reviewed; critical items closed or documented
- [ ] `market_ids` configured in config
- [ ] `POLYSCALPER_OPENROUTER_API_KEY` set (if using Narrative)
- [ ] `POLYGON_RPC_URL` set (data pipeline)
- [ ] `POLYMARKET_CLOB_API_URL` set (live only)
- [ ] `WALLET_PRIVATE_KEY` set (live only)
- [ ] `MODE=live` only after 500+ paper trades
- [ ] `.env` not committed; no keys in logs
- [ ] Redis running; Docker or local
- [ ] `make test` passes
