# Fix Brief — Clock / Timezone Consistency + Dev/Prod Formalization

**Type:** Fix brief (analysis + plan)
**Author:** Claude (Opus 4.8), 2026-06-15
**Status (2026-06-15):** Phase 1 (F1–F5) + Phase 3 (env model, docs, ADR-006) **SHIPPED** — branch `fix-clock-tz-consistency`, commit `3cd52fa`, pushed; 3007 tests green under `TZ=UTC`. **REMAINING:** Phase 2 (move the cap/reset day-boundary onto a shared `Europe/Amsterdam` `trading_day_bounds` helper — safety-critical, needs DST tests; sites: `ta_agent.py:173`, `hl_executor_agent.py:2006`, `spend_tracker.py:31`, + `performance.py` `AMSTERDAM_TZ`) and frontend TZ labels (`displayTimezone.ts`, `useFundingCountdown`). Re-run `/implement` on this brief for Phase 2.
**Trigger:** This session opened with a trade reported as "12:29:16 **UTC**" that was actually 12:29 **Amsterdam** (10:29 UTC). That 2-hour mislabel sent the analysis chasing a "future" trade. Dave's ask: *the clock should behave the same in both environments; formalize that local = development and the VPS = production.*

---

## TL;DR

This is **not a clock-skew/NTP bug** — NTP is healthy on the VPS and all data is stored as **epoch-ms UTC** (unambiguous). It is a **timezone-policy inconsistency** with three mechanisms:

1. **The two environments run different OS timezones** — local dev = `Europe/Amsterdam` (UTC+2), prod VPS = `Etc/UTC`. Any code using the system clock (`datetime.now()`, naive `fromtimestamp()`) therefore returns **different values in dev vs prod**.
2. **"Today" is defined two different ways** — risk caps/resets use the **UTC day**; EOD reporting uses the **Amsterdam day**. The boundary the system *enforces* doesn't match the boundary the operator *reviews*.
3. **Human-facing times are rendered in Amsterdam but unlabeled** — so a reader (or a prompt) mislabels them as UTC. This is the exact failure that opened this session.

Good news: the codebase is **mostly already UTC-correct** (storage, risk TTLs, logs), and the EOD systemd timer **provably works** (fired `Sun 21:55 UTC` = `23:55 Amsterdam`; next `Mon 21:55 UTC`). The fix is cheap for the high-value parts (Phase 1: process-TZ pin + labels + config), with one deliberate, test-guarded change for day-boundary semantics (Phase 2).

**Fix policy (industry standard): _store + compute in UTC; convert to one explicit display TZ only at the edges; make the app independent of the OS timezone; configure both environments identically._** **Canonical trading day = `Europe/Amsterdam` (decided 2026-06-15).**

---

## Environments (verified 2026-06-15)

| | **Development** | **Production** |
|---|---|---|
| Host | local macOS (`darwin`) | Hetzner VPS `138.201.88.30` (`ubuntu-4gb-fsn1-1`) |
| OS timezone | `Europe/Amsterdam` (CEST, +0200) | `Etc/UTC` (+0000), NTP active, synced |
| Role | code, unit/integration tests, dry-runs | **canonical** live paper trading + DB + Redis |
| Engine/dashboard | manual `run_hl.py` / docker | **systemd** `hl-trading-bot` / `hl-dashboard-api` |
| Canonical DB | stale (last write ~3 days behind) | `data/hl_trading.db` (live) |
| Wall clock for naive `datetime.now()` | **UTC+2** | **UTC** |

The last row is the whole problem: identical code prints/decides differently on the two boxes.

---

## Findings (evidence)

### What is already correct (leave alone)
- **Storage is UTC epoch-ms everywhere** — `entry_ts_ms`, `exit_ts_ms`, candle `time`, `opened_at_ms`. Unambiguous.
- **Risk-critical time is UTC-aware** — drawdown-pause TTL & session baseline `datetime.now(timezone.utc)` ([hl_executor_agent.py:2008](src/agents/hl_executor_agent.py:2008), [:2020](src/agents/hl_executor_agent.py:2020)); LLM spend day `datetime.now(timezone.utc)` ([spend_tracker.py:31](src/openrouter/spend_tracker.py:31)); JSON logs UTC ([utils/logging.py:17](src/utils/logging.py:17)); repo/backtest conversions pass `tz=timezone.utc`.
- **Clock-skew detection is epoch-based** (timezone-agnostic) — [domain/clock.py:66](src/domain/clock.py:66), threshold 2000ms ([hl_data_pipeline.py:41](src/agents/hl_data_pipeline.py:41)). Backfill is excluded. Not a factor here.
- **Frontend display already centralizes** on `Europe/Amsterdam` via [displayTimezone.ts](frontend/lib/displayTimezone.ts) — consistent across viewers, but **unlabeled** and **hardcoded**.

### The three defects

**D1 — App depends on OS timezone (dev ≠ prod).** Naive system-clock calls diverge by 2h:
- [tui_dashboard.py:446](scripts/tui_dashboard.py:446) `datetime.now().strftime(...)` and [:416](scripts/tui_dashboard.py:416) `datetime.fromtimestamp(state.last_updated)` (no `tz=`) → TUI shows **UTC on the VPS, Amsterdam on dev**.
- [system_test.py:1059](scripts/system_test.py:1059)/[:1102](scripts/system_test.py:1102)/[:1106](scripts/system_test.py:1106) naive timestamps in test artifacts/dir names → differ across environments.
- Severity: cosmetic today, but it is the root mechanism Dave is pointing at — "same in both environments."

**D2 — Two definitions of "today" (the real correctness wart).**
| Concern | "Day" boundary | Source |
|---|---|---|
| Polymarket daily trade cap (G4) | **UTC** midnight | [ta_agent.py:173](src/agents/ta_agent.py:173) `time.time()//86400*86400` |
| HL drawdown pause / session baseline | **UTC** midnight | [hl_executor_agent.py:2006](src/agents/hl_executor_agent.py:2006) |
| LLM spend cap reset | **UTC** midnight | [spend_tracker.py:31](src/openrouter/spend_tracker.py:31) |
| EOD analysis + dashboard daily perf | **Amsterdam** day | [performance.py:303](src/dashboard_api/services/hl/performance.py:303), `amsterdam_day_bounds()` [:308](src/dashboard_api/services/hl/performance.py:308) |

Caps reset at 00:00 UTC = **02:00 Amsterdam**; the operator's EOD covers the Amsterdam day. A trade at 00:30 Amsterdam (22:30 UTC) is "yesterday" for the cap but "today" in the report. (DST aside: an Amsterdam "day" is 23h/25h on switch days; a UTC day is always 24h.)

**D3 — Human times are unlabeled / mislabeled.**
- Frontend renders Amsterdam with **no TZ suffix** ([displayTimezone.ts:13](frontend/lib/displayTimezone.ts:13); App shell clock, CommandCenter, chart axes).
- API returns **pre-formatted Amsterdam strings** with no zone field — [trade_log.py:333](src/dashboard_api/routes/trade_log.py:333) `fromtimestamp(..., tz=_TZ).strftime("%H:%M:%S")`, [system_logs.py](src/dashboard_api/routes/system_logs.py:8) `_TZ = ZoneInfo("Europe/Amsterdam")`.
- Display TZ is **hardcoded in 3 places** (two backend `_TZ`, one frontend const) with **no config knob** (no `TZ`/`DISPLAY_TZ`/`APP_TZ` anywhere — confirmed in `config/`, `.env`, systemd units).
- Result: a reader sees `12:29` and writes "12:29 UTC." This is the session-opening bug.

**D4 — EOD timer is correct but fragile/undocumented.** [deploy/systemd/hl-daily-analysis.timer](deploy/systemd/hl-daily-analysis.timer) uses `OnCalendar=*-*-* 23:55:00 Europe/Amsterdam`, which needs **systemd ≥ v252**. The VPS supports it (verified: fired `Sun 2026-06-14 21:55:08 UTC`). But: if the box is ever rebuilt on older systemd the suffix is silently ignored → fires 23:55 UTC = 01:55 Amsterdam **next day** → `parse_date()` writes the **wrong day's** snapshot, with no error.

**D5 — Dev/prod split is implicit.** No `APP_ENV`/environment concept exists. Differences (TZ, DB freshness, services, Redis) are tribal knowledge in memory + CLAUDE.md, not config. Only `hl-daily-analysis.{service,timer}` are committed under `deploy/systemd/`; the **engine + dashboard units exist only on the VPS** (deploy-parity gap). `.env` is committed alongside `.env.example` (hygiene smell).

---

## Root cause (one line)

The application reads time/"day" from the **OS timezone** instead of an explicit policy, and presents times **without their zone** — so the same code and the same data mean different things on the Amsterdam dev box and the UTC prod box.

---

## The fix

### Phase 1 — Make the app TZ-independent + unambiguous (cheap, high value, low risk)

**F1. Pin the process timezone to UTC in *both* environments.** Don't change Dave's macOS; force the *process*:
- systemd: add `Environment=TZ=UTC` to `hl-trading-bot.service`, `hl-dashboard-api.service`, `hl-daily-analysis.service`.
- local: export `TZ=UTC` in the Makefile run targets (and `.env.example`).
- Effect: every naive `datetime.now()`/`fromtimestamp()` becomes **UTC in dev and prod alike** — D1 closed without rewriting each call. Explicit-zone conversions (ZoneInfo Amsterdam) and the systemd timer's `OnCalendar` suffix are unaffected (they don't read process TZ).

**F2. Single, configurable app-timezone source of truth.** Introduce `APP_TZ` (default `Europe/Amsterdam`) — drives both display formatting (this phase) and the trading-day boundary (Phase 2):
- backend: one helper (e.g. `config.display_tz()`), replace the hardcoded `_TZ = ZoneInfo("Europe/Amsterdam")` in [trade_log.py:9](src/dashboard_api/routes/trade_log.py:9), [system_logs.py:8](src/dashboard_api/routes/system_logs.py:8), and `AMSTERDAM_TZ` in [performance.py:22](src/dashboard_api/services/hl/performance.py:22).
- frontend: keep [displayTimezone.ts](frontend/lib/displayTimezone.ts) as the single module, but source the value from build/runtime config (e.g. `VITE_DISPLAY_TZ`) instead of a literal.

**F3. Label every human-facing time with its zone.** Append the zone abbrev (CEST/CET) or short offset in the frontend formatter and any API string field (or — preferred — have the API return **raw epoch-ms only** and let the single frontend formatter render+label, so the wire format stays zone-neutral). Kills D3.

**F4. Cosmetic naive cleanups (covered by F1, but tidy):** make [tui_dashboard.py:416,446](scripts/tui_dashboard.py:416) and `system_test.py` timestamps explicit (`tz=timezone.utc` or the display helper) so they're correct even if `TZ` isn't exported.

**F5. Harden the EOD timer (D4):** keep the Amsterdam `OnCalendar` suffix, but (a) document the systemd ≥252 dependency in [deploy/systemd/README.md](deploy/systemd/README.md), and (b) make `analyze_hl_daily.py` compute **"the trading day that just ended"** relative to fire time (not bare `now().date()`), so a late/early fire still targets the intended day. Add a one-line post-deploy check (`systemctl list-timers` shows NEXT at 21:55/22:55 UTC depending on DST).

### Phase 2 — Unify "today" on the **Amsterdam day** (D2) — deliberate, test-guarded (safety-critical)

**DECIDED 2026-06-15: the canonical trading day is `Europe/Amsterdam`.** It matches how Dave reviews the book, and the EOD report already uses it — so **reporting is the reference and the caps move to match it.**

Generalize the existing `amsterdam_day_bounds()` ([performance.py:308](src/dashboard_api/services/hl/performance.py:308)) into one shared `trading_day_bounds(tz=APP_TZ)` helper (Amsterdam-aware via `ZoneInfo`), then repoint the three UTC-day cap sites at it:
- Polymarket daily trade cap — [ta_agent.py:173](src/agents/ta_agent.py:173)
- HL drawdown pause / session baseline — [hl_executor_agent.py:2006](src/agents/hl_executor_agent.py:2006)
- LLM spend cap reset — [spend_tracker.py:31](src/openrouter/spend_tracker.py:31)

Because the trading day is now Amsterdam:
- **DST is mandatory and accepted:** an Amsterdam day is 23h (last Sun Mar) / 25h (last Sun Oct), so the daily-loss-cap window flexes on switch days — this is the accepted trade-off of choosing Amsterdam. `ZoneInfo`-based bounds handle it correctly; **add explicit DST-boundary tests** (both switch days + a normal day).
- **Process TZ stays UTC** (F1): Amsterdam is applied *explicitly* through the helper, never via the OS clock — so dev and prod still behave identically.

This is the only change that touches risk code — do it TDD, behind the `APP_TZ` config (default `Europe/Amsterdam`), and verify the caps and the EOD report agree on the same trade set before/after on a normal day **and** on both DST switch days. Never bypass risk checks while refactoring.

### Phase 3 — Formalize dev vs prod (Dave's second ask)

**G1. Introduce `APP_ENV`** (`development` | `production`), read in [config/loader.py](src/config/loader.py) alongside the existing `REDIS_URL`/`POLYSCALPER_*`/`HL_SQLITE_PATH` overrides. Use it to: select sane defaults (DB path, Redis), set log verbosity, and (optionally) guard destructive/live actions in `development`. systemd units set `Environment=APP_ENV=production`; `.env.example` documents `APP_ENV=development`.

**G2. Deploy parity — make `deploy/systemd/` the source of truth.** Commit the **engine + dashboard** unit files (currently VPS-only) next to the EOD units, all with `Environment=TZ=UTC` + `Environment=APP_ENV=production`. A short `deploy/README.md` documents install/restart. Goal: prod is reproducible from the repo, not from the box.

**G3. Document the environment model.** A new doc `Docs/DOC-011-Environments.md` (the matrix above + TZ policy + canonical-data rules + "which box is truth for what"), linked from `Docs/DOC-000-PRD-Index.md`, and a one-paragraph pointer in `CLAUDE.md` (replacing the scattered VPS notes). 

**G4. Record the decision as an ADR** — `Docs/ADRs/ADR-00X-timezone-and-environments.md`: "UTC internally, `DISPLAY_TZ` at the edges, `TRADING_DAY_TZ` for the trading day; OS-TZ-independent processes; dev=local / prod=VPS." This is the long-term policy future work must follow.

**G5. Hygiene:** add `.env` to `.gitignore` (keep `.env.example` only); confirm no secrets in the committed `.env`.

---

## Test plan

- **Unit (TDD, Phase 1–2):**
  - A pure `display_tz()` / `trading_day_bounds(tz)` helper with `it.each`-style cases at **DST boundaries** (last Sun Mar, last Sun Oct) and at 00:00/00:30/23:30 — assert the day a trade lands in.
  - Freeze time and assert naive paths are UTC when `TZ=UTC` is set.
- **Cross-env parity check (the acceptance test for "same in both environments"):** a tiny script that prints `now()`, the resolved trading-day bounds, and a sample formatted trade time; run on dev and on the VPS → outputs must be **identical** (UTC internal) and display strings must carry the **same labeled zone**.
- **Timer:** `systemctl list-timers` shows `hl-daily-analysis` NEXT at the correct UTC instant for the current DST; run `analyze_hl_daily.py` for an explicit past date and confirm it targets the intended day.
- **Regression:** caps and the EOD report agree on "today's trade set" after Phase 2 (count from the cap path == count in the report for the same window).
- `make test` / `make test-hl` green; lint clean.

## Acceptance criteria
- [ ] Identical `now()`/day-bounds output on dev and VPS (process forced to UTC).
- [ ] Every human-facing timestamp carries a visible, single, configurable zone label — no more "is this UTC or Amsterdam?".
- [ ] One canonical trading-day definition (**Europe/Amsterdam**) shared by caps **and** reporting; DST-boundary tests pass.
- [ ] `deploy/systemd/` reproduces prod (all units committed, `TZ=UTC`, `APP_ENV=production`).
- [ ] `APP_ENV` exists; `Docs/DOC-011-Environments.md` + ADR merged; `.env` gitignored.

## Scope / risk
- Phase 1 + 3 are config/docs/labels — low risk, ship first.
- Phase 2 touches `daily_loss_cap`/drawdown/trade-cap — **safety-critical**; TDD + DST tests + paper verification before merge. Never bypass risk checks while refactoring (project rule).
- No behavioral change to storage, execution, or the skew detector.

## Decision (resolved)
**Canonical trading-day timezone = `Europe/Amsterdam`** (Dave, 2026-06-15). Caps/resets move to the Amsterdam day to match the EOD report; DST-flexing 23h/25h windows accepted; process TZ stays UTC. To be ratified in the ADR (G4).

## Appendix — audit tags (full inventory available on request)
`[NAIVE]` tui_dashboard, system_test · `[AWARE]` executor TTLs, spend_tracker, logging, repos, backtest · `[TZLIB]` trade_log, system_logs, performance (Amsterdam), frontend displayTimezone · `[DAYBOUNDARY]` ta_agent (UTC) vs performance (AMS) · `[SCHEDULE]` hl-daily-analysis.timer (AMS suffix, systemd≥252) · `[DISPLAY]` frontend unlabeled; funding countdown reads browser-local minutes ([useFundingCountdown.ts:15](frontend/hooks/useFundingCountdown.ts:15), safe for whole-hour TZs) · `[CONFIG]` none — no TZ knob · `[SKEW]` epoch-based, not a factor.
