# Sprint 4 — Cloud Deployment + Live-Learning Readiness

**Source:** [Notion Sprint 4 — Cloud Deployment + Live-Learning Readiness](https://app.notion.com/p/Feature-Sprint-4-Cloud-Deployment-Live-Learning-Readiness-3738d7681ede81f0baa5cc5fce1b2d32)  
**Date:** 2026-06-10  
**Verdict:** `keep-four-stories`  
**Recommended order:** `241 -> 242 -> 243 -> 244`

## Final stories

| ID | Title | Track | Effort | Depends on | Brief |
|---|---|---|---|---|---|
| 241 | Cloud deployment, paper mode: persistent engine host + Vercel dashboard | Shared ops | M | - | [story-241-cloud-deployment-paper-mode.md](story-241-cloud-deployment-paper-mode.md) |
| 242 | Durable trade ledger + learner weight provenance | Polymarket learner/storage | M | 241 for cloud persistence verification only | [story-242-durable-ledger-weight-provenance.md](story-242-durable-ledger-weight-provenance.md) |
| 243 | Champion/challenger shadow evaluation of learner weights | Polymarket learner/evaluation | L | 242 | [story-243-champion-challenger-shadow-evaluation.md](story-243-champion-challenger-shadow-evaluation.md) |
| 244 | Drift/regime gating + controlled live cutover | Shared safety | L | 243 + existing HL RegimeClassifier path | [story-244-drift-regime-gating-live-cutover.md](story-244-drift-regime-gating-live-cutover.md) |

## Review verdict

The feature is directionally sound: cloud readiness and live-learning readiness are the right next constraints before capital is exposed. Keep the four stories as written, but clarify the dependency shape. Story 242's provenance code can start before cloud deployment; only its persistent-volume verification depends on Story 241. Story 243 depends on 242 because promotions must write through an auditable provenance path. Story 244 is last because live mode must wait for shadow evaluation evidence and regime/drift gating.

Sprint 3 surfaces already exist in this repo: per-regime learner keys, `system:metrics:llm_cost_per_decision`, `rag_enabled`, and `RegimeClassifierAgent` wiring are present. Sprint 4 briefs therefore build on those interfaces instead of re-implementing Sprint 3.

## Sequencing

241 and the code portion of 242 can run in parallel. 241 is an operations/deployment slice; 242 is a storage/provenance slice. 243 must wait for 242 because challenger promotions need durable evidence and rollback. 244 must wait for 243 because live cutover is not allowed until the challenger process proves out-of-sample improvement.

The only intentional cross-track story is 241. Stories 242 and 243 are Polymarket learner/storage work and must not introduce Hyperliquid imports. Story 244 may read both the Polymarket `system:regime:current` path and the existing HL `hl:regime:current:{symbol}` path, but learning must remain outside deterministic risk gates.

## Review findings

- `scripts/run_hl.py` currently creates `RedisClient(RedisConfig())`, which ignores `REDIS_URL`; cloud/Compose service work must route through loaded config so the HL stack talks to co-located Redis.
- `frontend/api/client.ts` hardcodes `API_BASE = "/api"`; a Vercel-hosted frontend needs `VITE_API_BASE_URL`, defaulting to `/api` locally.
- `learner_weight_history` currently stores only `ts`, `weights_json`, and `trigger`; Story 242 needs data-window provenance to answer which trades produced a weight set.
- Live capital remains out of scope until 243 produces promotion evidence and 244's cutover checklist passes.

## Common guardrails

- Paper mode first. No story before 244 enables live order placement.
- Any new Redis key must be added through `src/redis_layer/keys.py` and `KEY_REGISTRY`; never hand-build keys.
- Do not let learning adjust risk caps, daily loss cap, drawdown circuit breaker, `system:data_stale`, `hl:kill_switch`, or circuit-breaker behavior.
- Use repo commands: `make lint`, `make test-unit`, `make test-hl`, and `npm run test:ui` as applicable. Do not use raw `pytest`.
