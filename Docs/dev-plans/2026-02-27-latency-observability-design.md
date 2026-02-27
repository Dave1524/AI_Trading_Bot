# Latency Observability Design
Date: 2026-02-27
Status: Approved

## Goal
Full performance observability for the PolyScalper AI critical path and async agents.
Primary use case: track latency through Data Pipeline → TA → Risk Manager → Executor
to detect SLA violations (<500ms) and performance regressions.

## Scope
- All 6 agents: Data Pipeline, TA, Risk, Executor, Narrative, Meta-Learner
- Intra-stage detail per agent (not just per-agent totals)
- Redis operations and API calls tracked where relevant
- Failed/halted cycles included in tracking

## Architecture: Three-Layer Stack

### Layer 1: Event Emission (Distributed)
Each agent emits LatencyEvents at key processing stages.
No central coordinator — agents self-report.

### Layer 2: Redis Streams Storage
- Single stream: `latency:events`
- Rolling window: last 1000 entries (~8 hours)
- Archive to SQLite `latency_events` table every 500 cycles
- Max memory: ~10MB

### Layer 3: API + Dashboard
- FastAPI endpoints expose aggregated stats
- React dashboard adds "Latency" tab with trend chart + cycle table

## Data Contract

```python
@dataclass
class LatencyEvent:
    cycle_id: str              # e.g. "cycle_2026-02-27T14:30:00Z"
    agent_name: str            # "data_pipeline", "ta_agent", etc.
    stage_name: str            # "ingest", "signal_generation", etc.
    start_ms: int              # Epoch milliseconds
    end_ms: int                # Epoch milliseconds
    duration_ms: int           # end_ms - start_ms
    status: str                # "success", "failure", "timeout"
    error_msg: Optional[str]
    metadata: dict             # Agent-specific context
```

## Instrumentation Points

| Agent          | Stages                                              |
|----------------|-----------------------------------------------------|
| Data Pipeline  | ingest, preprocessing, publish                      |
| TA Agent       | signal_generation, probability_calc                 |
| Risk Manager   | eligibility_check, position_sizing, risk_eval       |
| Executor       | signal_fusion, order_validation, execution          |
| Narrative      | sentiment_analysis, weight_update                   |
| Meta-Learner   | backtesting, weight_calibration                     |

## Redis Stream Schema

```
Stream key: latency:events
Max entries: 1000 (XTRIM MAXLEN 1000)
Entry fields: cycle_id, agent_name, stage_name, start_ms, end_ms,
              duration_ms, status, error_msg, metadata_json
```

## SQLite Archive Schema

```sql
CREATE TABLE latency_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    stage_name TEXT NOT NULL,
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    status TEXT NOT NULL,
    error_msg TEXT,
    metadata TEXT,  -- JSON string
    archived_at INTEGER NOT NULL
);
CREATE INDEX idx_latency_cycle ON latency_events(cycle_id);
CREATE INDEX idx_latency_agent ON latency_events(agent_name);
CREATE INDEX idx_latency_start ON latency_events(start_ms);
```

## API Endpoints

```
GET /api/metrics/latency                    # All stages, last N cycles
GET /api/metrics/latency?stage=ta_agent     # Filter by agent
GET /api/metrics/latency?cycle_id=<id>      # Full trace for one cycle
GET /api/metrics/latency/summary            # p50/p95/p99 per stage
```

## Dashboard Widget

New "Latency" tab in React frontend:
- Line chart: p95 latency per stage over last N cycles
- Table: last 20 cycles with end-to-end duration + SLA status
- Color coding: green <500ms, yellow 400-500ms, red >500ms

## SLA
Critical path (Data → TA → Risk → Executor): < 500ms end-to-end
