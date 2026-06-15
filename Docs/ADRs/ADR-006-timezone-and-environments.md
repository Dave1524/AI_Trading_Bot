# ADR-006: Timezone policy and dev/prod environment model

**Status:** Accepted
**Date:** 2026-06-15
**Deciders:** Dave Hamelink

---

## Context

The local development machine (macOS) runs in `Europe/Amsterdam`; the production VPS runs in `Etc/UTC`. Because parts of the code read time from the OS clock (naive `datetime.now()`, `datetime.fromtimestamp()` without `tz=`), the *same code on the same data produced different results in the two environments*. A trade reviewed on 2026-06-15 was reported as "12:29 UTC" when it was 12:29 Amsterdam (10:29 UTC), sending an analysis chasing a "future" trade.

Compounding this, "today" was defined two ways: risk caps/resets used the **UTC day** (`ta_agent`, `hl_executor_agent`, `spend_tracker`) while EOD reporting used the **Amsterdam day** (`dashboard_api…performance`). The boundary the system *enforced* did not match the boundary the operator *reviewed*. Human-facing times were rendered in Amsterdam but unlabeled, so readers mislabeled them.

This is not a clock-skew problem (NTP is healthy; storage is clean epoch-ms UTC). It is a timezone-*policy* problem plus an implicit dev/prod split with no formal environment concept.

Options considered:

- **Canonical day = UTC.** Smaller change (most code already UTC), always-24h windows. But the operator reviews in Amsterdam, so caps would reset at 02:00 Amsterdam — misaligned with the EOD report.
- **Canonical day = Europe/Amsterdam.** Aligns caps with the operator's review and the existing EOD report; costs a DST-aware (23h/25h) cap window and a safety-critical move of the cap code.

---

## Decision

1. **UTC internally, one display zone at the edges.** Store and compute in UTC; convert to the display zone (`APP_TZ`, default `Europe/Amsterdam`) only when rendering for a human, via `config.app_timezone`. Human-facing times carry a zone label.
2. **Pin the process timezone to `TZ=UTC` in both environments** (systemd `Environment=TZ=UTC` in prod; Makefile run targets in dev). The app no longer depends on the OS timezone, so dev and prod behave identically.
3. **The canonical trading day is `Europe/Amsterdam`.** Caps/resets and the EOD report share a single Amsterdam-day boundary. DST means a trading day is 23h or 25h on switch days; this is accepted. (Migrating the cap sites onto the shared `trading_day_bounds` helper is Phase 2 of the fix — safety-critical, done with DST tests.)
4. **Formalize two environments via `APP_ENV`** (`development` default, `production` on the VPS), resolved by `config.environment`. The dev/prod model is documented in [DOC-011](../DOC-011-Environments.md); systemd units under `deploy/systemd/` are the source of truth for production runtime config.

---

## Consequences

**Positive:**

- Dev and prod produce identical timestamps and day boundaries — the "is this UTC or Amsterdam?" failure mode is removed.
- A single configurable knob (`APP_TZ`) controls all human-facing times; a single selector (`APP_ENV`) names the environment.
- Caps reset on the same boundary the operator reviews (Amsterdam), so the EOD report and the enforced day agree.

**Negative / costs:**

- Daily-loss-cap windows flex to 23h/25h on the two DST switch days each year (accepted; covered by explicit DST tests).
- Moving the cap/reset sites to the Amsterdam day touches safety-critical risk code and must be done carefully (Phase 2), behind tests, never bypassing risk checks.

**Neutral:**

- Storage, execution, and the clock-skew detector are unchanged (already UTC/epoch-based).
