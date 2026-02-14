# PolyScalper AI — Specs

Technical specifications derived from the [DOC-002 PolyScalper Architecture PRD](../DOC-002-PolyScalper_Architecture_PRD.md). For signal contract, cost model, and playbook, see the [DOC-003 Strategy PRD](../DOC-003-PolyScalper_Strategy_PRD.md).

## Spec Index

| Spec | Title |
|------|--------|
| [SPEC-000](SPEC-000-architecture-foundation.md) | Architecture Foundation and Conventions |
| [SPEC-001](SPEC-001-data-acquisition-pipeline.md) | Data Acquisition Pipeline |
| [SPEC-002](SPEC-002-technical-analyst-agent.md) | Technical Analyst Agent |
| [SPEC-003](SPEC-003-risk-management-agent.md) | Risk Management and Position Sizing Agent |
| [SPEC-004](SPEC-004-trader-executor-agent.md) | Trader/Executor Agent |
| [SPEC-005](SPEC-005-narrative-detection-agent.md) | Narrative Detection Agent |
| [SPEC-006](SPEC-006-meta-learner-backtester-agent.md) | Meta-Learner and Backtester Agent |
| [SPEC-007](SPEC-007-openrouter-integration.md) | OpenRouter Integration |
| [SPEC-008](SPEC-008-infrastructure-deployment.md) | Infrastructure and Deployment |

## Dependency Summary

```
SPEC-000 (Foundation)
  → SPEC-001 (Data Pipeline)
  → SPEC-007 (OpenRouter)
  → SPEC-002 (TA), SPEC-003 (Risk), SPEC-005 (Narrative)
  → SPEC-006 (Meta-Learner)
  → SPEC-004 (Executor)
  → SPEC-008 (Infrastructure)
```

- **SPEC-000** is the base: protocol, Redis schema, failure modes, config. All other specs depend on it.
- **SPEC-001** and **SPEC-007** depend only on SPEC-000.
- **SPEC-002**, **SPEC-003**, **SPEC-005** depend on SPEC-001 (and SPEC-007 where applicable).
- **SPEC-006** depends on SPEC-001, SPEC-007; defines trade log contract consumed from SPEC-004.
- **SPEC-004** depends on SPEC-002, SPEC-003, SPEC-006, SPEC-000.
- **SPEC-008** depends on SPEC-004 (dashboard data) and all features (docs, deployment).

Recommended implementation order: 000 → 001, 007 → 002, 003, 005 → 006 → 004 → 008.
