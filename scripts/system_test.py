#!/usr/bin/env python3
"""
PolyScalper AI — Comprehensive System Integration Test
=======================================================

Runs a full diagnostic of the system: Docker, Redis, API endpoints,
bot lifecycle (start/stop), browser UI (via Playwright), market data,
and log collection. Produces a clear pass/fail report.

Usage:
    # From project root, using the venv:
    .venv/bin/python scripts/system_test.py

    # Or with make:
    make system-test

    # Options:
    .venv/bin/python scripts/system_test.py --skip-build     # Skip Docker rebuild
    .venv/bin/python scripts/system_test.py --skip-browser   # Skip Playwright tests
    .venv/bin/python scripts/system_test.py --fix            # Auto-fix known issues
    .venv/bin/python scripts/system_test.py --logs-dir /tmp  # Custom log output dir
"""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
API_BASE = "http://localhost:8000"
REDIS_HOST = "localhost"
REDIS_PORT = 6379
DASHBOARD_PORT = 8000
FRONTEND_DEV_PORT = 5173

AGENTS = ["data_pipeline", "ta", "risk", "executor", "narrative", "learner"]

DOCKER_SERVICES = [
    "redis", "data_pipeline", "ta_agent", "risk_agent",
    "executor_agent", "narrative_agent", "learner_agent", "dashboard_api",
]

API_ENDPOINTS = [
    ("GET", "/api/health", 200),
    ("GET", "/api/metrics", 200),
    ("GET", "/api/trade-log", 200),
    ("GET", "/api/positions", 200),
    ("GET", "/api/risk", 200),
    ("GET", "/api/learner", 200),
    ("GET", "/api/bot/status", 200),
    ("GET", "/api/logs?limit=10&level=info", 200),
    ("GET", "/api/market-data/BTC?timeframe=1m", 200),
    ("GET", "/api/market-data/ETH?timeframe=1m", [200, 404]),  # 404 if no ETH data ingested yet
    ("GET", "/api/polymarket/markets", 200),
    ("GET", "/api/docker/status", 200),
]


# ---------------------------------------------------------------------------
# Result tracking
# ---------------------------------------------------------------------------

@dataclass
class TestResult:
    name: str
    phase: str
    passed: bool
    message: str
    detail: str = ""
    duration_ms: float = 0.0


@dataclass
class TestReport:
    results: list[TestResult] = field(default_factory=list)
    logs: dict[str, str] = field(default_factory=dict)
    start_time: float = 0.0
    end_time: float = 0.0

    def add(self, result: TestResult):
        self.results.append(result)
        status = "PASS" if result.passed else "FAIL"
        icon = "✓" if result.passed else "✗"
        print(f"  {icon} [{status}] {result.name}: {result.message}"
              f" ({result.duration_ms:.0f}ms)")
        if result.detail and not result.passed:
            for line in result.detail.strip().split("\n")[:5]:
                print(f"           {line}")

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.passed)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if not r.passed)

    @property
    def total(self) -> int:
        return len(self.results)


report = TestReport()


def run_test(name: str, phase: str, fn, *args, **kwargs) -> TestResult:
    """Run a test function and capture the result."""
    t0 = time.time()
    try:
        passed, message, detail = fn(*args, **kwargs)
        dur = (time.time() - t0) * 1000
        result = TestResult(name, phase, passed, message, detail, dur)
    except Exception as e:
        dur = (time.time() - t0) * 1000
        result = TestResult(name, phase, False, f"Exception: {e}",
                            traceback.format_exc(), dur)
    report.add(result)
    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _http_get(path: str, timeout: float = 10.0) -> tuple[int, Any]:
    """HTTP GET using httpx."""
    import httpx
    url = f"{API_BASE}{path}"
    with httpx.Client(timeout=timeout) as client:
        resp = client.get(url)
        try:
            body = resp.json()
        except Exception:
            body = resp.text
        return resp.status_code, body


def _http_post(path: str, timeout: float = 30.0) -> tuple[int, Any]:
    """HTTP POST using httpx."""
    import httpx
    url = f"{API_BASE}{path}"
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url)
        try:
            body = resp.json()
        except Exception:
            body = resp.text
        return resp.status_code, body


def _port_open(host: str, port: int, timeout: float = 2.0) -> bool:
    """Check if a TCP port is open."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ConnectionRefusedError):
        return False


def _run_cmd(cmd: list[str], timeout: int = 60, cwd: str | None = None) -> tuple[int, str, str]:
    """Run a shell command and return (returncode, stdout, stderr)."""
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=cwd or str(PROJECT_ROOT),
    )
    return result.returncode, result.stdout, result.stderr


# ===========================================================================
# PHASE 0: Pre-flight checks
# ===========================================================================

def phase0_preflight():
    print("\n" + "=" * 60)
    print("PHASE 0: Pre-flight Checks")
    print("=" * 60)

    # Docker daemon running
    def check_docker():
        rc, out, err = _run_cmd(["docker", "info"])
        if rc == 0:
            return True, "Docker daemon is running", ""
        return False, "Docker daemon not running", err[:200]

    run_test("Docker daemon", "preflight", check_docker)

    # Docker Compose available
    def check_compose():
        rc, out, err = _run_cmd(["docker", "compose", "version"])
        if rc == 0:
            version = out.strip()
            return True, f"Docker Compose available ({version})", ""
        return False, "Docker Compose not found", err[:200]

    run_test("Docker Compose", "preflight", check_compose)

    # Project structure
    def check_project():
        required = [
            "docker-compose.yml", "Dockerfile", "config/defaults.yaml",
            "src/dashboard_api/main.py", "scripts/run_agent.py",
        ]
        missing = [f for f in required if not (PROJECT_ROOT / f).exists()]
        if not missing:
            return True, "All required project files present", ""
        return False, f"Missing files: {missing}", "\n".join(missing)

    run_test("Project structure", "preflight", check_project)

    # .env file
    def check_env():
        env_path = PROJECT_ROOT / ".env"
        if env_path.exists():
            return True, ".env file exists", ""
        example = PROJECT_ROOT / ".env.example"
        if example.exists():
            return False, ".env missing (but .env.example exists — copy it)", \
                   "Run: cp .env.example .env"
        return False, "No .env file found", ""

    run_test(".env file", "preflight", check_env)


# ===========================================================================
# PHASE 1: Docker Build & Start
# ===========================================================================

def phase1_docker(skip_build: bool = False):
    print("\n" + "=" * 60)
    print("PHASE 1: Docker Build & Start")
    print("=" * 60)

    # Build
    if not skip_build:
        def docker_build():
            print("    Building images (this may take a few minutes)...")
            rc, out, err = _run_cmd(
                ["docker", "compose", "build", "--parallel"],
                timeout=300,
            )
            if rc == 0:
                return True, "Docker images built successfully", ""
            return False, "Build failed", err[:500]

        result = run_test("Docker build", "docker", docker_build)
        if not result.passed:
            print("  ⚠ Build failed — cannot continue. Check Dockerfile and dependencies.")
            return False
    else:
        print("  ⏭ Skipping build (--skip-build)")

    # Start containers
    def docker_up():
        print("    Starting containers...")
        rc, out, err = _run_cmd(
            ["docker", "compose", "up", "-d"],
            timeout=120,
        )
        if rc == 0:
            return True, "Containers started", ""
        return False, "Failed to start containers", err[:500]

    result = run_test("Docker up", "docker", docker_up)
    if not result.passed:
        return False

    # Wait for Redis healthy
    def wait_redis():
        for i in range(30):
            if _port_open(REDIS_HOST, REDIS_PORT):
                try:
                    import redis
                    r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                                    socket_timeout=2, decode_responses=True)
                    if r.ping():
                        return True, f"Redis healthy (attempt {i + 1})", ""
                except Exception:
                    pass
            time.sleep(1)
        return False, "Redis did not become healthy within 30s", ""

    result = run_test("Redis health", "docker", wait_redis)
    if not result.passed:
        return False

    # Wait for Dashboard API
    def wait_api():
        for i in range(30):
            if _port_open("localhost", DASHBOARD_PORT):
                try:
                    code, body = _http_get("/api/health")
                    if code == 200:
                        return True, f"Dashboard API healthy (attempt {i + 1})", \
                               json.dumps(body, indent=2)[:200]
                except Exception:
                    pass
            time.sleep(1)
        return False, "Dashboard API did not become healthy within 30s", ""

    run_test("Dashboard API health", "docker", wait_api)

    # Container status
    def check_containers():
        rc, out, err = _run_cmd(["docker", "compose", "ps", "--format", "json"])
        if rc != 0:
            return False, "Cannot get container status", err[:200]

        lines = [l for l in out.strip().split("\n") if l.strip()]
        running = 0
        issues = []
        for line in lines:
            try:
                c = json.loads(line)
                name = c.get("Name", c.get("Service", "?"))
                state = c.get("State", "?")
                if state == "running":
                    running += 1
                else:
                    issues.append(f"{name}: {state}")
            except json.JSONDecodeError:
                continue

        if issues:
            return False, f"{running}/{len(lines)} containers running", \
                   "Issues:\n" + "\n".join(issues)
        return True, f"All {running} containers running", ""

    run_test("Container status", "docker", check_containers)

    return True


# ===========================================================================
# PHASE 2: Redis Connectivity & Data
# ===========================================================================

def phase2_redis():
    print("\n" + "=" * 60)
    print("PHASE 2: Redis Connectivity & Data")
    print("=" * 60)

    import redis as redis_lib

    def check_redis_ping():
        r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                            socket_timeout=3, decode_responses=True)
        if r.ping():
            info = r.info("keyspace")
            total_keys = sum(
                v.get("keys", 0)
                for v in info.values()
                if isinstance(v, dict)
            )
            return True, f"Redis PONG — {total_keys} keys in DB", ""
        return False, "Redis did not respond to PING", ""

    run_test("Redis PING", "redis", check_redis_ping)

    # Check agent heartbeats
    def check_heartbeats():
        r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                            socket_timeout=3, decode_responses=True)
        connected = []
        missing = []
        for agent in AGENTS:
            key = f"system:health:{agent}"
            val = r.get(key)
            if val:
                connected.append(agent)
            else:
                missing.append(agent)

        detail = ""
        if connected:
            detail += f"Connected: {', '.join(connected)}\n"
        if missing:
            detail += f"Missing: {', '.join(missing)}"

        if len(missing) == 0:
            return True, f"All {len(AGENTS)} agents have heartbeats", detail
        elif len(connected) > 0:
            return False, f"{len(connected)}/{len(AGENTS)} agents have heartbeats", detail
        return False, "No agent heartbeats found", detail

    run_test("Agent heartbeats", "redis", check_heartbeats)

    # Check bot state key
    def check_bot_state():
        r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                            socket_timeout=3, decode_responses=True)
        state = r.get("system:bot_state")
        if state:
            return True, f"Bot state = '{state}'", ""
        return True, "Bot state not set (defaults to 'stopped')", \
               "Key system:bot_state does not exist"

    run_test("Bot state key", "redis", check_bot_state)

    # Check price data
    def check_price_data():
        r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                            socket_timeout=3, decode_responses=True)
        btc_count = r.zcard("price:btc:1m")
        eth_count = r.zcard("price:eth:1m")
        detail = f"price:btc:1m = {btc_count} entries, price:eth:1m = {eth_count} entries"
        if btc_count > 0 or eth_count > 0:
            return True, f"Price data exists (BTC={btc_count}, ETH={eth_count})", detail
        return False, "No price data in Redis", detail + \
               "\nData pipeline may not be running or ingesting data"

    run_test("Price data", "redis", check_price_data)

    # Check learner weights
    def check_learner_weights():
        r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                            socket_timeout=3, decode_responses=True)
        weights = r.hgetall("learner:weights:current")
        if weights:
            return True, f"Learner weights present: {dict(weights)}", ""
        return False, "No learner weights in Redis", \
               "Key learner:weights:current is empty — cold start weights may not be initialized"

    run_test("Learner weights", "redis", check_learner_weights)


# ===========================================================================
# PHASE 3: API Endpoint Tests
# ===========================================================================

def phase3_api():
    print("\n" + "=" * 60)
    print("PHASE 3: API Endpoint Tests")
    print("=" * 60)

    for method, path, expected_code in API_ENDPOINTS:

        def test_endpoint(m=method, p=path, ec=expected_code):
            if m == "GET":
                code, body = _http_get(p)
            else:
                code, body = _http_post(p)

            body_str = json.dumps(body, indent=2) if isinstance(body, dict) else str(body)

            expected_codes = ec if isinstance(ec, list) else [ec]
            if code in expected_codes:
                # Additional validation
                issues = []
                if isinstance(body, dict):
                    if "detail" in body and "error" in str(body["detail"]).lower():
                        issues.append(f"Response contains error: {body['detail']}")
                    # Check for empty data
                    if p == "/api/health" and "agents" in body:
                        disconnected = [
                            a for a, info in body["agents"].items()
                            if not info.get("connected", False)
                        ]
                        if disconnected:
                            issues.append(f"Disconnected agents: {disconnected}")
                if issues:
                    return False, f"HTTP {code} but with issues", \
                           "\n".join(issues) + "\n" + body_str[:300]
                return True, f"HTTP {code} OK", body_str[:200]

            return False, f"Expected HTTP {expected_codes}, got {code}", body_str[:300]

        run_test(f"{method} {path}", "api", test_endpoint)


# ===========================================================================
# PHASE 4: Bot Lifecycle Test (Start/Stop via API)
# ===========================================================================

def phase4_bot_lifecycle():
    print("\n" + "=" * 60)
    print("PHASE 4: Bot Lifecycle (Start/Stop via API)")
    print("=" * 60)

    import redis as redis_lib

    # First, ensure bot is in stopped state
    def reset_bot_state():
        r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                            socket_timeout=3, decode_responses=True)
        r.set("system:bot_state", "stopped")
        return True, "Bot state reset to 'stopped'", ""

    run_test("Reset bot state", "lifecycle", reset_bot_state)

    # Test start
    def test_start():
        code, body = _http_post("/api/bot/start")
        if code == 200:
            state = body.get("state", "?") if isinstance(body, dict) else "?"
            return True, f"Bot start succeeded (state={state})", \
                   json.dumps(body, indent=2)[:200]
        detail = ""
        if isinstance(body, dict):
            detail = body.get("detail", str(body))
        return False, f"Bot start failed (HTTP {code})", detail[:300]

    run_test("POST /api/bot/start", "lifecycle", test_start)

    # Verify running state
    def verify_running():
        time.sleep(3)
        code, body = _http_get("/api/bot/status")
        if code == 200 and isinstance(body, dict):
            state = body.get("state", "?")
            docker_st = body.get("docker_status", "?")
            if state == "running":
                return True, f"Bot is running (docker={docker_st})", ""
            return False, f"Bot state is '{state}' (expected 'running')", \
                   json.dumps(body, indent=2)[:200]
        return False, f"Status check failed (HTTP {code})", str(body)[:200]

    run_test("Verify bot running", "lifecycle", verify_running)

    # Wait for agents to publish heartbeats
    def verify_agents_after_start():
        time.sleep(5)
        code, body = _http_get("/api/health")
        if code != 200 or not isinstance(body, dict):
            return False, f"Health check failed (HTTP {code})", ""

        agents = body.get("agents", {})
        connected = [a for a, info in agents.items() if info.get("connected")]
        disconnected = [a for a, info in agents.items() if not info.get("connected")]

        if len(disconnected) == 0:
            return True, f"All {len(agents)} agents connected after start", ""
        return False, f"{len(connected)}/{len(agents)} agents connected", \
               f"Disconnected: {disconnected}"

    run_test("Agents connected after start", "lifecycle", verify_agents_after_start)

    # Test stop
    def test_stop():
        code, body = _http_post("/api/bot/stop")
        if code == 200:
            state = body.get("state", "?") if isinstance(body, dict) else "?"
            return True, f"Bot stop succeeded (state={state})", \
                   json.dumps(body, indent=2)[:200]
        detail = ""
        if isinstance(body, dict):
            detail = body.get("detail", str(body))
        return False, f"Bot stop failed (HTTP {code})", detail[:300]

    run_test("POST /api/bot/stop", "lifecycle", test_stop)

    # Verify stopped state
    def verify_stopped():
        time.sleep(3)
        # After docker compose down, the API itself will be down too,
        # so check Redis directly
        try:
            r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                                socket_timeout=3, decode_responses=True)
            state = r.get("system:bot_state")
            if state == "stopped":
                return True, "Bot state is 'stopped'", ""
            return False, f"Bot state is '{state}' (expected 'stopped')", ""
        except Exception as e:
            # Redis might also be down after docker compose down
            return True, "Services stopped (Redis unreachable — expected after compose down)", \
                   str(e)[:200]

    run_test("Verify bot stopped", "lifecycle", verify_stopped)

    # Restart everything for subsequent tests
    def restart_for_tests():
        print("    Restarting containers for browser tests...")
        rc, out, err = _run_cmd(["docker", "compose", "up", "-d"], timeout=60)
        if rc != 0:
            return False, "Failed to restart containers", err[:300]
        # Wait for API
        for i in range(30):
            try:
                code, _ = _http_get("/api/health")
                if code == 200:
                    return True, "Containers restarted for browser tests", ""
            except Exception:
                pass
            time.sleep(1)
        return False, "API did not come back after restart", ""

    run_test("Restart for browser tests", "lifecycle", restart_for_tests)


# ===========================================================================
# PHASE 5: Browser UI Tests (Playwright)
# ===========================================================================

def phase5_browser():
    print("\n" + "=" * 60)
    print("PHASE 5: Browser UI Tests (Playwright)")
    print("=" * 60)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  ⏭ Playwright not installed. Install with:")
        print("     pip install playwright && playwright install chromium")
        report.add(TestResult(
            "Playwright import", "browser", False,
            "Playwright not installed",
            "pip install playwright && playwright install chromium",
        ))
        return

    # Determine which URL to test
    # Try the Vite dev server first (port 5173), fall back to FastAPI (port 8000)
    if _port_open("localhost", FRONTEND_DEV_PORT):
        base_url = f"http://localhost:{FRONTEND_DEV_PORT}"
        print(f"  Using Vite dev server at {base_url}")
    else:
        base_url = f"http://localhost:{DASHBOARD_PORT}"
        print(f"  Using FastAPI static at {base_url}")

    screenshots_dir = PROJECT_ROOT / "test_output" / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})

        # Test: Page loads
        def test_page_load():
            page.goto(base_url, wait_until="networkidle", timeout=15000)
            title = page.title()
            page.screenshot(path=str(screenshots_dir / "01_initial_load.png"))

            # Check for the app shell (look for POLYSCALPER text or main content)
            body_text = page.text_content("body") or ""
            if "POLYSCALPER" in body_text.upper() or "polyscalper" in body_text.lower():
                return True, f"Dashboard loaded (title='{title}')", ""
            if len(body_text.strip()) > 50:
                return True, f"Page loaded with content (title='{title}')", \
                       body_text[:200]
            return False, "Page loaded but appears empty", body_text[:200]

        run_test("Dashboard page load", "browser", test_page_load)

        # Test: Start button visible
        def test_start_button():
            # Look for start/power button
            btn = page.query_selector('[data-testid="start-button"]') \
                  or page.query_selector('button:has-text("Start")') \
                  or page.query_selector('button:has-text("Launch")') \
                  or page.query_selector('[class*="power"]') \
                  or page.query_selector('[class*="start"]')

            if btn:
                is_visible = btn.is_visible()
                text = btn.text_content() or btn.get_attribute("aria-label") or "?"
                return True, f"Start button found: '{text}' (visible={is_visible})", ""

            # Try finding by the circular power button description from the code
            # The CommandCenter has a big circular power button
            all_buttons = page.query_selector_all("button")
            button_texts = [b.text_content() or "" for b in all_buttons]
            return False, "Start button not found", \
                   f"Found {len(all_buttons)} buttons: {button_texts[:10]}"

        run_test("Start button visible", "browser", test_start_button)

        # Test: Bot status indicator
        def test_status_indicator():
            body_text = page.text_content("body") or ""
            for state in ["STOPPED", "RUNNING", "STARTING", "OFFLINE", "ONLINE"]:
                if state in body_text.upper():
                    return True, f"Status indicator shows '{state}'", ""
            return False, "No status indicator found", body_text[:300]

        run_test("Bot status indicator", "browser", test_status_indicator)

        # Test: Click start button
        def test_click_start():
            import redis as redis_lib
            # Reset state first
            try:
                r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                                    socket_timeout=3, decode_responses=True)
                r.set("system:bot_state", "stopped")
            except Exception:
                pass

            page.reload(wait_until="networkidle", timeout=10000)
            time.sleep(2)

            # Find and click start button
            btn = page.query_selector('[data-testid="start-button"]') \
                  or page.query_selector('button:has-text("Start")') \
                  or page.query_selector('button:has-text("Launch")')

            if not btn:
                # Try the power button (big circular button in CommandCenter)
                btns = page.query_selector_all("button")
                for b in btns:
                    cls = b.get_attribute("class") or ""
                    text = (b.text_content() or "").strip()
                    # Power buttons often have specific styling or SVG icons
                    if "power" in cls.lower() or "start" in cls.lower() \
                            or "⏻" in text or text == "":
                        # Could be the power button if it has an SVG child
                        svg = b.query_selector("svg")
                        if svg or "power" in cls.lower():
                            btn = b
                            break

            if not btn:
                page.screenshot(path=str(screenshots_dir / "02_no_start_button.png"))
                return False, "Could not find start button to click", ""

            btn.click()
            time.sleep(1)

            page.screenshot(path=str(screenshots_dir / "02_after_start_click.png"))

            # Check if a confirmation modal appeared
            body_text = page.text_content("body") or ""
            if "confirm" in body_text.lower() or "launch" in body_text.lower():
                # Click the confirm/launch button in the modal
                confirm = page.query_selector('button:has-text("Launch")') \
                          or page.query_selector('button:has-text("Confirm")') \
                          or page.query_selector('button:has-text("Yes")')
                if confirm:
                    confirm.click()
                    time.sleep(3)
                    page.screenshot(path=str(screenshots_dir / "03_after_confirm.png"))

            # Wait a moment and check state
            time.sleep(5)
            page.screenshot(path=str(screenshots_dir / "04_running_state.png"))

            body_text = page.text_content("body") or ""
            if "RUNNING" in body_text.upper() or "STARTING" in body_text.upper():
                return True, "Bot started via UI", ""

            # Check API directly
            try:
                code, status = _http_get("/api/bot/status")
                if isinstance(status, dict):
                    state = status.get("state", "?")
                    return state in ("running", "starting"), \
                           f"Bot state after UI click: {state}", \
                           json.dumps(status, indent=2)
            except Exception:
                pass

            return False, "Could not verify bot started via UI", body_text[:300]

        run_test("Click start button", "browser", test_click_start)

        # Test: Market data / chart visible
        def test_chart_visible():
            page.reload(wait_until="networkidle", timeout=10000)
            time.sleep(3)

            # Look for canvas (candlestick chart) or chart container
            canvas = page.query_selector("canvas")
            chart_div = page.query_selector('[class*="chart"]') \
                        or page.query_selector('[class*="Chart"]')

            page.screenshot(path=str(screenshots_dir / "05_chart_check.png"))

            if canvas:
                box = canvas.bounding_box()
                if box and box["width"] > 100 and box["height"] > 100:
                    return True, f"Chart canvas rendered ({box['width']}x{box['height']}px)", ""
                return False, "Chart canvas exists but too small", str(box)

            if chart_div:
                return True, "Chart container found", ""

            body_text = page.text_content("body") or ""
            if "BTC" in body_text or "ETH" in body_text:
                return True, "Market data references found in page", ""

            return False, "No chart or market data visible", ""

        run_test("Chart/market data visible", "browser", test_chart_visible)

        # Test: Click stop button
        def test_click_stop():
            # First ensure bot is in running state
            import redis as redis_lib
            try:
                r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                                    socket_timeout=3, decode_responses=True)
                r.set("system:bot_state", "running")
            except Exception:
                pass

            page.reload(wait_until="networkidle", timeout=10000)
            time.sleep(2)

            # The same power button should now be a stop button
            btn = page.query_selector('[data-testid="stop-button"]') \
                  or page.query_selector('button:has-text("Stop")') \
                  or page.query_selector('[data-testid="start-button"]')

            if not btn:
                btns = page.query_selector_all("button")
                for b in btns:
                    cls = b.get_attribute("class") or ""
                    if "power" in cls.lower() or "stop" in cls.lower():
                        btn = b
                        break

            if not btn:
                page.screenshot(path=str(screenshots_dir / "06_no_stop_button.png"))
                return False, "Could not find stop button", ""

            btn.click()
            time.sleep(5)
            page.screenshot(path=str(screenshots_dir / "06_after_stop.png"))

            # Check state
            try:
                r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                                    socket_timeout=3, decode_responses=True)
                state = r.get("system:bot_state")
                if state in ("stopped", "stopping", None):
                    return True, f"Bot stopped via UI (state={state})", ""
                return False, f"Bot state after stop click: {state}", ""
            except Exception:
                return True, "Redis unreachable after stop (expected if compose down)", ""

        run_test("Click stop button", "browser", test_click_stop)

        # Test: Console errors
        def test_console_errors():
            page.reload(wait_until="networkidle", timeout=10000)
            time.sleep(3)
            # Collect console errors from the page
            errors = []
            page.on("console", lambda msg: errors.append(msg.text)
                     if msg.type == "error" else None)
            time.sleep(3)

            page.screenshot(path=str(screenshots_dir / "07_final_state.png"))

            if not errors:
                return True, "No console errors detected", ""
            return False, f"{len(errors)} console errors", "\n".join(errors[:10])

        run_test("Browser console errors", "browser", test_console_errors)

        browser.close()


# ===========================================================================
# PHASE 6: Log Collection
# ===========================================================================

def phase6_logs(logs_dir: Path):
    print("\n" + "=" * 60)
    print("PHASE 6: Log Collection")
    print("=" * 60)

    logs_dir.mkdir(parents=True, exist_ok=True)

    # Collect Docker logs for each service
    for service in DOCKER_SERVICES:
        def collect_log(svc=service):
            rc, out, err = _run_cmd(
                ["docker", "compose", "logs", "--tail=200", svc],
                timeout=10,
            )
            log_content = out if out else err
            log_path = logs_dir / f"{svc}.log"
            log_path.write_text(log_content)
            report.logs[svc] = str(log_path)

            lines = log_content.strip().split("\n")
            # Only match actual error log lines, not source code containing "error" as text
            error_lines = [
                l for l in lines
                if ("error" in l.lower() or "traceback" in l.lower())
                and not l.strip().startswith(("#", "//", "regex=", "level:"))
                and "HTTP/1.1\" 200" not in l
            ]

            if error_lines:
                return False, f"{len(error_lines)} errors in {len(lines)} lines → {log_path}", \
                       "\n".join(error_lines[:5])
            return True, f"{len(lines)} lines, no errors → {log_path}", ""

        run_test(f"Logs: {service}", "logs", collect_log)

    # Also collect docker compose ps
    def collect_ps():
        rc, out, err = _run_cmd(["docker", "compose", "ps", "-a"])
        ps_path = logs_dir / "docker_compose_ps.txt"
        ps_path.write_text(out)
        return True, f"Container status saved to {ps_path}", ""

    run_test("Docker ps", "logs", collect_ps)

    # Collect Redis debug info
    def collect_redis_info():
        try:
            import redis as redis_lib
            r = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0,
                                socket_timeout=3, decode_responses=True)

            info = r.info()
            keys = {}
            for key_pattern in [
                "system:bot_state",
                "system:health:*",
                "learner:weights:current",
                "price:btc:1m",
                "price:eth:1m",
                "system:data_stale",
            ]:
                if "*" in key_pattern:
                    found = r.keys(key_pattern)
                    for k in found:
                        keys[k] = r.type(k)
                else:
                    if not r.exists(key_pattern):
                        keys[key_pattern] = None
                        continue
                    ktype = r.type(key_pattern)
                    if ktype == "string":
                        keys[key_pattern] = r.get(key_pattern)
                    elif ktype == "hash":
                        keys[key_pattern] = f"<hash: {r.hlen(key_pattern)} fields>"
                    elif ktype == "zset":
                        keys[key_pattern] = f"<zset: {r.zcard(key_pattern)} members>"
                    else:
                        keys[key_pattern] = f"<{ktype}>"

            redis_path = logs_dir / "redis_state.json"
            redis_path.write_text(json.dumps({
                "server_version": info.get("redis_version"),
                "connected_clients": info.get("connected_clients"),
                "used_memory_human": info.get("used_memory_human"),
                "keys": keys,
            }, indent=2, default=str))

            return True, f"Redis state saved to {redis_path}", ""
        except Exception as e:
            return False, f"Could not collect Redis state: {e}", ""

    run_test("Redis state dump", "logs", collect_redis_info)


# ===========================================================================
# Report
# ===========================================================================

def print_report(logs_dir: Path):
    print("\n" + "=" * 60)
    print("SYSTEM TEST REPORT")
    print("=" * 60)

    total_duration = report.end_time - report.start_time

    # Summary by phase
    phases = {}
    for r in report.results:
        phases.setdefault(r.phase, {"passed": 0, "failed": 0})
        if r.passed:
            phases[r.phase]["passed"] += 1
        else:
            phases[r.phase]["failed"] += 1

    print(f"\nTotal: {report.passed}/{report.total} passed, "
          f"{report.failed} failed ({total_duration:.1f}s)")
    print()

    for phase, counts in phases.items():
        icon = "✓" if counts["failed"] == 0 else "✗"
        print(f"  {icon} {phase}: {counts['passed']}/{counts['passed'] + counts['failed']}")

    # Failed tests detail
    failed = [r for r in report.results if not r.passed]
    if failed:
        print(f"\n{'—' * 60}")
        print("FAILURES:")
        print(f"{'—' * 60}")
        for r in failed:
            print(f"\n  ✗ [{r.phase}] {r.name}")
            print(f"    {r.message}")
            if r.detail:
                for line in r.detail.strip().split("\n")[:8]:
                    print(f"      {line}")

    # Diagnosis
    print(f"\n{'—' * 60}")
    print("DIAGNOSIS & RECOMMENDATIONS:")
    print(f"{'—' * 60}")

    # Analyze patterns
    api_failures = [r for r in failed if r.phase == "api"]
    docker_failures = [r for r in failed if r.phase == "docker"]
    lifecycle_failures = [r for r in failed if r.phase == "lifecycle"]
    redis_failures = [r for r in failed if r.phase == "redis"]

    if docker_failures:
        print("\n  [DOCKER] Container issues detected:")
        print("    - Run: docker compose logs --tail=50")
        print("    - Check: docker compose ps -a")
        print("    - Rebuild: docker compose build --no-cache")

    if redis_failures:
        print("\n  [REDIS] Data/connectivity issues:")
        print("    - The data_pipeline agent may be crashing before ingesting data")
        print("    - Check: docker compose logs data_pipeline")

    market_data_fail = any("market-data" in r.name for r in api_failures)
    if market_data_fail:
        print("\n  [MARKET DATA] The /api/market-data endpoint is failing:")
        print("    - Bug: 'RedisClient' object has no attribute 'r'")
        print("    - Fix: In src/dashboard_api/routes/market_data.py line 55,")
        print("      change `client.client.zrevrange(...)` or ensure the Docker")
        print("      image is rebuilt with latest code")

    polymarket_fail = any("polymarket" in r.name for r in api_failures)
    if polymarket_fail:
        print("\n  [POLYMARKET] Markets endpoint returning empty:")
        print("    - Bug: 'str' object has no attribute 'get' in _parse_market()")
        print("    - The Polymarket API `outcomes` field contains strings, not dicts")
        print("    - Fix: Update outcome price parsing in polymarket_markets.py")

    if lifecycle_failures:
        print("\n  [LIFECYCLE] Bot start/stop issues:")
        print("    - The dashboard_api runs docker compose from inside a container")
        print("    - This requires the Docker socket mounted + compose binary")
        print("    - Check COMPOSE_CWD and docker-compose.yml mount in docker-compose.yml")

    print(f"\n  Logs saved to: {logs_dir}/")
    if report.logs:
        for svc, path in report.logs.items():
            print(f"    - {svc}: {path}")

    # Save JSON report
    report_path = logs_dir / "test_report.json"
    report_data = {
        "timestamp": datetime.now().isoformat(),
        "duration_sec": total_duration,
        "summary": {
            "total": report.total,
            "passed": report.passed,
            "failed": report.failed,
        },
        "phases": phases,
        "results": [
            {
                "name": r.name,
                "phase": r.phase,
                "passed": r.passed,
                "message": r.message,
                "detail": r.detail[:500],
                "duration_ms": r.duration_ms,
            }
            for r in report.results
        ],
    }
    report_path.write_text(json.dumps(report_data, indent=2))
    print(f"\n  JSON report: {report_path}")


# ===========================================================================
# Main
# ===========================================================================

def main():
    parser = argparse.ArgumentParser(description="PolyScalper AI System Test")
    parser.add_argument("--skip-build", action="store_true",
                        help="Skip Docker image rebuild")
    parser.add_argument("--skip-browser", action="store_true",
                        help="Skip Playwright browser tests")
    parser.add_argument("--skip-lifecycle", action="store_true",
                        help="Skip bot start/stop lifecycle test")
    parser.add_argument("--skip-docker", action="store_true",
                        help="Skip Docker build/start (assume already running)")
    parser.add_argument("--logs-dir", type=str, default=None,
                        help="Directory for log output")
    args = parser.parse_args()

    logs_dir = Path(args.logs_dir) if args.logs_dir else \
        PROJECT_ROOT / "test_output" / datetime.now().strftime("%Y%m%d_%H%M%S")

    print("=" * 60)
    print("  PolyScalper AI — System Integration Test")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Project: {PROJECT_ROOT}")
    print(f"  Logs:    {logs_dir}")
    print("=" * 60)

    report.start_time = time.time()

    # Phase 0: Pre-flight
    phase0_preflight()

    # Phase 1: Docker
    if not args.skip_docker:
        docker_ok = phase1_docker(skip_build=args.skip_build)
        if not docker_ok:
            print("\n⚠ Docker setup failed — running remaining tests against whatever is up.")
    else:
        print("\n⏭ Skipping Docker build/start (--skip-docker)")

    # Phase 2: Redis
    if _port_open(REDIS_HOST, REDIS_PORT):
        phase2_redis()
    else:
        print("\n⏭ Skipping Redis tests (port 6379 not open)")

    # Phase 3: API
    if _port_open("localhost", DASHBOARD_PORT):
        phase3_api()
    else:
        print("\n⏭ Skipping API tests (port 8000 not open)")

    # Phase 4: Bot lifecycle
    if not args.skip_lifecycle and _port_open("localhost", DASHBOARD_PORT):
        phase4_bot_lifecycle()
    else:
        print("\n⏭ Skipping lifecycle tests")

    # Phase 5: Browser
    if not args.skip_browser:
        phase5_browser()
    else:
        print("\n⏭ Skipping browser tests (--skip-browser)")

    # Phase 6: Logs
    phase6_logs(logs_dir)

    report.end_time = time.time()

    # Print report
    print_report(logs_dir)

    # Exit code
    sys.exit(0 if report.failed == 0 else 1)


if __name__ == "__main__":
    main()
