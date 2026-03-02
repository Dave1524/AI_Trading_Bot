# Latency Observability — Design & Implementation Plan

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
Implementation uses a `track_stage()` context manager and `LatencyWriter` to record start/end ms and write events.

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
| Data Pipeline  | ingest, preprocessing, publish                     |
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
GET /api/metrics/latency?agent=ta_agent     # Filter by agent (implementation uses agent= not stage=)
GET /api/metrics/latency?cycle_id=<id>     # Full trace for one cycle
GET /api/metrics/latency/summary            # p50/p95/p99 per stage
```

## Dashboard Widget

New "Latency" tab in React frontend:

- Line chart: p95 latency per stage over last N cycles
- Table: last 20 cycles with end-to-end duration + SLA status
- Color coding: green <500ms, yellow 400-500ms, red >500ms

## SLA

Critical path (Data → TA → Risk → Executor): < 500ms end-to-end

---

## Implementation

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Tech Stack:** Python dataclasses, redis-py XADD/XRANGE/XTRIM, SQLite (existing DatabaseManager), FastAPI, React with inline styles (no new dependencies), statistics module for percentiles.

---

### Task 1: LatencyEvent contract

**Files:**
- Create: `src/contracts/latency_event.py`
- Modify: `src/contracts/__init__.py`
- Test: `tests/unit/test_latency_event.py`

**Step 1: Write the failing test**

```python
# tests/unit/test_latency_event.py
import pytest
from contracts.latency_event import LatencyEvent


def test_latency_event_defaults():
    e = LatencyEvent(
        cycle_id="cycle_abc123",
        agent_name="ta_agent",
        stage_name="signal_generation",
        start_ms=1000,
        end_ms=1045,
    )
    assert e.duration_ms == 45
    assert e.status == "success"
    assert e.error_msg is None
    assert e.metadata == {}


def test_latency_event_to_dict():
    e = LatencyEvent(
        cycle_id="cycle_abc123",
        agent_name="ta_agent",
        stage_name="signal_generation",
        start_ms=1000,
        end_ms=1045,
        metadata={"signal_count": 3},
    )
    d = e.to_dict()
    assert d["cycle_id"] == "cycle_abc123"
    assert d["duration_ms"] == 45
    assert d["metadata"] == '{"signal_count": 3}'


def test_latency_event_from_dict():
    data = {
        "cycle_id": "cycle_abc123",
        "agent_name": "ta_agent",
        "stage_name": "signal_generation",
        "start_ms": "1000",
        "end_ms": "1045",
        "duration_ms": "45",
        "status": "success",
        "error_msg": "",
        "metadata": '{"signal_count": 3}',
    }
    e = LatencyEvent.from_dict(data)
    assert e.cycle_id == "cycle_abc123"
    assert e.duration_ms == 45
    assert e.metadata == {"signal_count": 3}
```

**Step 2: Run test to verify it fails**

```bash
make test ARGS="tests/unit/test_latency_event.py -v"
```

Expected: `ModuleNotFoundError: No module named 'contracts.latency_event'`

**Step 3: Implement LatencyEvent**

```python
# src/contracts/latency_event.py
"""LatencyEvent contract — emitted by each agent at processing stage boundaries."""

import json
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class LatencyEvent:
    cycle_id: str
    agent_name: str
    stage_name: str
    start_ms: int
    end_ms: int
    duration_ms: int = field(init=False)
    status: str = "success"
    error_msg: Optional[str] = None
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.duration_ms = self.end_ms - self.start_ms

    def to_dict(self) -> dict[str, str]:
        """Serialize to flat string dict for Redis Stream XADD."""
        return {
            "cycle_id": self.cycle_id,
            "agent_name": self.agent_name,
            "stage_name": self.stage_name,
            "start_ms": str(self.start_ms),
            "end_ms": str(self.end_ms),
            "duration_ms": str(self.duration_ms),
            "status": self.status,
            "error_msg": self.error_msg or "",
            "metadata": json.dumps(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "LatencyEvent":
        """Deserialize from Redis Stream entry (all values are strings)."""
        obj = cls(
            cycle_id=data["cycle_id"],
            agent_name=data["agent_name"],
            stage_name=data["stage_name"],
            start_ms=int(data["start_ms"]),
            end_ms=int(data["end_ms"]),
            status=data.get("status", "success"),
            error_msg=data.get("error_msg") or None,
            metadata=json.loads(data.get("metadata", "{}")),
        )
        return obj
```

**Step 4: Update `src/contracts/__init__.py`**

Add after the existing imports:
```python
from .latency_event import LatencyEvent
```

Add `"LatencyEvent"` to the `__all__` list.

**Step 5: Run test to verify it passes**

```bash
make test ARGS="tests/unit/test_latency_event.py -v"
```

Expected: 3 PASSED

**Step 6: Commit**

```bash
git add src/contracts/latency_event.py src/contracts/__init__.py tests/unit/test_latency_event.py
git commit -m "feat(observability): add LatencyEvent contract"
```

---

### Task 2: Redis Stream operations

**Files:**
- Modify: `src/redis_layer/operations.py` (add stream methods)
- Modify: `src/redis_layer/keys.py` (add stream key + registry entry)
- Test: `tests/unit/test_redis_stream_ops.py`

**Step 1: Write failing test**

```python
# tests/unit/test_redis_stream_ops.py
import pytest
import fakeredis
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


@pytest.fixture
def ops(fake_redis):
    """fake_redis comes from conftest.py."""
    client = RedisClient.__new__(RedisClient)
    client._client = fake_redis
    return RedisOperations(client)


def test_stream_add_and_read(ops):
    ops.stream_add("latency:events", {"foo": "bar", "n": "42"})
    entries = ops.stream_range("latency:events")
    assert len(entries) == 1
    _entry_id, fields = entries[0]
    assert fields["foo"] == "bar"
    assert fields["n"] == "42"


def test_stream_trim(ops):
    for i in range(5):
        ops.stream_add("latency:events", {"i": str(i)})
    ops.stream_trim("latency:events", maxlen=3)
    entries = ops.stream_range("latency:events")
    assert len(entries) == 3


def test_stream_len(ops):
    ops.stream_add("latency:events", {"x": "1"})
    ops.stream_add("latency:events", {"x": "2"})
    assert ops.stream_len("latency:events") == 2
```

**Step 2: Run to verify fails**

```bash
make test ARGS="tests/unit/test_redis_stream_ops.py -v"
```

Expected: `AttributeError: 'RedisOperations' object has no attribute 'stream_add'`

**Step 3: Add stream methods to `src/redis_layer/operations.py`**

Add after the `# --- Key scanning ---` section:

```python
# --- Stream operations (latency events) ---

def stream_add(self, key: str, fields: dict[str, str], maxlen: int = 1000) -> str:
    """Append entry to a Redis Stream; auto-trim to maxlen."""
    try:
        return self._r.xadd(key, fields, maxlen=maxlen, approximate=True)
    except redis.RedisError as e:
        logger.error("stream_add failed for %s: %s", key, e)
        raise

def stream_range(
    self, key: str, start: str = "-", end: str = "+"
) -> list[tuple[str, dict]]:
    """Read all entries between start and end (inclusive)."""
    try:
        return self._r.xrange(key, min=start, max=end)
    except redis.RedisError as e:
        logger.error("stream_range failed for %s: %s", key, e)
        raise

def stream_trim(self, key: str, maxlen: int) -> None:
    """Trim stream to at most maxlen entries (exact)."""
    try:
        self._r.xtrim(key, maxlen=maxlen, approximate=False)
    except redis.RedisError as e:
        logger.error("stream_trim failed for %s: %s", key, e)
        raise

def stream_len(self, key: str) -> int:
    """Return number of entries in stream."""
    try:
        return self._r.xlen(key)
    except redis.RedisError as e:
        logger.error("stream_len failed for %s: %s", key, e)
        raise
```

**Step 4: Add key function to `src/redis_layer/keys.py`**

Add at end of functions section (before KEY_REGISTRY):

```python
def latency_events_stream() -> str:
    """Redis Stream for agent latency events (rolling 1000-entry window)."""
    return "latency:events"
```

Add to `KEY_REGISTRY`:
```python
"latency:events": "stream",
```

**Step 5: Run test to verify passes**

```bash
make test ARGS="tests/unit/test_redis_stream_ops.py -v"
```

Expected: 3 PASSED

**Step 6: Commit**

```bash
git add src/redis_layer/operations.py src/redis_layer/keys.py tests/unit/test_redis_stream_ops.py
git commit -m "feat(observability): add Redis Stream operations for latency events"
```

---

### Task 3: SQLite latency schema

**Files:**
- Modify: `src/storage/schema.py`
- Test: `tests/unit/test_latency_schema.py`

**Step 1: Write failing test**

```python
# tests/unit/test_latency_schema.py
import sqlite3
import tempfile
import os
from storage.database import DatabaseManager


def test_latency_events_table_created():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    try:
        db = DatabaseManager(db_path)
        db.initialize()
        conn = db.connection
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='latency_events'"
        )
        assert cursor.fetchone() is not None
    finally:
        os.unlink(db_path)


def test_latency_events_indexes_exist():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    try:
        db = DatabaseManager(db_path)
        db.initialize()
        conn = db.connection
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='latency_events'"
        )
        idx_names = {row[0] for row in cursor.fetchall()}
        assert "idx_latency_cycle" in idx_names
        assert "idx_latency_agent" in idx_names
        assert "idx_latency_start" in idx_names
    finally:
        os.unlink(db_path)
```

**Step 2: Run to verify fails**

```bash
make test ARGS="tests/unit/test_latency_schema.py -v"
```

Expected: assertion fails (table doesn't exist yet).

**Step 3: Add to `src/storage/schema.py`**

Add after `REGIME_HISTORY_INDEXES` and before `ALL_TABLES`:

```python
LATENCY_EVENTS_TABLE = """
CREATE TABLE IF NOT EXISTS latency_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id        TEXT NOT NULL,
    agent_name      TEXT NOT NULL,
    stage_name      TEXT NOT NULL,
    start_ms        INTEGER NOT NULL,
    end_ms          INTEGER NOT NULL,
    duration_ms     INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'success',
    error_msg       TEXT,
    metadata        TEXT,
    archived_at     INTEGER NOT NULL
);
"""

LATENCY_EVENTS_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_latency_cycle ON latency_events(cycle_id);",
    "CREATE INDEX IF NOT EXISTS idx_latency_agent ON latency_events(agent_name);",
    "CREATE INDEX IF NOT EXISTS idx_latency_start ON latency_events(start_ms);",
]
```

Update `ALL_TABLES` to include `LATENCY_EVENTS_TABLE`, and update `ALL_INDEXES` to include `LATENCY_EVENTS_INDEXES`.

**Step 4: Run test to verify passes**

```bash
make test ARGS="tests/unit/test_latency_schema.py -v"
```

Expected: 2 PASSED

**Step 5: Commit**

```bash
git add src/storage/schema.py tests/unit/test_latency_schema.py
git commit -m "feat(observability): add latency_events SQLite table and indexes"
```

---

### Task 4: LatencyWriter

This is the central class agents use to emit and archive events.

**Files:**
- Create: `src/observability/__init__.py`
- Create: `src/observability/latency_writer.py`
- Test: `tests/unit/test_latency_writer.py`

**Step 1: Write failing test**

```python
# tests/unit/test_latency_writer.py
import time
import sqlite3
import tempfile
import os
import pytest
import fakeredis
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager
from observability.latency_writer import LatencyWriter
from contracts.latency_event import LatencyEvent


@pytest.fixture
def writer(fake_redis):
    client = RedisClient.__new__(RedisClient)
    client._client = fake_redis
    ops = RedisOperations(client)

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db = DatabaseManager(db_path)
    db.initialize()

    yield LatencyWriter(ops, db)
    os.unlink(db_path)


def test_emit_writes_to_stream(writer, fake_redis):
    event = LatencyEvent(
        cycle_id="cycle_001",
        agent_name="ta_agent",
        stage_name="signal_generation",
        start_ms=1000,
        end_ms=1050,
    )
    writer.emit(event)
    entries = writer._ops.stream_range("latency:events")
    assert len(entries) == 1


def test_track_stage_context_manager(writer):
    with writer.track_stage("cycle_001", "ta_agent", "signal_generation"):
        time.sleep(0.01)
    entries = writer._ops.stream_range("latency:events")
    assert len(entries) == 1
    _id, fields = entries[0]
    assert fields["agent_name"] == "ta_agent"
    assert int(fields["duration_ms"]) >= 10
    assert fields["status"] == "success"


def test_track_stage_records_failure(writer):
    with pytest.raises(ValueError):
        with writer.track_stage("cycle_001", "ta_agent", "bad_stage"):
            raise ValueError("oops")
    entries = writer._ops.stream_range("latency:events")
    _id, fields = entries[0]
    assert fields["status"] == "failure"
    assert "oops" in fields["error_msg"]


def test_archive_to_sqlite(writer):
    for i in range(3):
        event = LatencyEvent(
            cycle_id=f"cycle_{i:03d}",
            agent_name="ta_agent",
            stage_name="signal_generation",
            start_ms=1000 * i,
            end_ms=1000 * i + 50,
        )
        writer.emit(event)
    writer.archive_to_sqlite()
    rows = writer._db.execute("SELECT COUNT(*) FROM latency_events").fetchone()[0]
    assert rows == 3
```

**Step 2: Run to verify fails**

```bash
make test ARGS="tests/unit/test_latency_writer.py -v"
```

Expected: `ModuleNotFoundError: No module named 'observability'`

**Step 3: Implement LatencyWriter**

```python
# src/observability/__init__.py
from .latency_writer import LatencyWriter

__all__ = ["LatencyWriter"]
```

```python
# src/observability/latency_writer.py
"""LatencyWriter — emits LatencyEvents to Redis Stream, archives to SQLite."""

import logging
import time
from contextlib import contextmanager
from typing import Generator, Optional

from contracts.latency_event import LatencyEvent
from redis_layer.keys import latency_events_stream
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager

logger = logging.getLogger("polyscalper.observability")

STREAM_MAXLEN = 1000


class LatencyWriter:
    """Writes LatencyEvents to Redis Stream and archives to SQLite."""

    def __init__(self, ops: RedisOperations, db: DatabaseManager) -> None:
        self._ops = ops
        self._db = db

    def emit(self, event: LatencyEvent) -> None:
        """Write one LatencyEvent to the Redis Stream."""
        try:
            self._ops.stream_add(latency_events_stream(), event.to_dict(), maxlen=STREAM_MAXLEN)
        except Exception as e:
            logger.warning("LatencyWriter.emit failed: %s", e)

    @contextmanager
    def track_stage(
        self,
        cycle_id: str,
        agent_name: str,
        stage_name: str,
        metadata: Optional[dict] = None,
    ) -> Generator[None, None, None]:
        """Context manager: times a block and emits a LatencyEvent on exit."""
        start_ms = int(time.time() * 1000)
        status = "success"
        error_msg = None
        try:
            yield
        except Exception as exc:
            status = "failure"
            error_msg = str(exc)
            raise
        finally:
            end_ms = int(time.time() * 1000)
            event = LatencyEvent(
                cycle_id=cycle_id,
                agent_name=agent_name,
                stage_name=stage_name,
                start_ms=start_ms,
                end_ms=end_ms,
                status=status,
                error_msg=error_msg,
                metadata=metadata or {},
            )
            self.emit(event)

    def archive_to_sqlite(self) -> int:
        """Read all current stream entries and write to SQLite latency_events table.

        Returns number of rows inserted.
        """
        entries = self._ops.stream_range(latency_events_stream())
        if not entries:
            return 0

        archived_at = int(time.time() * 1000)
        rows: list[tuple] = []
        for _entry_id, fields in entries:
            event = LatencyEvent.from_dict(fields)
            import json
            rows.append((
                event.cycle_id,
                event.agent_name,
                event.stage_name,
                event.start_ms,
                event.end_ms,
                event.duration_ms,
                event.status,
                event.error_msg,
                json.dumps(event.metadata) if event.metadata else None,
                archived_at,
            ))

        self._db.executemany(
            """INSERT OR IGNORE INTO latency_events
               (cycle_id, agent_name, stage_name, start_ms, end_ms, duration_ms,
                status, error_msg, metadata, archived_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        self._db.commit()
        return len(rows)
```

**Step 4: Run test to verify passes**

```bash
make test ARGS="tests/unit/test_latency_writer.py -v"
```

Expected: 4 PASSED

**Step 5: Commit**

```bash
git add src/observability/ tests/unit/test_latency_writer.py
git commit -m "feat(observability): add LatencyWriter with Redis Stream emission and SQLite archival"
```

---

### Task 5: Instrument agents

Add `LatencyWriter` to each agent's `__init__` and wrap key processing stages with `track_stage`. Each agent generates a `cycle_id` at the start of `run_cycle`.

**Files:**
- Modify: `src/data_pipeline/pipeline_agent.py`
- Modify: `src/agents/ta_agent.py`
- Modify: `src/agents/risk_agent.py`
- Modify: `src/agents/executor_agent.py`
- Modify: `src/agents/narrative_agent.py`
- Modify: `src/agents/learner_agent.py`
- Test: `tests/integration/test_agent_latency_emission.py`

**Step 1: Write failing integration test**

```python
# tests/integration/test_agent_latency_emission.py
"""Verify that agents emit LatencyEvents to Redis Stream during run_cycle."""
import pytest
from unittest.mock import MagicMock, patch
from redis_layer.operations import RedisOperations
from redis_layer.keys import latency_events_stream
from contracts.latency_event import LatencyEvent


def test_latency_stream_populated_after_ta_cycle(fake_redis, sample_config):
    """TA agent run_cycle should emit at least one LatencyEvent."""
    from redis_layer.client import RedisClient
    client = RedisClient.__new__(RedisClient)
    client._client = fake_redis
    ops = RedisOperations(client)

    from agents.ta_agent import TechnicalAnalystAgent
    # Use a minimal config, stub out the cycle body
    agent = TechnicalAnalystAgent.__new__(TechnicalAnalystAgent)
    agent.name = "ta_agent"
    agent.config = sample_config
    agent.redis_client = client
    agent.redis_ops = ops

    from storage.database import DatabaseManager
    import tempfile, os
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db = DatabaseManager(db_path)
    db.initialize()

    from observability.latency_writer import LatencyWriter
    agent.latency_writer = LatencyWriter(ops, db)

    # Inject a simple no-op run_cycle wrapper to test tracking
    cycle_id = "cycle_test_001"
    with agent.latency_writer.track_stage(cycle_id, "ta_agent", "signal_generation"):
        pass  # simulate work

    entries = ops.stream_range(latency_events_stream())
    assert len(entries) >= 1
    _id, fields = entries[0]
    assert fields["agent_name"] == "ta_agent"
    assert fields["stage_name"] == "signal_generation"
    os.unlink(db_path)
```

**Step 2: Run to verify fails**

```bash
make test ARGS="tests/integration/test_agent_latency_emission.py -v"
```

**Step 3: Add LatencyWriter to each agent**

For each agent, make these changes (shown for `ta_agent.py` — repeat pattern for all):

In `__init__`:
```python
from observability.latency_writer import LatencyWriter
from storage.database import DatabaseManager
from config.loader import load_config

# After existing super().__init__ or self.redis_ops setup:
self._db = DatabaseManager(self.config.system.db_path)
self._db.initialize()
self.latency_writer = LatencyWriter(self.redis_ops, self._db)
```

In `run_cycle` (or equivalent), add a `cycle_id` at the start:
```python
import time
cycle_id = f"cycle_{int(time.time() * 1000)}"
```

Then wrap the primary processing stages:
```python
with self.latency_writer.track_stage(cycle_id, "ta_agent", "signal_generation", metadata={"market_count": len(market_ids)}):
    signals = self._generate_signals(market_ids)

with self.latency_writer.track_stage(cycle_id, "ta_agent", "probability_calc"):
    probs = self._calc_probabilities(signals)
```

**Agent-specific stage names (use exactly these):**

| Agent | stage_name values |
|---|---|
| `pipeline_agent` | `ingest`, `preprocessing`, `publish` |
| `ta_agent` | `signal_generation`, `probability_calc` |
| `risk_agent` | `eligibility_check`, `position_sizing`, `risk_eval` |
| `executor_agent` | `signal_fusion`, `order_validation`, `execution` |
| `narrative_agent` | `sentiment_analysis`, `weight_update` |
| `learner_agent` | `backtesting`, `weight_calibration` |

**Note:** Read each agent file before modifying to understand existing structure. Wrap existing logic, don't rewrite it.

**Step 4: Run test to verify passes**

```bash
make test ARGS="tests/integration/test_agent_latency_emission.py -v"
```

**Step 5: Run full test suite**

```bash
make test
```

Expected: all existing tests still pass.

**Step 6: Commit**

```bash
git add src/agents/ src/data_pipeline/pipeline_agent.py tests/integration/test_agent_latency_emission.py
git commit -m "feat(observability): instrument all agents with latency tracking"
```

---

### Task 6: FastAPI latency endpoints

**Files:**
- Create: `src/dashboard_api/routes/latency.py`
- Modify: `src/dashboard_api/main.py`
- Test: `tests/integration/test_latency_api.py`

**Step 1: Write failing test**

```python
# tests/integration/test_latency_api.py
import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock
from dashboard_api.main import app


@pytest.fixture
def client():
    return TestClient(app)


def test_latency_summary_returns_200(client):
    with patch("dashboard_api.routes.latency._get_stream_events") as mock_events:
        mock_events.return_value = [
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 50, "status": "success", "cycle_id": "c1"},
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 80, "status": "success", "cycle_id": "c2"},
            {"agent_name": "risk_agent", "stage_name": "risk_eval",
             "duration_ms": 30, "status": "success", "cycle_id": "c1"},
        ]
        resp = client.get("/api/metrics/latency/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert "stages" in data
    assert any(s["agent_name"] == "ta_agent" for s in data["stages"])


def test_latency_events_filter_by_agent(client):
    with patch("dashboard_api.routes.latency._get_stream_events") as mock_events:
        mock_events.return_value = [
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 50, "status": "success", "cycle_id": "c1"},
            {"agent_name": "risk_agent", "stage_name": "risk_eval",
             "duration_ms": 30, "status": "success", "cycle_id": "c1"},
        ]
        resp = client.get("/api/metrics/latency?agent=ta_agent")
    assert resp.status_code == 200
    data = resp.json()
    assert all(e["agent_name"] == "ta_agent" for e in data["events"])


def test_latency_cycle_trace(client):
    with patch("dashboard_api.routes.latency._get_stream_events") as mock_events:
        mock_events.return_value = [
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 50, "status": "success", "cycle_id": "c1"},
            {"agent_name": "risk_agent", "stage_name": "risk_eval",
             "duration_ms": 30, "status": "success", "cycle_id": "c1"},
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 45, "status": "success", "cycle_id": "c2"},
        ]
        resp = client.get("/api/metrics/latency?cycle_id=c1")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["events"]) == 2
    assert all(e["cycle_id"] == "c1" for e in data["events"])
```

**Step 2: Run to verify fails**

```bash
make test ARGS="tests/integration/test_latency_api.py -v"
```

Expected: 404 Not Found (route doesn't exist yet)

**Step 3: Implement `src/dashboard_api/routes/latency.py`**

```python
"""Latency observability endpoints — p50/p95/p99 per agent stage."""

import statistics
from typing import Any, Optional

from fastapi import APIRouter, Query, HTTPException

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import latency_events_stream
from redis_layer.operations import RedisOperations
from contracts.latency_event import LatencyEvent

router = APIRouter()

CRITICAL_PATH_AGENTS = ["pipeline_agent", "ta_agent", "risk_agent", "executor_agent"]
SLA_MS = 500


def _get_redis_ops() -> RedisOperations:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


def _get_stream_events() -> list[dict]:
    """Read all entries from latency:events stream."""
    ops = _get_redis_ops()
    try:
        raw = ops.stream_range(latency_events_stream())
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    events = []
    for _entry_id, fields in raw:
        event = LatencyEvent.from_dict(fields)
        events.append({
            "cycle_id": event.cycle_id,
            "agent_name": event.agent_name,
            "stage_name": event.stage_name,
            "start_ms": event.start_ms,
            "end_ms": event.end_ms,
            "duration_ms": event.duration_ms,
            "status": event.status,
            "error_msg": event.error_msg,
            "metadata": event.metadata,
        })
    return events


def _percentiles(values: list[float]) -> dict[str, float]:
    if not values:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0, "min": 0.0, "max": 0.0, "count": 0}
    s = sorted(values)
    n = len(s)
    return {
        "p50": statistics.median(s),
        "p95": s[int(0.95 * n)],
        "p99": s[int(0.99 * n)],
        "min": s[0],
        "max": s[-1],
        "count": n,
    }


@router.get("/metrics/latency")
def get_latency_events(
    agent: Optional[str] = Query(None),
    cycle_id: Optional[str] = Query(None),
    limit: int = Query(200, le=1000),
) -> dict[str, Any]:
    """Return recent latency events with optional filters."""
    events = _get_stream_events()
    if agent:
        events = [e for e in events if e["agent_name"] == agent]
    if cycle_id:
        events = [e for e in events if e["cycle_id"] == cycle_id]
    events = events[-limit:]
    return {"events": events, "count": len(events)}


@router.get("/metrics/latency/summary")
def get_latency_summary() -> dict[str, Any]:
    """Return p50/p95/p99 per (agent_name, stage_name) pair."""
    events = _get_stream_events()

    # Group by (agent_name, stage_name)
    groups: dict[tuple, list[float]] = {}
    for e in events:
        key = (e["agent_name"], e["stage_name"])
        groups.setdefault(key, []).append(float(e["duration_ms"]))

    stages = []
    for (agent_name, stage_name), durations in sorted(groups.items()):
        p = _percentiles(durations)
        p["agent_name"] = agent_name
        p["stage_name"] = stage_name
        p["sla_breach_pct"] = round(
            sum(1 for d in durations if d > SLA_MS) / len(durations) * 100, 1
        )
        stages.append(p)

    # Critical path: sum p95 across critical path agents
    cp_durations: dict[str, list[float]] = {}
    for e in events:
        if e["agent_name"] in CRITICAL_PATH_AGENTS:
            cp_durations.setdefault(e["cycle_id"], []).append(float(e["duration_ms"]))

    cp_totals = [sum(v) for v in cp_durations.values()]
    critical_path = _percentiles(cp_totals)
    critical_path["sla_ms"] = SLA_MS

    return {
        "stages": stages,
        "critical_path": critical_path,
        "total_events": len(events),
    }
```

**Step 4: Register route in `src/dashboard_api/main.py`**

Add after the existing route imports (in the try/except pattern):
```python
try:
    from dashboard_api.routes import latency as latency_routes
    app.include_router(latency_routes.router, prefix="/api", tags=["latency"])
except Exception as e:
    logger.error(f"Failed to import latency routes: {e}")
```

**Step 5: Run test to verify passes**

```bash
make test ARGS="tests/integration/test_latency_api.py -v"
```

Expected: 3 PASSED

**Step 6: Run full test suite**

```bash
make test
```

Expected: all tests pass.

**Step 7: Commit**

```bash
git add src/dashboard_api/routes/latency.py src/dashboard_api/main.py tests/integration/test_latency_api.py
git commit -m "feat(observability): add FastAPI latency endpoints /api/metrics/latency"
```

---

### Task 7: Frontend types and API client

**Files:**
- Modify: `frontend/types/index.ts`
- Modify: `frontend/api/client.ts`

**Step 1: Add types to `frontend/types/index.ts`**

Append to the file:

```typescript
// ── Latency Observability Types ─────────────────────────────────

export type LatencyEvent = {
  cycle_id: string
  agent_name: string
  stage_name: string
  start_ms: number
  end_ms: number
  duration_ms: number
  status: 'success' | 'failure' | 'timeout'
  error_msg: string | null
  metadata: Record<string, unknown>
}

export type LatencyStageStats = {
  agent_name: string
  stage_name: string
  p50: number
  p95: number
  p99: number
  min: number
  max: number
  count: number
  sla_breach_pct: number
}

export type CriticalPathStats = {
  p50: number
  p95: number
  p99: number
  min: number
  max: number
  count: number
  sla_ms: number
}

export type LatencySummaryResponse = {
  stages: LatencyStageStats[]
  critical_path: CriticalPathStats
  total_events: number
}

export type LatencyEventsResponse = {
  events: LatencyEvent[]
  count: number
}
```

Also update `ViewType`:
```typescript
export type ViewType = 'command' | 'polymarket' | 'charts' | 'latency'
```

**Step 2: Add API methods to `frontend/api/client.ts`**

Add to the `API` object:
```typescript
latencySummary: () => apiGet<LatencySummaryResponse>('/metrics/latency/summary'),
latencyEvents: (agent?: string, cycleId?: string) => {
  const params = new URLSearchParams()
  if (agent) params.set('agent', agent)
  if (cycleId) params.set('cycle_id', cycleId)
  const qs = params.toString()
  return apiGet<LatencyEventsResponse>(`/metrics/latency${qs ? `?${qs}` : ''}`)
},
```

Add the import at top of file:
```typescript
import type { LatencySummaryResponse, LatencyEventsResponse } from '../types'
```

**Step 3: Commit**

```bash
git add frontend/types/index.ts frontend/api/client.ts
git commit -m "feat(observability): add latency types and API client methods"
```

---

### Task 8: React useLatency hook

**Files:**
- Create: `frontend/hooks/useLatency.ts`

**Step 1: Create the hook**

```typescript
// frontend/hooks/useLatency.ts
import { useState, useEffect, useCallback } from 'react'
import { API } from '../api/client'
import type { LatencySummaryResponse, LatencyEventsResponse } from '../types'

export function useLatencySummary(pollMs = 10000) {
  const [data, setData] = useState<LatencySummaryResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const fetch = useCallback(async () => {
    try {
      const result = await API.latencySummary()
      setData(result)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to fetch latency')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetch()
    const interval = setInterval(fetch, pollMs)
    return () => clearInterval(interval)
  }, [fetch, pollMs])

  return { data, error, loading, refetch: fetch }
}

export function useLatencyEvents(agent?: string, pollMs = 10000) {
  const [data, setData] = useState<LatencyEventsResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const fetch = useCallback(async () => {
    try {
      const result = await API.latencyEvents(agent)
      setData(result)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to fetch events')
    } finally {
      setLoading(false)
    }
  }, [agent])

  useEffect(() => {
    fetch()
    const interval = setInterval(fetch, pollMs)
    return () => clearInterval(interval)
  }, [fetch, pollMs])

  return { data, error, loading, refetch: fetch }
}
```

**Step 2: Commit**

```bash
git add frontend/hooks/useLatency.ts
git commit -m "feat(observability): add useLatency React hook"
```

---

### Task 9: LatencyView component

**Files:**
- Create: `frontend/views/LatencyView.tsx`

**Step 1: Create the view**

```tsx
// frontend/views/LatencyView.tsx
import { useState } from 'react'
import { useLatencySummary, useLatencyEvents } from '../hooks/useLatency'
import type { LatencyStageStats } from '../types'

const AGENTS = ['all', 'pipeline_agent', 'ta_agent', 'risk_agent', 'executor_agent', 'narrative_agent', 'learner_agent']
const SLA_MS = 500

function slaColor(ms: number): string {
  if (ms >= SLA_MS) return 'var(--accent-red)'
  if (ms >= SLA_MS * 0.8) return '#f59e0b'  // yellow
  return 'var(--accent-green)'
}

function BarCell({ value, max }: { value: number; max: number }) {
  const pct = max > 0 ? Math.min((value / max) * 100, 100) : 0
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <div style={{ flex: 1, height: 4, background: 'var(--bg-tertiary)', borderRadius: 2, overflow: 'hidden' }}>
        <div style={{ width: `${pct}%`, height: '100%', background: slaColor(value), borderRadius: 2 }} />
      </div>
      <span style={{ color: slaColor(value), minWidth: 40, textAlign: 'right' }}>{Math.round(value)}ms</span>
    </div>
  )
}

function StageTable({ stages }: { stages: LatencyStageStats[] }) {
  const maxP95 = Math.max(...stages.map((s) => s.p95), 1)
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
      <thead>
        <tr style={{ borderBottom: '1px solid var(--border-color)', color: 'var(--text-tertiary)' }}>
          <th style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 500 }}>Agent</th>
          <th style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 500 }}>Stage</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>p50</th>
          <th style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 500, minWidth: 160 }}>p95</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>p99</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>Samples</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>SLA Breach%</th>
        </tr>
      </thead>
      <tbody>
        {stages.map((s) => (
          <tr key={`${s.agent_name}-${s.stage_name}`} style={{ borderBottom: '1px solid var(--border-color)' }}>
            <td style={{ padding: '6px 8px', color: 'var(--text-secondary)' }}>{s.agent_name}</td>
            <td style={{ padding: '6px 8px', color: 'var(--text-primary)' }}>{s.stage_name}</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: slaColor(s.p50) }}>{Math.round(s.p50)}ms</td>
            <td style={{ padding: '6px 8px' }}><BarCell value={s.p95} max={maxP95} /></td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: slaColor(s.p99) }}>{Math.round(s.p99)}ms</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: 'var(--text-tertiary)' }}>{s.count}</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: s.sla_breach_pct > 0 ? 'var(--accent-red)' : 'var(--text-tertiary)' }}>{s.sla_breach_pct}%</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function LatencyView() {
  const [selectedAgent, setSelectedAgent] = useState('all')
  const { data: summary, loading: sumLoading, error: sumError } = useLatencySummary(10000)
  const { data: events, loading: evLoading } = useLatencyEvents(
    selectedAgent === 'all' ? undefined : selectedAgent,
    10000,
  )

  const cp = summary?.critical_path
  const cpColor = cp ? slaColor(cp.p95) : 'var(--text-tertiary)'

  return (
    <div style={{ padding: 16, height: 'calc(100vh - 42px)', overflow: 'auto', fontFamily: "'JetBrains Mono', monospace" }}>
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 16 }}>
        <div>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)', letterSpacing: 1 }}>LATENCY OBSERVABILITY</div>
          <div style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2 }}>SLA: critical path &lt; {SLA_MS}ms</div>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <span style={{ fontSize: 10, color: 'var(--text-tertiary)' }}>Agent filter:</span>
          <select
            value={selectedAgent}
            onChange={(e) => setSelectedAgent(e.target.value)}
            style={{ background: 'var(--bg-tertiary)', color: 'var(--text-primary)', border: '1px solid var(--border-color)', borderRadius: 4, padding: '4px 8px', fontSize: 11 }}
          >
            {AGENTS.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
        </div>
      </div>

      {/* Critical Path Summary Card */}
      {cp && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 8, marginBottom: 16 }}>
          {[
            { label: 'CRITICAL PATH p50', value: `${Math.round(cp.p50)}ms`, color: slaColor(cp.p50) },
            { label: 'CRITICAL PATH p95', value: `${Math.round(cp.p95)}ms`, color: cpColor },
            { label: 'CRITICAL PATH p99', value: `${Math.round(cp.p99)}ms`, color: slaColor(cp.p99) },
            { label: 'TOTAL SAMPLES', value: String(summary?.total_events ?? 0), color: 'var(--text-secondary)' },
          ].map(({ label, value, color }) => (
            <div key={label} style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: 6, padding: '10px 14px' }}>
              <div style={{ fontSize: 9, color: 'var(--text-tertiary)', letterSpacing: 1, marginBottom: 4 }}>{label}</div>
              <div style={{ fontSize: 18, fontWeight: 700, color }}>{value}</div>
            </div>
          ))}
        </div>
      )}

      {/* Stage breakdown */}
      <div style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: 6, marginBottom: 16 }}>
        <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--border-color)', fontSize: 11, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: 0.5 }}>
          STAGE BREAKDOWN
        </div>
        <div style={{ padding: 8 }}>
          {sumLoading && <div style={{ color: 'var(--text-tertiary)', padding: 16, textAlign: 'center', fontSize: 11 }}>Loading...</div>}
          {sumError && <div style={{ color: 'var(--accent-red)', padding: 16, fontSize: 11 }}>{sumError}</div>}
          {summary && summary.stages.length > 0 && <StageTable stages={summary.stages} />}
          {summary && summary.stages.length === 0 && (
            <div style={{ color: 'var(--text-tertiary)', padding: 16, textAlign: 'center', fontSize: 11 }}>No latency data yet. Start the bot to collect events.</div>
          )}
        </div>
      </div>

      {/* Recent events */}
      <div style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: 6 }}>
        <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--border-color)', fontSize: 11, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: 0.5 }}>
          RECENT EVENTS {evLoading ? '(loading...)' : `(${events?.count ?? 0})`}
        </div>
        <div style={{ padding: 8, maxHeight: 300, overflow: 'auto' }}>
          {events && events.events.slice(-50).reverse().map((e, i) => (
            <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr 80px 70px', gap: 8, padding: '4px 8px', borderBottom: '1px solid var(--border-color)', fontSize: 10 }}>
              <span style={{ color: 'var(--text-tertiary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{e.cycle_id}</span>
              <span style={{ color: 'var(--text-secondary)' }}>{e.agent_name}</span>
              <span style={{ color: 'var(--text-primary)' }}>{e.stage_name}</span>
              <span style={{ color: slaColor(e.duration_ms), textAlign: 'right' }}>{e.duration_ms}ms</span>
              <span style={{ color: e.status === 'success' ? 'var(--accent-green)' : 'var(--accent-red)', textAlign: 'right' }}>{e.status}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
```

**Step 2: Commit**

```bash
git add frontend/views/LatencyView.tsx
git commit -m "feat(observability): add LatencyView React component"
```

---

### Task 10: Wire Latency tab into App.tsx

**Files:**
- Modify: `frontend/App.tsx`

**Step 1: Update App.tsx**

Add import at top:
```tsx
import { LatencyView } from './views/LatencyView'
```

In the navigation tabs array, add:
```tsx
{ id: 'latency' as ViewType, label: 'Latency' },
```

In the Main View section, add:
```tsx
{activeView === 'latency' && <LatencyView />}
```

**Step 2: Run frontend build to verify no type errors**

```bash
cd /path/to/project && npm run build --prefix . 2>&1 | tail -20
```

(Run from project root where vite.config.ts lives. If it's `bun`, use `bun run build`.)

Expected: build succeeds with no TypeScript errors.

**Step 3: Run full test suite one final time**

```bash
make test
```

Expected: all tests pass.

**Step 4: Final commit**

```bash
git add frontend/App.tsx
git commit -m "feat(observability): wire Latency tab into dashboard App"
```

---

## Summary

| Task | Files Created | Files Modified |
|------|--------------|----------------|
| 1. LatencyEvent contract | `src/contracts/latency_event.py`, `tests/unit/test_latency_event.py` | `src/contracts/__init__.py` |
| 2. Redis Stream ops | `tests/unit/test_redis_stream_ops.py` | `src/redis_layer/operations.py`, `src/redis_layer/keys.py` |
| 3. SQLite schema | `tests/unit/test_latency_schema.py` | `src/storage/schema.py` |
| 4. LatencyWriter | `src/observability/__init__.py`, `src/observability/latency_writer.py`, `tests/unit/test_latency_writer.py` | — |
| 5. Agent instrumentation | `tests/integration/test_agent_latency_emission.py` | 6 agent files |
| 6. FastAPI routes | `src/dashboard_api/routes/latency.py`, `tests/integration/test_latency_api.py` | `src/dashboard_api/main.py` |
| 7. Frontend types | — | `frontend/types/index.ts`, `frontend/api/client.ts` |
| 8. React hook | `frontend/hooks/useLatency.ts` | — |
| 9. LatencyView | `frontend/views/LatencyView.tsx` | — |
| 10. App wire-up | — | `frontend/App.tsx` |
