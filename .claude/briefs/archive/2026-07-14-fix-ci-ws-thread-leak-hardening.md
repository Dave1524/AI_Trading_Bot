# Brief: Deterministically fix CI flakiness — kill WS-thread leaks at the source
**Date:** 2026-07-14   **Verify:** `make test` + `make lint` + a green **CI run on a US runner**
**Track:** Test infrastructure only — NO production code.
**Isolation:** branch. **Slug:** fix-ci-ws-thread-leak-hardening
**Decision context:** PR #48 reduced but did not eliminate the CI flakiness — master's #48-merge run
went red (20min, 451 flood, 2 timing tests failed) while the identical-code PR run passed (1m39s),
and a re-run passed at 6m22s. Root cause pinned empirically (per-test thread-leak detector): exactly
2 tests leak real exchange-WS threads (`price-feed-ws` + `clob-ws`); the #48 `websockets.connect`
guard stops the connection but the leaked daemon threads still spin on the error and 451-flood when
the session patch lifts at teardown, saturating the runner and flaking the 2 wall-clock timing tests.

## Why (one paragraph)
`test_data_pipeline_latency.py::test_data_ingestion_latency_under_50ms` and
`test_cycle_summaries.py::test_pipeline_stale_key_has_ttl` start a `PipelineAgent` whose
`_initialize()` spawns live `PriceFeedClient`/`ClobWsClient` threads that never get stopped. The #48
guard was a net, not a fix — it left the threads spinning. The deterministic fix is to stop the
thread from ever doing work: globally stub the WS clients' `_run_loop` so it parks on the client's
`_stop` event (thread stays alive for lifecycle tests, exits on `stop()`, opens no socket, burns no
CPU). Then the two timing tests can't be saturated — and one of them is additionally hardened to not
depend on real wall-clock elapsing during its loop.

## Acceptance criteria (WHAT, not HOW)
1. **No test spawns a live WS thread** — a global autouse guard parks both clients' `_run_loop`; a
   per-test thread-leak scan shows zero `price-feed-ws`/`clob-ws` leaks across the whole suite.
2. **Lifecycle tests still pass** — `test_clob_ws_client::test_start_stop_no_connect` (thread alive
   after `start()`, gone after `stop()`) still holds, because the stub parks rather than exits.
3. **Both timing tests are robust** — `test_record_overhead_is_bounded` (coarse ceiling, from #48) and
   `test_normal_feed_latency_does_not_trip_halt` (stamps `exchange_ts` per-emission, not once pre-loop)
   pass repeatedly.
4. **The #48 per-file guard is removed** — superseded by the global one (no duplication).
5. **Verified on the real CI runner** — a US-runner CI run is green AND back to ~1m39s (not 6-20min);
   the runtime is the tell that the flood is gone. Local green is necessary but NOT sufficient.

## Out of scope
- Heartbeat-thread leaks (harmless: fakeredis, no network) — many tests leak them, but they cause no
  451 and no meaningful saturation. Not this brief.
- No production change to the WS clients' `stop()`/backoff behaviour.
