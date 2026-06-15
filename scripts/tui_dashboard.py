#!/usr/bin/env python3
"""
PolyScalper AI — Live Terminal Dashboard
Polls Redis + dashboard API every 2s and renders a Rich TUI.
Exit: q  |  Logs: l  |  Tutorial: t  |  Refresh: r
"""
from __future__ import annotations

import json
import os
import sys
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import httpx
import redis as redis_lib
from rich import box
from rich.columns import Columns
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from config.app_timezone import display_tz

# ──────────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────────
AGENTS = ["data_pipeline", "ta", "risk", "executor", "narrative", "learner"]
REFRESH_SECONDS = 2
API_TIMEOUT = 5
API_URL = "http://localhost:8000/api/metrics"
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

TUTORIAL_PAGES = [
    """[bold cyan]╔══════════════════════════════════════════════════╗
║      PolyScalper AI — Welcome!  (1/5)           ║
╚══════════════════════════════════════════════════╝[/bold cyan]

PolyScalper AI scalps [bold]binary prediction markets[/bold] on Polymarket.

Modes:  [yellow]PAPER[/yellow] — simulated  |  [red]LIVE[/red] — real orders (500+ paper trades first)

5-minute decision cycle:
  Market data → Technical Analysis → Risk check → Order""",

    """[bold cyan]╔══════════════════════════════════════════════════╗
║      The 6 Agents  (2/5)                        ║
╚══════════════════════════════════════════════════╝[/bold cyan]

[bold]Critical Path[/bold] (sync, <500ms):
  [green]data_pipeline[/green]  ▸ Odds, liquidity, BTC price feed
  [green]ta[/green]            ▸ Wyckoff patterns, signal generation
  [green]risk[/green]          ▸ Position sizing, loss cap checks
  [green]executor[/green]      ▸ Signal fusion, CLOB order execution

[bold]Async:[/bold]
  [cyan]narrative[/cyan]      ▸ LLM sentiment (degrades gracefully)
  [cyan]learner[/cyan]        ▸ Meta-learning, weight calibration""",

    """[bold cyan]╔══════════════════════════════════════════════════╗
║      Reading the TUI  (3/5)                     ║
╚══════════════════════════════════════════════════╝[/bold cyan]

[bold]AGENTS (top-left)[/bold]
  Status + heartbeat age.
  [green]RUNNING[/green] = healthy  [yellow]STARTING[/yellow] = init  [red]HALTED[/red] = problem

[bold]MARKET SIGNALS (top-right)[/bold]
  Active market IDs, direction, probability, confidence, EV bps.
  Orange banner if data is stale and trading is halted.

[bold]TRADING METRICS (bottom)[/bold]
  24h win rate vs break-even, trade count, PnL, LLM spend.""",

    """[bold cyan]╔══════════════════════════════════════════════════╗
║      Safety Thresholds  (4/5)                   ║
╚══════════════════════════════════════════════════╝[/bold cyan]

[red bold]Hard stops — system halts automatically:[/red bold]
  Daily loss cap           [bold]3%[/bold] of capital
  Drawdown circuit breaker [bold]5%[/bold] of capital
  Data stale timeout       [bold]30s[/bold] without fresh data

[yellow]Minimums before a trade is placed:[/yellow]
  Confidence threshold   ≥ [bold]0.58[/bold]
  Market liquidity       ≥ [bold]$5,000[/bold] within 2% of mid
  Max slippage           ≤ [bold]1%[/bold]""",

    """[bold cyan]╔══════════════════════════════════════════════════╗
║      How to Stop  (5/5)                         ║
╚══════════════════════════════════════════════════╝[/bold cyan]

[bold]In the TUI:[/bold]  press [yellow]q[/yellow] — exits dashboard, containers keep running.

[bold]Key bindings:[/bold]
  [cyan]l[/cyan]  → stream Docker logs for a specific agent
  [cyan]t[/cyan]  → show this tutorial inline
  [cyan]r[/cyan]  → force immediate refresh

[bold]Fully stop all containers:[/bold]
  [yellow]./scripts/start.sh --stop[/yellow]  or  [yellow]docker compose down[/yellow]""",
]

# ──────────────────────────────────────────────────────────────────
# Data classes
# ──────────────────────────────────────────────────────────────────
@dataclass
class AgentStatus:
    name: str
    status: str = "UNKNOWN"
    last_seen: float = 0.0
    reason: str = ""


@dataclass
class SignalInfo:
    market_id: str
    direction: str = "?"
    probability: float = 0.0
    confidence: float = 0.0
    ev_bps: float = 0.0


@dataclass
class PortfolioInfo:
    decision: str = "?"
    reason: str = ""


@dataclass
class Weights:
    ta: float = 1.0
    narrative: float = 0.0
    learner: float = 0.0


@dataclass
class Metrics:
    win_rate: float = 0.0
    trade_count: int = 0
    net_pnl: float = 0.0
    cost_per_trade: float = 0.0
    llm_spend: float = 0.0
    break_even: float = 0.0
    gate_passed: bool = False
    api_online: bool = False


@dataclass
class DashState:
    agents: list[AgentStatus] = field(default_factory=list)
    signals: list[SignalInfo] = field(default_factory=list)
    portfolio: PortfolioInfo = field(default_factory=PortfolioInfo)
    weights: Weights = field(default_factory=Weights)
    metrics: Metrics = field(default_factory=Metrics)
    data_stale: bool = False
    llm_spend: float = 0.0
    mode: str = "PAPER"
    last_updated: float = field(default_factory=time.time)
    error: str = ""


# ──────────────────────────────────────────────────────────────────
# Redis helpers
# ──────────────────────────────────────────────────────────────────
def _redis_client() -> Optional[redis_lib.Redis]:
    try:
        r = redis_lib.from_url(REDIS_URL, socket_timeout=1, decode_responses=True)
        r.ping()
        return r
    except Exception:
        return None


def _safe_json(value: Optional[str]) -> dict:
    if not value:
        return {}
    try:
        return json.loads(value)
    except Exception:
        return {}


def fetch_state() -> DashState:
    state = DashState()
    r = _redis_client()

    if r is None:
        state.error = "Redis unreachable"
        return state

    try:
        # Agent heartbeats
        now = time.time()
        for name in AGENTS:
            raw = r.get(f"system:health:{name}")
            data = _safe_json(raw)
            if not data and raw:
                # Treat plain string as status
                data = {"status": raw}
            age = now - float(data.get("timestamp", 0)) if data.get("timestamp") else (
                now if not data else 0
            )
            status = data.get("status", "UNKNOWN" if not raw else "RUNNING")
            if not raw:
                status = "STOPPED"
                age = 0.0
            state.agents.append(AgentStatus(
                name=name,
                status=status.upper(),
                last_seen=age,
                reason=data.get("reason", ""),
            ))

        # Data staleness
        state.data_stale = r.get("system:data_stale") == "1"

        # Active market signals
        active_ids_raw = r.smembers("pipeline:active_market_ids")
        active_ids = list(active_ids_raw) if active_ids_raw else []
        for mid in active_ids[:6]:  # cap display to 6
            sig_raw = r.hgetall(f"signal:ta:{mid}")
            if sig_raw:
                state.signals.append(SignalInfo(
                    market_id=mid,
                    direction=sig_raw.get("direction", "?"),
                    probability=float(sig_raw.get("probability", 0)),
                    confidence=float(sig_raw.get("confidence", 0)),
                    ev_bps=float(sig_raw.get("ev_after_costs_bps", 0)),
                ))

        # Portfolio / risk decision
        port_raw = r.get("risk:portfolio")
        port = _safe_json(port_raw)
        state.portfolio = PortfolioInfo(
            decision=port.get("decision", "?"),
            reason=port.get("reason", ""),
        )

        # Learner weights
        w_raw = r.hgetall("learner:weights:current")
        if w_raw:
            state.weights = Weights(
                ta=float(w_raw.get("ta", 1.0)),
                narrative=float(w_raw.get("narrative", 0.0)),
                learner=float(w_raw.get("learner", 0.0)),
            )

        # LLM daily spend
        spend_raw = r.get("system:llm:daily_spend")
        state.llm_spend = float(spend_raw) if spend_raw else 0.0

        # Mode
        mode_raw = r.get("system:mode")
        state.mode = (mode_raw or "PAPER").upper()

    except Exception as exc:
        state.error = f"Redis error: {exc}"

    # Dashboard API metrics
    try:
        resp = httpx.get(API_URL, timeout=API_TIMEOUT)
        if resp.status_code == 200:
            data = resp.json()
            m = Metrics(api_online=True)
            m.win_rate = data.get("win_rate", 0.0)
            m.trade_count = data.get("trade_count", 0)
            m.net_pnl = data.get("net_pnl", 0.0)
            m.cost_per_trade = data.get("cost_per_trade", 0.0)
            m.llm_spend = state.llm_spend
            m.break_even = data.get("break_even", 0.517)
            rel = data.get("reliability", {})
            m.gate_passed = bool(rel.get("gate_passed", False))
            state.metrics = m
        else:
            state.metrics = Metrics(api_online=False, llm_spend=state.llm_spend)
    except Exception:
        state.metrics = Metrics(api_online=False, llm_spend=state.llm_spend)

    state.last_updated = time.time()
    return state


# ──────────────────────────────────────────────────────────────────
# Render helpers
# ──────────────────────────────────────────────────────────────────
_STATUS_COLOUR = {
    "RUNNING": "green",
    "STARTING": "yellow",
    "INIT": "yellow",
    "PAUSED": "yellow",
    "HALTED": "red",
    "STOPPED": "red",
    "UNKNOWN": "red",
}


def _status_text(agent: AgentStatus) -> Text:
    colour = _STATUS_COLOUR.get(agent.status, "white")
    t = Text()
    t.append(f"{agent.status:<10}", style=f"bold {colour}")
    if agent.status in ("HALTED",) and agent.reason:
        t.append(f" ({agent.reason[:20]})", style="dim red")
    return t


def _heartbeat_text(agent: AgentStatus) -> Text:
    if agent.status == "STOPPED":
        return Text("no hb", style="dim red")
    age = agent.last_seen
    if age < 5:
        return Text(f"{age:.0f}s", style="green")
    if age < 15:
        return Text(f"{age:.0f}s", style="yellow")
    return Text(f"{age:.0f}s", style="red")


def render_agents(state: DashState) -> Panel:
    table = Table(box=None, show_header=True, padding=(0, 1), expand=True)
    table.add_column("Agent", style="bold", min_width=14)
    table.add_column("Status", min_width=12)
    table.add_column("Hb", justify="right", min_width=5)

    for agent in state.agents:
        table.add_row(agent.name, _status_text(agent), _heartbeat_text(agent))

    return Panel(table, title="[bold]AGENTS[/bold]", border_style="blue", padding=(0, 1))


def render_signals(state: DashState) -> Panel:
    lines: list[Text | str] = []

    if state.data_stale:
        stale_banner = Text("⚠  DATA STALE — TRADING HALTED", style="bold yellow on red")
        lines.append(stale_banner)
        lines.append("")

    if state.signals:
        for sig in state.signals:
            t = Text()
            t.append(f"{sig.market_id:<22}", style="bold white")
            direction_style = "green" if sig.direction.upper() in ("YES", "UP", "BUY") else "red"
            t.append(f"{sig.direction:<5}", style=f"bold {direction_style}")
            t.append(f"p={sig.probability:.2f}  ", style="cyan")
            t.append(f"c={sig.confidence:.2f}  ", style="magenta")
            ev_style = "green" if sig.ev_bps > 0 else "red"
            t.append(f"EV={sig.ev_bps:+.0f}bps", style=ev_style)
            lines.append(t)
    else:
        lines.append(Text("Waiting for first cycle...", style="dim"))

    lines.append("")
    # Risk decision
    decision_style = "green" if state.portfolio.decision in ("APPROVED", "OK") else "yellow"
    risk_line = Text()
    risk_line.append("Risk: ", style="dim")
    risk_line.append(state.portfolio.decision or "?", style=f"bold {decision_style}")
    if state.portfolio.reason:
        risk_line.append(f"  ({state.portfolio.reason[:30]})", style="dim")
    lines.append(risk_line)

    # Active market count
    lines.append(Text(f"Active markets: {len(state.signals)}", style="dim"))

    # Weights
    w = state.weights
    lines.append(Text(
        f"Weights: TA={w.ta:.2f}  Narr={w.narrative:.2f}  Lrn={w.learner:.2f}",
        style="dim cyan",
    ))

    from rich.console import Group
    content = Group(*lines)
    return Panel(content, title="[bold]MARKET SIGNALS[/bold]", border_style="blue", padding=(0, 1))


def render_metrics(state: DashState) -> Panel:
    m = state.metrics
    t = Text()

    if not m.api_online:
        t.append("Dashboard API offline — metrics unavailable", style="dim red")
        t.append("   |   ", style="dim")
        t.append(f"LLM spend: ${state.llm_spend:.2f}/$1.00", style="yellow")
    else:
        wr_style = "green" if m.win_rate >= m.break_even else "red"
        t.append("Win rate: ", style="dim")
        t.append(f"{m.win_rate * 100:.1f}%", style=f"bold {wr_style}")
        t.append("  Trades: ", style="dim")
        t.append(str(m.trade_count), style="bold")
        t.append("  PnL: ", style="dim")
        pnl_style = "green" if m.net_pnl >= 0 else "red"
        t.append(f"${m.net_pnl:+.2f}", style=f"bold {pnl_style}")
        t.append("  Cost/trade: ", style="dim")
        t.append(f"${m.cost_per_trade:.3f}", style="yellow")
        t.append("  LLM spend: ", style="dim")
        spend_style = "red" if m.llm_spend > 0.80 else "yellow" if m.llm_spend > 0.50 else "green"
        t.append(f"${m.llm_spend:.2f}/$1.00", style=spend_style)
        t.append("  Break-even: ", style="dim")
        t.append(f"{m.break_even * 100:.1f}%", style="dim cyan")
        t.append("  Gate: ", style="dim")
        if m.gate_passed:
            t.append("✓ PAPER READY", style="bold green")
        else:
            t.append("✗ NOT YET", style="bold yellow")

    return Panel(t, title="[bold]TRADING METRICS (24h)[/bold]", border_style="blue", padding=(0, 1))


def render_footer(state: DashState) -> Panel:
    updated = datetime.fromtimestamp(state.last_updated, tz=display_tz()).strftime("%H:%M:%S %Z")
    mode_style = "bold red" if state.mode == "LIVE" else "bold yellow"
    t = Text()
    t.append("[q]", style="bold white")
    t.append(" quit  ", style="dim")
    t.append("[l]", style="bold white")
    t.append(" docker logs  ", style="dim")
    t.append("[t]", style="bold white")
    t.append(" tutorial  ", style="dim")
    t.append("[r]", style="bold white")
    t.append(" refresh  ", style="dim")
    t.append("│  Mode: ", style="dim")
    t.append(state.mode, style=mode_style)
    t.append(f"  │  Updated: {updated}", style="dim")
    if state.error:
        t.append(f"  │  {state.error}", style="red")
    return Panel(t, border_style="dim blue", padding=(0, 1))


def build_layout(state: DashState) -> Layout:
    root = Layout()
    root.split_column(
        Layout(name="header", size=1),
        Layout(name="main"),
        Layout(name="metrics", size=5),
        Layout(name="footer", size=3),
    )

    # Header
    mode_style = "bold red" if state.mode == "LIVE" else "bold yellow"
    now_str = datetime.now(display_tz()).strftime("%H:%M:%S %Z")
    header_text = Text()
    header_text.append(" PolyScalper AI ", style="bold cyan")
    header_text.append("│ ", style="dim")
    header_text.append(state.mode, style=mode_style)
    header_text.append(f" │ {now_str}", style="dim")
    root["header"].update(header_text)

    # Main split: agents | signals
    root["main"].split_row(
        Layout(name="agents", ratio=2),
        Layout(name="signals", ratio=3),
    )
    root["main"]["agents"].update(render_agents(state))
    root["main"]["signals"].update(render_signals(state))

    # Metrics
    root["metrics"].update(render_metrics(state))

    # Footer
    root["footer"].update(render_footer(state))

    return root


# ──────────────────────────────────────────────────────────────────
# Key binding thread (non-blocking stdin)
# ──────────────────────────────────────────────────────────────────
class KeyReader:
    def __init__(self) -> None:
        self.quit = False
        self.force_refresh = False
        self.show_tutorial = False
        self.show_logs = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._fd = None
        self._original_attrs = None
        self._paused = False

    def start(self) -> None:
        self._thread.start()

    def pause_for_input(self) -> None:
        """Pause raw mode to allow normal input() calls."""
        import termios
        if self._fd is not None and self._original_attrs is not None and not self._paused:
            try:
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._original_attrs)
                self._paused = True
            except Exception:
                pass

    def resume_raw_mode(self) -> None:
        """Resume raw mode after input() calls."""
        import tty
        if self._fd is not None and self._paused:
            try:
                tty.setraw(self._fd)
                self._paused = False
            except Exception:
                pass

    def _run(self) -> None:
        import tty
        import termios
        self._fd = sys.stdin.fileno()
        self._original_attrs = termios.tcgetattr(self._fd)
        try:
            tty.setraw(self._fd)
            while not self.quit:
                ch = sys.stdin.read(1)
                if ch in ("q", "Q", "\x03"):  # q or Ctrl+C
                    self.quit = True
                elif ch in ("r", "R"):
                    self.force_refresh = True
                elif ch in ("t", "T"):
                    self.show_tutorial = True
                elif ch in ("l", "L"):
                    self.show_logs = True
        finally:
            import termios
            if self._original_attrs:
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._original_attrs)


def show_tutorial_inline(console: Console, keys: KeyReader) -> None:
    keys.pause_for_input()
    try:
        console.clear()
        for i, page in enumerate(TUTORIAL_PAGES):
            console.clear()
            console.print("")
            console.print(page)
            console.print("")
            console.print(
                f"[dim]── Page {i+1}/{len(TUTORIAL_PAGES)} ── press [bold]Enter[/bold] to continue ──[/dim]"
            )
            try:
                input()
            except (EOFError, KeyboardInterrupt):
                break
        console.clear()
    finally:
        keys.resume_raw_mode()


def prompt_logs(console: Console, keys: KeyReader) -> None:
    keys.pause_for_input()
    try:
        console.print("\n[bold]Agent logs[/bold] — enter agent name:")
        console.print("[dim]  data_pipeline  ta  risk  executor  narrative  learner  dashboard_api[/dim]")
        try:
            agent = input("Agent: ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if agent:
            subprocess.run(
                ["docker", "compose", "logs", "--tail=50", "-f", agent],
                cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            )
    finally:
        keys.resume_raw_mode()


# ──────────────────────────────────────────────────────────────────
# Main loop
# ──────────────────────────────────────────────────────────────────
def main() -> None:
    console = Console()

    # Check rich + redis available
    try:
        import rich  # noqa: F401
    except ImportError:
        print("ERROR: 'rich' not installed. Run: pip install rich>=13.0.0")
        sys.exit(1)

    keys = KeyReader()
    keys.start()

    state = fetch_state()
    last_fetch = time.time()

    with Live(build_layout(state), console=console, refresh_per_second=4, screen=True) as live:
        try:
            while not keys.quit:
                now = time.time()
                needs_refresh = (now - last_fetch >= REFRESH_SECONDS) or keys.force_refresh

                if keys.show_tutorial:
                    keys.show_tutorial = False
                    live.stop()
                    show_tutorial_inline(console, keys)
                    live.start()

                if keys.show_logs:
                    keys.show_logs = False
                    live.stop()
                    prompt_logs(console, keys)
                    live.start()

                if needs_refresh:
                    keys.force_refresh = False
                    state = fetch_state()
                    last_fetch = time.time()

                live.update(build_layout(state))
                time.sleep(0.1)

        except KeyboardInterrupt:
            keys.quit = True

    # Clean exit message
    console.print("\n[bold green]Dashboard closed.[/bold green]")
    console.print("[dim]Containers are still running. To stop: [bold]./scripts/start.sh --stop[/bold][/dim]\n")


if __name__ == "__main__":
    main()
