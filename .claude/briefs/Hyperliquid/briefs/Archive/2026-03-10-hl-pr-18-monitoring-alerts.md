# Brief: HL-PR-18 Monitoring Alerts
**Spec:** N/A  **Date:** 2026-03-10

## Acceptance Criteria

1. `HLAlertSender` has two implementations: `HLLogAlertSender` (always active, logs at WARNING) and `HLWebhookAlertSender` (fires HTTP POST to `HL_ALERT_WEBHOOK_URL` env var if set).
2. `AlertThresholds` config dataclass defines thresholds: `daily_loss_pct_warn` (default 0.015 = 50% of daily cap), `daily_loss_pct_critical` (default 0.025 = 83%), `circuit_breaker_trip`, `kill_switch_activated`, `ws_disconnect_count_warn` (default 3).
3. `AlertManager` wraps both senders and provides typed alert methods: `alert_daily_loss(pct, capital)`, `alert_circuit_breaker(reason)`, `alert_kill_switch(reason)`, `alert_ws_disconnects(count)`, `alert_data_stale(age_sec)`.
4. `OrderManagementSystem` is updated to call `alert_manager.alert_circuit_breaker(reason)` when circuit breaker trips and `alert_manager.alert_kill_switch(reason)` when kill switch is activated.
5. `HealthChecker.check()` result includes a new `alerts_sent_total` field read from `MetricsEmitter` (incremented on each alert sent).
6. `HLWebhookAlertSender` is fail-safe: HTTP errors are caught and logged; they never propagate to the caller.
7. Unit tests: `HLLogAlertSender` always fires; `HLWebhookAlertSender` fires only when env var set; OMS integration (mock circuit breaker trip → assert alert_circuit_breaker called).

## Files to Create

- `src/monitoring/alerts.py` — `HLAlertSender`, `HLLogAlertSender`, `HLWebhookAlertSender`, `AlertThresholds`, `AlertManager`
- `tests/unit/test_hl_monitoring_alerts.py`

## Files to Modify

- `src/execution/oms.py` — inject optional `AlertManager`; call alert on CB trip and kill switch
- `src/monitoring/__init__.py` — re-export `AlertManager`, `HLLogAlertSender`, `HLWebhookAlertSender`
- `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md` — append alerts section
- `Docs/DOC-004-Development_Plan.md` — append HL-PR-18 log row

## alerts.py Structure

```python
# src/monitoring/alerts.py
import abc, logging, os, time
import requests

logger = logging.getLogger(__name__)

from dataclasses import dataclass, field

@dataclass
class AlertThresholds:
    daily_loss_pct_warn: float = 0.015       # 50% of default 3% daily cap
    daily_loss_pct_critical: float = 0.025   # 83% of cap
    ws_disconnect_count_warn: int = 3


class HLAlertSender(abc.ABC):
    @abc.abstractmethod
    def send(self, level: str, event: str, message: str, context: dict) -> None:
        """Send alert. Must never raise."""


class HLLogAlertSender(HLAlertSender):
    def send(self, level, event, message, context) -> None:
        logger.warning("HL_ALERT level=%s event=%s msg=%s ctx=%s", level, event, message, context)


class HLWebhookAlertSender(HLAlertSender):
    """Fires POST to HL_ALERT_WEBHOOK_URL if set. Fail-safe."""
    def send(self, level, event, message, context) -> None:
        url = os.getenv("HL_ALERT_WEBHOOK_URL")
        if not url:
            return
        try:
            requests.post(url, json={
                "level": level, "event": event,
                "message": message, "context": context,
                "ts": time.time(),
            }, timeout=5)
        except Exception:
            logger.warning("HL_ALERT webhook failed", exc_info=True)


class AlertManager:
    def __init__(self, thresholds: AlertThresholds | None = None) -> None:
        self._thresholds = thresholds or AlertThresholds()
        self._senders: list[HLAlertSender] = [HLLogAlertSender()]
        if os.getenv("HL_ALERT_WEBHOOK_URL"):
            self._senders.append(HLWebhookAlertSender())

    def _emit(self, level: str, event: str, message: str, context: dict) -> None:
        for s in self._senders:
            try:
                s.send(level, event, message, context)
            except Exception:
                pass  # log sender never raises; webhook is fail-safe

    def alert_daily_loss(self, pct: float, capital: float) -> None:
        level = "critical" if pct >= self._thresholds.daily_loss_pct_critical else "warning"
        self._emit(level, "daily_loss", f"Daily loss {pct:.2%} of capital", {"pct": pct, "capital": capital})

    def alert_circuit_breaker(self, reason: str) -> None:
        self._emit("critical", "circuit_breaker_trip", f"Circuit breaker tripped: {reason}", {"reason": reason})

    def alert_kill_switch(self, reason: str) -> None:
        self._emit("critical", "kill_switch_activated", f"Kill switch activated: {reason}", {"reason": reason})

    def alert_ws_disconnects(self, count: int) -> None:
        self._emit("warning", "ws_disconnects", f"WS disconnect count: {count}", {"count": count})

    def alert_data_stale(self, age_sec: float) -> None:
        self._emit("critical", "data_stale", f"Market data stale for {age_sec:.0f}s", {"age_sec": age_sec})
```

## OMS Modification

In `src/execution/oms.py`, `OrderManagementSystem.__init__` gains an optional `alert_manager: AlertManager | None = None` parameter.

In `submit()`:
- When `circuit_breaker.is_tripped()` triggers → `self._alert_manager.alert_circuit_breaker(cb_reason)` if alert_manager set
- When kill switch gate fires → `self._alert_manager.alert_kill_switch("kill_switch")` if alert_manager set

## New Interfaces (for memory/interfaces.md)

```
## monitoring/alerts.py  [HL-PR-18/2026-03-10]
@dataclass AlertThresholds(daily_loss_pct_warn=0.015, daily_loss_pct_critical=0.025, ws_disconnect_count_warn=3)

HLAlertSender (ABC)
  .send(level: str, event: str, message: str, context: dict) → None  [abstract; never raises]

HLLogAlertSender(HLAlertSender)  — always active; logs at WARNING
HLWebhookAlertSender(HLAlertSender)  — fires POST to HL_ALERT_WEBHOOK_URL if set; fail-safe

AlertManager(thresholds: AlertThresholds | None = None)
  # Auto-adds HLWebhookAlertSender if HL_ALERT_WEBHOOK_URL env var set
  .alert_daily_loss(pct: float, capital: float) → None
  .alert_circuit_breaker(reason: str) → None
  .alert_kill_switch(reason: str) → None
  .alert_ws_disconnects(count: int) → None
  .alert_data_stale(age_sec: float) → None
```

## Test Plan

- `tests/unit/test_hl_monitoring_alerts.py`:
  - `HLLogAlertSender.send()` always logs at WARNING
  - `HLWebhookAlertSender.send()` with no env var → no HTTP call
  - `HLWebhookAlertSender.send()` with env var set → `requests.post` called; exception inside → no propagation
  - `AlertManager.alert_daily_loss(0.03, 10000)` → `critical` level (>= daily_loss_pct_critical); `0.015` → `warning`
  - OMS test: mock circuit breaker `is_tripped()=True` → `alert_manager.alert_circuit_breaker` called

## Do Not Touch

- Polymarket `src/alerting/` — separate track; do not modify
- `src/monitoring/health.py`, `src/monitoring/metrics.py`, `src/monitoring/latency.py` — only `__init__.py` re-export changes

## Pre-conditions / Notes

- `HLCircuitBreaker`, `HLKillSwitch` already exist in `src/risk/`
- `OrderManagementSystem` is in `src/execution/oms.py` (HL-PR-10); its constructor already takes `HLRiskLimits`, `HLKillSwitch`, `HLCircuitBreaker` — add `alert_manager` as the last optional param
- Polymarket has a similar `LogAlertSender` / `WebhookAlertSender` in `src/alerting/` — same pattern, different module, no code sharing (track boundary)
