# Brief: Fix CI red — leaked live Binance WS + flaky wall-clock latency test
**Date:** 2026-07-14   **Verify:** `make test` (full unit+integration, the CI gate) + `make lint`
**Track:** Test infrastructure only — NO production/runtime code changes.
**Isolation:** branch. **Slug:** fix-ci-flaky-latency-and-ws-leak
**Decision context:** CI run 29316065956 (master @04ac518) failed. Investigation: the only hard
failure is `test_hl_latency.py::test_record_overhead_under_1s` ("10.264s > 1.0s limit"), a flaky
wall-clock assertion. It was tipped over by CPU starvation from `test_data_pipeline.py::
test_pipeline_not_stale_when_no_price`, which starts a REAL `PriceFeedClient()` (default
`wss://stream.binance.com`); on GitHub's US runners the WS handshake returns HTTP 451 (geo-block),
and the reconnect thread's backoff can outrun `stop()`'s 5s join → the daemon thread leaks and
floods logs + starves the runner. Green on the 4 prior commits; the "cause" commit (#47) changed no
Python — confirming flakiness, not regression.

## Why (one paragraph)
Two linked bugs. (1) A test opens a live external WebSocket — tests must never hit the network; on a
geo-blocked runner it 451-floods and its leaked reconnect thread saturates the CPU. (2) A perf test
hard-asserts a 1.0s wall-clock budget for 1000 in-memory fakeredis ops, which is inherently fragile
on shared CI hardware. Fixing (1) removes the saturation; fixing (2) stops runner variance from
gating CI. The root-cause fix for (1) is a guard that makes the whole class impossible: no test can
open a real socket.

## Acceptance criteria (WHAT, not HOW)
1. **No test can open a real WebSocket.** An autouse guard makes any unmocked `websockets.connect`
   raise a clear, actionable error (covers Binance price feed, CLOB WS, and HL WS — all reference
   `websockets.connect` at call time). Tests that exercise WS code by patching `websockets.connect`
   themselves still pass (their patch stacks on top).
2. **The specific leak is closed at the source.** `test_pipeline_not_stale_when_no_price` no longer
   starts a real-URL price-feed thread; it still verifies "no price data → not stale."
3. **The latency test is no longer wall-clock-flaky.** `test_record_overhead_under_1s` still catches
   a real per-call regression (network/O(n) work would be 10s+) but tolerates shared-CI variance.
4. **Green on the CI gate:** `make test` (unit + integration, the command CI runs) + `make lint`
   pass locally; no leaked threads; no production code touched.

## Out of scope
- No change to `PriceFeedClient` production behavior (interruptible-backoff `stop()` is a separate,
  lower-priority robustness item — prod feeds run until shutdown).
- No new network-mocking framework; a single `websockets.connect` guard + one test fix suffice.
- Not moving the latency test out of the CI gate (keep the regression guard, just de-fragile it).
