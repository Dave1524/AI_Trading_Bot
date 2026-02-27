import { useState, useEffect, useRef, useCallback } from "react";

// ═══════════════════════════════════════════════════════════════
// POLYSCALPER AI — Trading Command Center
// Design Philosophy: "Dark Terminal Precision"
// Inspired by Bloomberg Terminal clarity meets modern web elegance
// ═══════════════════════════════════════════════════════════════

// ── Simulated Data ──────────────────────────────────────────────
const generateCandlestickData = (count, basePrice, volatility) => {
  const data = [];
  let price = basePrice;
  const now = Date.now();
  for (let i = count; i >= 0; i--) {
    const open = price;
    const change = (Math.random() - 0.48) * volatility;
    const high = open + Math.abs(change) + Math.random() * volatility * 0.5;
    const low = open - Math.abs(change) - Math.random() * volatility * 0.3;
    const close = open + change;
    price = close;
    data.push({
      time: now - i * 60000,
      open: +open.toFixed(2),
      high: +high.toFixed(2),
      low: +low.toFixed(2),
      close: +close.toFixed(2),
      volume: Math.floor(Math.random() * 500 + 100),
    });
  }
  return data;
};

const polymarketData = [
  { id: 1, market: "BTC > $98,000 at 15:00 UTC", yes: 0.62, no: 0.38, volume: "$124K", expiry: "14 min", trend: "up", change: +0.05 },
  { id: 2, market: "ETH > $2,750 at 15:00 UTC", yes: 0.44, no: 0.56, volume: "$89K", expiry: "14 min", trend: "down", change: -0.03 },
  { id: 3, market: "BTC > $97,500 at 15:05 UTC", yes: 0.78, no: 0.22, volume: "$201K", expiry: "19 min", trend: "up", change: +0.02 },
  { id: 4, market: "ETH > $2,800 at 15:05 UTC", yes: 0.31, no: 0.69, volume: "$67K", expiry: "19 min", trend: "down", change: -0.08 },
  { id: 5, market: "BTC > $98,500 at 15:10 UTC", yes: 0.41, no: 0.59, volume: "$156K", expiry: "24 min", trend: "flat", change: +0.01 },
  { id: 6, market: "ETH > $2,700 at 15:10 UTC", yes: 0.71, no: 0.29, volume: "$93K", expiry: "24 min", trend: "up", change: +0.04 },
];

const tradeHistory = [
  { id: 1, time: "14:42:31", market: "BTC >98K", side: "YES", entry: 0.58, exit: 0.63, pnl: +4.82, status: "win" },
  { id: 2, time: "14:39:15", market: "ETH >2750", side: "NO", entry: 0.54, exit: 0.59, pnl: +3.21, status: "win" },
  { id: 3, time: "14:35:02", market: "BTC >97.5K", side: "YES", entry: 0.72, exit: 0.69, pnl: -2.88, status: "loss" },
  { id: 4, time: "14:31:44", market: "BTC >98K", side: "YES", entry: 0.55, exit: 0.61, pnl: +5.14, status: "win" },
  { id: 5, time: "14:28:19", market: "ETH >2800", side: "NO", entry: 0.61, exit: 0.58, pnl: -2.15, status: "loss" },
  { id: 6, time: "14:24:55", market: "BTC >97.5K", side: "YES", entry: 0.69, exit: 0.74, pnl: +4.33, status: "win" },
  { id: 7, time: "14:21:08", market: "ETH >2750", side: "YES", entry: 0.48, exit: 0.52, pnl: +3.67, status: "win" },
  { id: 8, time: "14:17:33", market: "BTC >98.5K", side: "NO", entry: 0.57, exit: 0.54, pnl: -1.92, status: "loss" },
];

const agentStatuses = [
  { name: "Data Ingestion", status: "active", latency: "12ms", icon: "◉" },
  { name: "Technical Analysis", status: "active", latency: "45ms", icon: "◈" },
  { name: "Risk Manager", status: "active", latency: "8ms", icon: "◆" },
  { name: "Execution Engine", status: "active", latency: "23ms", icon: "▣" },
  { name: "Learning Agent", status: "idle", latency: "—", icon: "◎" },
];

// ── Mini Candlestick Chart Component ────────────────────────────
const CandlestickChart = ({ data, width = 600, height = 280, label }) => {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !data.length) return;
    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);

    // Clear
    ctx.fillStyle = "#0a0e17";
    ctx.fillRect(0, 0, width, height);

    const padding = { top: 20, right: 60, bottom: 30, left: 12 };
    const chartW = width - padding.left - padding.right;
    const chartH = height - padding.top - padding.bottom;

    const allPrices = data.flatMap((d) => [d.high, d.low]);
    const minP = Math.min(...allPrices);
    const maxP = Math.max(...allPrices);
    const range = maxP - minP || 1;

    const yScale = (price) => padding.top + chartH - ((price - minP) / range) * chartH;
    const candleW = Math.max(2, (chartW / data.length) * 0.65);
    const gap = chartW / data.length;

    // Grid lines
    ctx.strokeStyle = "#1a2035";
    ctx.lineWidth = 0.5;
    for (let i = 0; i <= 4; i++) {
      const y = padding.top + (chartH / 4) * i;
      ctx.beginPath();
      ctx.moveTo(padding.left, y);
      ctx.lineTo(width - padding.right, y);
      ctx.stroke();

      // Price labels
      const price = maxP - (range / 4) * i;
      ctx.fillStyle = "#4a5568";
      ctx.font = "10px 'JetBrains Mono', monospace";
      ctx.textAlign = "left";
      ctx.fillText(price.toFixed(1), width - padding.right + 6, y + 3);
    }

    // Volume bars (background)
    const maxVol = Math.max(...data.map((d) => d.volume));
    data.forEach((d, i) => {
      const x = padding.left + i * gap + gap / 2;
      const volH = (d.volume / maxVol) * chartH * 0.15;
      ctx.fillStyle = d.close >= d.open ? "rgba(16, 185, 129, 0.12)" : "rgba(239, 68, 68, 0.12)";
      ctx.fillRect(x - candleW / 2, padding.top + chartH - volH, candleW, volH);
    });

    // Candles
    data.forEach((d, i) => {
      const x = padding.left + i * gap + gap / 2;
      const bullish = d.close >= d.open;
      const color = bullish ? "#10b981" : "#ef4444";

      // Wick
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, yScale(d.high));
      ctx.lineTo(x, yScale(d.low));
      ctx.stroke();

      // Body
      const bodyTop = yScale(Math.max(d.open, d.close));
      const bodyBot = yScale(Math.min(d.open, d.close));
      const bodyH = Math.max(1, bodyBot - bodyTop);
      ctx.fillStyle = color;
      ctx.fillRect(x - candleW / 2, bodyTop, candleW, bodyH);
    });

    // Current price line
    const lastPrice = data[data.length - 1].close;
    const lastY = yScale(lastPrice);
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = "#f59e0b";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padding.left, lastY);
    ctx.lineTo(width - padding.right, lastY);
    ctx.stroke();
    ctx.setLineDash([]);

    // Price tag
    ctx.fillStyle = "#f59e0b";
    ctx.fillRect(width - padding.right + 1, lastY - 8, 55, 16);
    ctx.fillStyle = "#0a0e17";
    ctx.font = "bold 9px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    ctx.fillText(lastPrice.toFixed(2), width - padding.right + 28, lastY + 3);
  }, [data, width, height]);

  return (
    <div style={{ position: "relative" }}>
      <canvas ref={canvasRef} style={{ width, height, borderRadius: 4 }} />
    </div>
  );
};

// ── Sparkline Component ─────────────────────────────────────────
const Sparkline = ({ data, width = 60, height = 20, color = "#10b981" }) => {
  const points = data.map((v, i) => `${(i / (data.length - 1)) * width},${height - ((v - Math.min(...data)) / (Math.max(...data) - Math.min(...data) || 1)) * height}`).join(" ");
  return (
    <svg width={width} height={height} style={{ display: "block" }}>
      <polyline points={points} fill="none" stroke={color} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
};

// ── Equity Curve Component ──────────────────────────────────────
const EquityCurve = ({ width = 280, height = 80 }) => {
  const data = [100, 102, 101, 104, 103, 107, 106, 109, 108, 112, 111, 114, 116, 115, 118, 120, 119, 122, 124, 123, 126, 128, 127, 130, 132];
  const min = Math.min(...data);
  const max = Math.max(...data);
  const range = max - min || 1;
  const points = data.map((v, i) => `${(i / (data.length - 1)) * width},${height - 4 - ((v - min) / range) * (height - 8)}`).join(" ");
  const gradientPoints = `0,${height} ${points} ${width},${height}`;

  return (
    <svg width={width} height={height} style={{ display: "block" }}>
      <defs>
        <linearGradient id="eqGrad" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="#10b981" stopOpacity="0.3" />
          <stop offset="100%" stopColor="#10b981" stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <polygon points={gradientPoints} fill="url(#eqGrad)" />
      <polyline points={points} fill="none" stroke="#10b981" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
};

// ── Main Dashboard ──────────────────────────────────────────────
export default function PolyScalperDashboard() {
  const [botState, setBotState] = useState("stopped"); // stopped | starting | running | stopping
  const [activeView, setActiveView] = useState("command"); // command | polymarket | charts
  const [selectedTimeframe, setSelectedTimeframe] = useState("1m");
  const [selectedAsset, setSelectedAsset] = useState("BTC");
  const [dockerStatus, setDockerStatus] = useState("stopped");
  const [showConfirm, setShowConfirm] = useState(false);
  const [logs, setLogs] = useState([
    { time: "14:45:02", level: "info", msg: "System initialized. Awaiting start command." },
  ]);
  const [tick, setTick] = useState(0);

  // Simulate ticking clock
  useEffect(() => {
    const interval = setInterval(() => setTick((t) => t + 1), 1000);
    return () => clearInterval(interval);
  }, []);

  const currentTime = new Date().toLocaleTimeString("en-GB", { hour12: false });

  const btcData = generateCandlestickData(60, 97850, 120);
  const ethData = generateCandlestickData(60, 2740, 25);
  const chartData = selectedAsset === "BTC" ? btcData : ethData;

  // Bot control
  const handleBotToggle = () => {
    if (botState === "stopped") {
      setShowConfirm(true);
    } else if (botState === "running") {
      setBotState("stopping");
      setLogs((l) => [...l, { time: currentTime, level: "warn", msg: "Graceful shutdown initiated..." }]);
      setTimeout(() => {
        setBotState("stopped");
        setDockerStatus("stopped");
        setLogs((l) => [...l, { time: currentTime, level: "info", msg: "All agents stopped. Docker containers down." }]);
      }, 2000);
    }
  };

  const confirmStart = () => {
    setShowConfirm(false);
    setBotState("starting");
    setLogs((l) => [...l, { time: currentTime, level: "info", msg: "Starting Docker containers..." }]);

    setTimeout(() => {
      setDockerStatus("running");
      setLogs((l) => [...l, { time: currentTime, level: "info", msg: "Docker: redis, api, agents — all healthy ✓" }]);
    }, 1200);

    setTimeout(() => {
      setLogs((l) => [...l, { time: currentTime, level: "info", msg: "Initializing agent swarm via pipeline..." }]);
    }, 2000);

    setTimeout(() => {
      setLogs((l) => [
        ...l,
        { time: currentTime, level: "info", msg: "Data Ingestion Agent: connected to feeds" },
        { time: currentTime, level: "info", msg: "Technical Analysis Agent: models loaded" },
        { time: currentTime, level: "info", msg: "Risk Manager: limits set (0.3% per trade, 3% daily)" },
        { time: currentTime, level: "info", msg: "Execution Engine: Polymarket API connected" },
      ]);
      setBotState("running");
    }, 3500);
  };

  const statusColor = {
    stopped: "#6b7280",
    starting: "#f59e0b",
    running: "#10b981",
    stopping: "#f59e0b",
  };

  // ── Styles ──────────────────────────────────────────────────
  const s = {
    root: {
      fontFamily: "'JetBrains Mono', 'Fira Code', 'SF Mono', monospace",
      background: "#060a13",
      color: "#c9d1d9",
      minHeight: "100vh",
      fontSize: 12,
      lineHeight: 1.5,
      overflow: "hidden",
    },
    topBar: {
      display: "flex",
      alignItems: "center",
      justifyContent: "space-between",
      padding: "8px 16px",
      background: "#0d1117",
      borderBottom: "1px solid #1b2332",
      height: 42,
    },
    logo: {
      display: "flex",
      alignItems: "center",
      gap: 10,
    },
    logoIcon: {
      width: 26,
      height: 26,
      background: "linear-gradient(135deg, #10b981 0%, #059669 100%)",
      borderRadius: 6,
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      fontSize: 14,
      fontWeight: 900,
      color: "#060a13",
      letterSpacing: -1,
    },
    logoText: {
      fontSize: 14,
      fontWeight: 700,
      color: "#e6edf3",
      letterSpacing: 1.5,
    },
    logoSub: {
      fontSize: 9,
      color: "#4a5568",
      letterSpacing: 2,
      textTransform: "uppercase",
      marginLeft: 8,
    },
    navTabs: {
      display: "flex",
      gap: 2,
      background: "#161b22",
      borderRadius: 6,
      padding: 2,
    },
    navTab: (active) => ({
      padding: "6px 16px",
      borderRadius: 4,
      border: "none",
      cursor: "pointer",
      fontSize: 11,
      fontWeight: 600,
      fontFamily: "inherit",
      letterSpacing: 0.5,
      background: active ? "#1f2937" : "transparent",
      color: active ? "#e6edf3" : "#6b7280",
      transition: "all 0.15s ease",
    }),
    topRight: {
      display: "flex",
      alignItems: "center",
      gap: 16,
    },
    clock: {
      fontSize: 13,
      color: "#6b7280",
      fontVariantNumeric: "tabular-nums",
    },
    statusPill: (state) => ({
      display: "flex",
      alignItems: "center",
      gap: 6,
      padding: "4px 12px",
      borderRadius: 20,
      background: `${statusColor[state]}15`,
      border: `1px solid ${statusColor[state]}40`,
      fontSize: 10,
      fontWeight: 600,
      color: statusColor[state],
      textTransform: "uppercase",
      letterSpacing: 1,
    }),
    statusDot: (state) => ({
      width: 6,
      height: 6,
      borderRadius: "50%",
      background: statusColor[state],
      boxShadow: state === "running" ? `0 0 8px ${statusColor[state]}80` : "none",
      animation: state === "running" || state === "starting" ? "pulse 2s infinite" : "none",
    }),
    mainGrid: {
      display: "grid",
      gridTemplateColumns: "1fr",
      height: "calc(100vh - 42px)",
      overflow: "hidden",
    },
    panel: {
      background: "#0d1117",
      border: "1px solid #1b2332",
      borderRadius: 6,
      overflow: "hidden",
    },
    panelHeader: {
      display: "flex",
      alignItems: "center",
      justifyContent: "space-between",
      padding: "8px 12px",
      borderBottom: "1px solid #1b2332",
      background: "#0f1520",
    },
    panelTitle: {
      fontSize: 10,
      fontWeight: 700,
      color: "#6b7280",
      textTransform: "uppercase",
      letterSpacing: 1.5,
    },
    panelBody: {
      padding: 12,
      overflowY: "auto",
    },
  };

  // ── Command Center View ─────────────────────────────────────
  const CommandView = () => (
    <div style={{ display: "grid", gridTemplateColumns: "320px 1fr 300px", gap: 1, height: "100%", background: "#1b2332" }}>
      {/* LEFT: Bot Control + Agents */}
      <div style={{ display: "flex", flexDirection: "column", gap: 1, background: "#1b2332" }}>
        {/* Master Control */}
        <div style={{ ...s.panel, borderRadius: 0, border: "none" }}>
          <div style={s.panelHeader}>
            <span style={s.panelTitle}>Master Control</span>
            <span style={{ fontSize: 9, color: "#4a5568" }}>DOCKER: {dockerStatus.toUpperCase()}</span>
          </div>
          <div style={{ padding: 16, display: "flex", flexDirection: "column", alignItems: "center", gap: 16 }}>
            {/* Big Power Button */}
            <button
              onClick={handleBotToggle}
              disabled={botState === "starting" || botState === "stopping"}
              style={{
                width: 120,
                height: 120,
                borderRadius: "50%",
                border: `3px solid ${statusColor[botState]}`,
                background: botState === "running"
                  ? "radial-gradient(circle, #10b98120 0%, #0d111700 70%)"
                  : botState === "starting" || botState === "stopping"
                  ? "radial-gradient(circle, #f59e0b10 0%, #0d111700 70%)"
                  : "radial-gradient(circle, #1f293720 0%, #0d111700 70%)",
                cursor: botState === "starting" || botState === "stopping" ? "wait" : "pointer",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
                gap: 4,
                transition: "all 0.3s ease",
                boxShadow: botState === "running" ? `0 0 40px ${statusColor[botState]}20` : "none",
              }}
            >
              <span style={{ fontSize: 28, color: statusColor[botState] }}>
                {botState === "running" ? "⏸" : botState === "starting" ? "⟳" : botState === "stopping" ? "⟳" : "▶"}
              </span>
              <span style={{ fontSize: 9, fontWeight: 700, color: statusColor[botState], letterSpacing: 1, fontFamily: "inherit", textTransform: "uppercase" }}>
                {botState === "running" ? "STOP" : botState === "starting" ? "STARTING" : botState === "stopping" ? "STOPPING" : "START"}
              </span>
            </button>

            {/* Quick Stats */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, width: "100%" }}>
              {[
                { label: "Win Rate", value: "62.5%", color: "#10b981" },
                { label: "Today P&L", value: "+$14.14", color: "#10b981" },
                { label: "Trades", value: "8", color: "#c9d1d9" },
                { label: "Drawdown", value: "-1.2%", color: "#f59e0b" },
              ].map((stat) => (
                <div key={stat.label} style={{ background: "#161b22", borderRadius: 4, padding: "8px 10px", textAlign: "center" }}>
                  <div style={{ fontSize: 9, color: "#4a5568", marginBottom: 2, textTransform: "uppercase", letterSpacing: 0.5 }}>{stat.label}</div>
                  <div style={{ fontSize: 16, fontWeight: 700, color: stat.color }}>{stat.value}</div>
                </div>
              ))}
            </div>

            {/* Equity Curve */}
            <div style={{ width: "100%" }}>
              <div style={{ fontSize: 9, color: "#4a5568", marginBottom: 4, textTransform: "uppercase", letterSpacing: 0.5 }}>Equity Curve (24h)</div>
              <EquityCurve width={288} height={60} />
            </div>
          </div>
        </div>

        {/* Agent Status */}
        <div style={{ ...s.panel, borderRadius: 0, border: "none", flex: 1 }}>
          <div style={s.panelHeader}>
            <span style={s.panelTitle}>Agent Swarm</span>
            <span style={{ fontSize: 9, color: botState === "running" ? "#10b981" : "#6b7280" }}>
              {botState === "running" ? "5/5 ONLINE" : "0/5 ONLINE"}
            </span>
          </div>
          <div style={{ padding: 8 }}>
            {agentStatuses.map((agent) => (
              <div
                key={agent.name}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "8px 8px",
                  borderBottom: "1px solid #1b233240",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ color: botState === "running" ? (agent.status === "active" ? "#10b981" : "#f59e0b") : "#374151", fontSize: 12 }}>
                    {agent.icon}
                  </span>
                  <span style={{ fontSize: 11, color: botState === "running" ? "#c9d1d9" : "#4a5568" }}>{agent.name}</span>
                </div>
                <span style={{ fontSize: 10, color: botState === "running" ? "#4a5568" : "#2d3748", fontVariantNumeric: "tabular-nums" }}>
                  {botState === "running" ? agent.latency : "—"}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* CENTER: Live Chart + Trade Log */}
      <div style={{ display: "flex", flexDirection: "column", gap: 1, background: "#1b2332" }}>
        {/* Chart */}
        <div style={{ ...s.panel, borderRadius: 0, border: "none", flex: 1.2 }}>
          <div style={s.panelHeader}>
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <span style={s.panelTitle}>BTC/USD</span>
              <div style={{ display: "flex", gap: 2 }}>
                {["1m", "5m"].map((tf) => (
                  <button
                    key={tf}
                    onClick={() => setSelectedTimeframe(tf)}
                    style={{
                      padding: "2px 8px",
                      borderRadius: 3,
                      border: "none",
                      cursor: "pointer",
                      fontSize: 10,
                      fontFamily: "inherit",
                      fontWeight: 600,
                      background: selectedTimeframe === tf ? "#1f6feb30" : "transparent",
                      color: selectedTimeframe === tf ? "#58a6ff" : "#4a5568",
                    }}
                  >
                    {tf}
                  </button>
                ))}
              </div>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <span style={{ fontSize: 15, fontWeight: 700, color: "#e6edf3" }}>
                ${btcData[btcData.length - 1]?.close.toLocaleString()}
              </span>
              <span style={{ fontSize: 10, color: "#10b981" }}>+0.34%</span>
            </div>
          </div>
          <div style={{ padding: "8px 4px", background: "#0a0e17" }}>
            <CandlestickChart data={btcData} width={680} height={240} label="BTC/USD" />
          </div>
        </div>

        {/* Trade Log */}
        <div style={{ ...s.panel, borderRadius: 0, border: "none", flex: 0.8 }}>
          <div style={s.panelHeader}>
            <span style={s.panelTitle}>Trade Log</span>
            <span style={{ fontSize: 9, color: "#4a5568" }}>{tradeHistory.length} TRADES TODAY</span>
          </div>
          <div style={{ overflowY: "auto", maxHeight: 220 }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11 }}>
              <thead>
                <tr style={{ borderBottom: "1px solid #1b2332" }}>
                  {["Time", "Market", "Side", "Entry", "Exit", "P&L"].map((h) => (
                    <th key={h} style={{ padding: "6px 8px", textAlign: "left", fontSize: 9, color: "#4a5568", fontWeight: 600, textTransform: "uppercase", letterSpacing: 0.5 }}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {tradeHistory.map((trade) => (
                  <tr key={trade.id} style={{ borderBottom: "1px solid #1b233230" }}>
                    <td style={{ padding: "5px 8px", color: "#6b7280", fontVariantNumeric: "tabular-nums" }}>{trade.time}</td>
                    <td style={{ padding: "5px 8px", color: "#c9d1d9" }}>{trade.market}</td>
                    <td style={{ padding: "5px 8px" }}>
                      <span style={{
                        padding: "1px 6px",
                        borderRadius: 3,
                        fontSize: 9,
                        fontWeight: 700,
                        background: trade.side === "YES" ? "#10b98115" : "#ef444415",
                        color: trade.side === "YES" ? "#10b981" : "#ef4444",
                      }}>
                        {trade.side}
                      </span>
                    </td>
                    <td style={{ padding: "5px 8px", fontVariantNumeric: "tabular-nums" }}>{trade.entry.toFixed(2)}</td>
                    <td style={{ padding: "5px 8px", fontVariantNumeric: "tabular-nums" }}>{trade.exit.toFixed(2)}</td>
                    <td style={{
                      padding: "5px 8px",
                      fontWeight: 600,
                      fontVariantNumeric: "tabular-nums",
                      color: trade.pnl >= 0 ? "#10b981" : "#ef4444",
                    }}>
                      {trade.pnl >= 0 ? "+" : ""}{trade.pnl.toFixed(2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* RIGHT: System Log */}
      <div style={{ ...s.panel, borderRadius: 0, border: "none", display: "flex", flexDirection: "column" }}>
        <div style={s.panelHeader}>
          <span style={s.panelTitle}>System Log</span>
          <span style={{ fontSize: 9, color: "#4a5568" }}>LIVE</span>
        </div>
        <div style={{ flex: 1, overflowY: "auto", padding: 8, background: "#080c14" }}>
          {logs.map((log, i) => (
            <div key={i} style={{ display: "flex", gap: 6, padding: "3px 0", fontSize: 10, lineHeight: 1.4 }}>
              <span style={{ color: "#374151", flexShrink: 0, fontVariantNumeric: "tabular-nums" }}>{log.time}</span>
              <span style={{
                color: log.level === "warn" ? "#f59e0b" : log.level === "error" ? "#ef4444" : "#4a5568",
                flexShrink: 0,
                fontWeight: 600,
              }}>
                [{log.level.toUpperCase()}]
              </span>
              <span style={{ color: "#8b949e", wordBreak: "break-word" }}>{log.msg}</span>
            </div>
          ))}
        </div>

        {/* Risk Limits */}
        <div style={{ borderTop: "1px solid #1b2332", padding: 10 }}>
          <div style={{ fontSize: 9, color: "#4a5568", textTransform: "uppercase", letterSpacing: 1, marginBottom: 8, fontWeight: 700 }}>Risk Limits</div>
          {[
            { label: "Per Trade", value: "0.3%", used: 0.3, max: 0.5 },
            { label: "Daily Loss", value: "1.2%", used: 1.2, max: 3.0 },
            { label: "Open Positions", value: "1", used: 1, max: 3 },
          ].map((limit) => (
            <div key={limit.label} style={{ marginBottom: 6 }}>
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10, marginBottom: 2 }}>
                <span style={{ color: "#6b7280" }}>{limit.label}</span>
                <span style={{ color: "#c9d1d9" }}>{limit.value} / {limit.max}{typeof limit.max === "number" && limit.max < 1 ? "%" : limit.max >= 1 && limit.label.includes("Loss") ? "%" : ""}</span>
              </div>
              <div style={{ height: 3, background: "#1b2332", borderRadius: 2 }}>
                <div style={{
                  height: "100%",
                  width: `${(limit.used / limit.max) * 100}%`,
                  background: (limit.used / limit.max) > 0.8 ? "#ef4444" : (limit.used / limit.max) > 0.5 ? "#f59e0b" : "#10b981",
                  borderRadius: 2,
                  transition: "width 0.3s ease",
                }} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );

  // ── Polymarket View ─────────────────────────────────────────
  const PolymarketView = () => (
    <div style={{ display: "grid", gridTemplateColumns: "1fr 360px", gap: 1, height: "100%", background: "#1b2332" }}>
      {/* Markets Table */}
      <div style={{ ...s.panel, borderRadius: 0, border: "none" }}>
        <div style={s.panelHeader}>
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <span style={s.panelTitle}>Polymarket — Active Binary Markets</span>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            {["All", "BTC", "ETH"].map((f) => (
              <button key={f} style={{ padding: "2px 10px", borderRadius: 3, border: "none", cursor: "pointer", fontSize: 10, fontFamily: "inherit", fontWeight: 600, background: f === "All" ? "#1f6feb30" : "transparent", color: f === "All" ? "#58a6ff" : "#4a5568" }}>
                {f}
              </button>
            ))}
          </div>
        </div>
        <div style={{ overflowY: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid #1b2332" }}>
                {["Market", "YES", "NO", "Δ", "Volume", "Expiry", ""].map((h) => (
                  <th key={h} style={{ padding: "8px 12px", textAlign: h === "Market" ? "left" : "center", fontSize: 9, color: "#4a5568", fontWeight: 600, textTransform: "uppercase", letterSpacing: 0.5 }}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {polymarketData.map((m) => (
                <tr key={m.id} style={{ borderBottom: "1px solid #1b233230", cursor: "pointer" }}
                  onMouseEnter={(e) => e.currentTarget.style.background = "#161b22"}
                  onMouseLeave={(e) => e.currentTarget.style.background = "transparent"}
                >
                  <td style={{ padding: "10px 12px", fontSize: 12, color: "#e6edf3", maxWidth: 280 }}>{m.market}</td>
                  <td style={{ padding: "10px 12px", textAlign: "center" }}>
                    <span style={{
                      display: "inline-block",
                      padding: "3px 12px",
                      borderRadius: 4,
                      background: "#10b98118",
                      color: "#10b981",
                      fontWeight: 700,
                      fontSize: 13,
                      minWidth: 50,
                      fontVariantNumeric: "tabular-nums",
                    }}>
                      {(m.yes * 100).toFixed(0)}¢
                    </span>
                  </td>
                  <td style={{ padding: "10px 12px", textAlign: "center" }}>
                    <span style={{
                      display: "inline-block",
                      padding: "3px 12px",
                      borderRadius: 4,
                      background: "#ef444418",
                      color: "#ef4444",
                      fontWeight: 700,
                      fontSize: 13,
                      minWidth: 50,
                      fontVariantNumeric: "tabular-nums",
                    }}>
                      {(m.no * 100).toFixed(0)}¢
                    </span>
                  </td>
                  <td style={{ padding: "10px 12px", textAlign: "center", fontSize: 11, fontWeight: 600, color: m.change >= 0 ? "#10b981" : "#ef4444" }}>
                    {m.change >= 0 ? "+" : ""}{(m.change * 100).toFixed(0)}¢
                  </td>
                  <td style={{ padding: "10px 12px", textAlign: "center", fontSize: 11, color: "#6b7280" }}>{m.volume}</td>
                  <td style={{ padding: "10px 12px", textAlign: "center" }}>
                    <span style={{
                      padding: "2px 8px",
                      borderRadius: 3,
                      background: "#f59e0b15",
                      color: "#f59e0b",
                      fontSize: 10,
                      fontWeight: 600,
                    }}>
                      {m.expiry}
                    </span>
                  </td>
                  <td style={{ padding: "10px 12px", textAlign: "center" }}>
                    <Sparkline
                      data={Array.from({ length: 12 }, () => m.yes + (Math.random() - 0.5) * 0.1)}
                      color={m.trend === "up" ? "#10b981" : m.trend === "down" ? "#ef4444" : "#6b7280"}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Market Detail / Bot Signal */}
      <div style={{ display: "flex", flexDirection: "column", gap: 1, background: "#1b2332" }}>
        <div style={{ ...s.panel, borderRadius: 0, border: "none" }}>
          <div style={s.panelHeader}>
            <span style={s.panelTitle}>Bot Signal Analysis</span>
          </div>
          <div style={{ padding: 16 }}>
            <div style={{ textAlign: "center", marginBottom: 16 }}>
              <div style={{ fontSize: 9, color: "#4a5568", textTransform: "uppercase", letterSpacing: 1, marginBottom: 4 }}>Current Signal</div>
              <div style={{ fontSize: 28, fontWeight: 700, color: botState === "running" ? "#10b981" : "#374151" }}>
                {botState === "running" ? "BUY YES" : "—"}
              </div>
              <div style={{ fontSize: 11, color: "#6b7280", marginTop: 4 }}>
                {botState === "running" ? "BTC > $98,000 at 15:00 UTC" : "Bot offline"}
              </div>
            </div>

            {botState === "running" && (
              <>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 16 }}>
                  {[
                    { label: "Confidence", value: "72%", color: "#10b981" },
                    { label: "Position Size", value: "$2.85", color: "#c9d1d9" },
                    { label: "Entry Price", value: "62¢", color: "#c9d1d9" },
                    { label: "Expected Edge", value: "+3.2%", color: "#10b981" },
                  ].map((item) => (
                    <div key={item.label} style={{ background: "#161b22", borderRadius: 4, padding: "8px 10px" }}>
                      <div style={{ fontSize: 9, color: "#4a5568", textTransform: "uppercase", letterSpacing: 0.5, marginBottom: 2 }}>{item.label}</div>
                      <div style={{ fontSize: 14, fontWeight: 700, color: item.color }}>{item.value}</div>
                    </div>
                  ))}
                </div>

                {/* Agent Reasoning */}
                <div style={{ fontSize: 9, color: "#4a5568", textTransform: "uppercase", letterSpacing: 1, marginBottom: 6, fontWeight: 700 }}>Agent Reasoning</div>
                <div style={{ background: "#080c14", borderRadius: 4, padding: 10, fontSize: 10, lineHeight: 1.6, color: "#8b949e" }}>
                  <div style={{ marginBottom: 4 }}><span style={{ color: "#10b981" }}>◈ TA:</span> RSI(14) = 58, MACD bullish cross, price above VWAP</div>
                  <div style={{ marginBottom: 4 }}><span style={{ color: "#58a6ff" }}>◉ Data:</span> Volume spike +23% vs 20-period avg, bid depth strong</div>
                  <div style={{ marginBottom: 4 }}><span style={{ color: "#f59e0b" }}>◆ Risk:</span> Within limits. Correlated exposure: 0.4% total</div>
                  <div><span style={{ color: "#c9d1d9" }}>▣ Exec:</span> Target entry 62¢, limit order placed</div>
                </div>
              </>
            )}
          </div>
        </div>

        {/* Quick Performance */}
        <div style={{ ...s.panel, borderRadius: 0, border: "none", flex: 1 }}>
          <div style={s.panelHeader}>
            <span style={s.panelTitle}>Performance by Market</span>
          </div>
          <div style={{ padding: 12 }}>
            {[
              { market: "BTC Binaries", trades: 142, winRate: 54.2, pnl: +18.4 },
              { market: "ETH Binaries", trades: 89, winRate: 51.7, pnl: +6.2 },
            ].map((perf) => (
              <div key={perf.market} style={{ padding: "10px 0", borderBottom: "1px solid #1b233240" }}>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                  <span style={{ fontSize: 11, color: "#e6edf3" }}>{perf.market}</span>
                  <span style={{ fontSize: 11, fontWeight: 700, color: perf.pnl >= 0 ? "#10b981" : "#ef4444" }}>
                    {perf.pnl >= 0 ? "+" : ""}${perf.pnl.toFixed(1)}
                  </span>
                </div>
                <div style={{ display: "flex", gap: 16, fontSize: 10, color: "#6b7280" }}>
                  <span>{perf.trades} trades</span>
                  <span>Win: {perf.winRate}%</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );

  // ── Charts View ─────────────────────────────────────────────
  const ChartsView = () => (
    <div style={{ display: "grid", gridTemplateRows: "1fr 1fr", gap: 1, height: "100%", background: "#1b2332" }}>
      {/* Top: Selectable Chart */}
      <div style={{ ...s.panel, borderRadius: 0, border: "none" }}>
        <div style={s.panelHeader}>
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <div style={{ display: "flex", gap: 2 }}>
              {["BTC", "ETH"].map((a) => (
                <button
                  key={a}
                  onClick={() => setSelectedAsset(a)}
                  style={{
                    padding: "3px 12px",
                    borderRadius: 4,
                    border: "none",
                    cursor: "pointer",
                    fontSize: 11,
                    fontFamily: "inherit",
                    fontWeight: 700,
                    background: selectedAsset === a ? (a === "BTC" ? "#f59e0b20" : "#627eea20") : "transparent",
                    color: selectedAsset === a ? (a === "BTC" ? "#f59e0b" : "#627eea") : "#4a5568",
                  }}
                >
                  {a}/USD
                </button>
              ))}
            </div>
            <div style={{ display: "flex", gap: 2 }}>
              {["1m", "5m"].map((tf) => (
                <button
                  key={tf}
                  onClick={() => setSelectedTimeframe(tf)}
                  style={{
                    padding: "2px 8px",
                    borderRadius: 3,
                    border: "none",
                    cursor: "pointer",
                    fontSize: 10,
                    fontFamily: "inherit",
                    fontWeight: 600,
                    background: selectedTimeframe === tf ? "#1f6feb30" : "transparent",
                    color: selectedTimeframe === tf ? "#58a6ff" : "#4a5568",
                  }}
                >
                  {tf}
                </button>
              ))}
            </div>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span style={{ fontSize: 18, fontWeight: 700, color: "#e6edf3" }}>
              ${chartData[chartData.length - 1]?.close.toLocaleString()}
            </span>
            <span style={{ fontSize: 11, color: "#10b981" }}>▲ 0.34%</span>
          </div>
        </div>
        <div style={{ padding: "8px 4px", background: "#0a0e17", display: "flex", justifyContent: "center" }}>
          <CandlestickChart data={chartData} width={900} height={280} />
        </div>
      </div>

      {/* Bottom: Side by side BTC + ETH overview */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 1, background: "#1b2332" }}>
        {[
          { asset: "BTC", data: btcData, color: "#f59e0b" },
          { asset: "ETH", data: ethData, color: "#627eea" },
        ].map(({ asset, data, color }) => (
          <div key={asset} style={{ ...s.panel, borderRadius: 0, border: "none" }}>
            <div style={s.panelHeader}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <div style={{ width: 8, height: 8, borderRadius: "50%", background: color }} />
                <span style={s.panelTitle}>{asset}/USD — {selectedTimeframe}</span>
              </div>
              <span style={{ fontSize: 13, fontWeight: 700, color: "#e6edf3" }}>
                ${data[data.length - 1]?.close.toLocaleString()}
              </span>
            </div>
            <div style={{ padding: "4px 2px", background: "#0a0e17" }}>
              <CandlestickChart data={data} width={440} height={200} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );

  // ── Confirmation Modal ──────────────────────────────────────
  const ConfirmModal = () => (
    <div style={{
      position: "fixed",
      top: 0, left: 0, right: 0, bottom: 0,
      background: "rgba(0,0,0,0.7)",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      zIndex: 1000,
      backdropFilter: "blur(4px)",
    }}>
      <div style={{
        background: "#161b22",
        border: "1px solid #1b2332",
        borderRadius: 8,
        padding: 24,
        width: 380,
        textAlign: "center",
      }}>
        <div style={{ fontSize: 32, marginBottom: 12 }}>⚡</div>
        <div style={{ fontSize: 14, fontWeight: 700, color: "#e6edf3", marginBottom: 8 }}>Start PolyScalper AI?</div>
        <div style={{ fontSize: 11, color: "#6b7280", marginBottom: 20, lineHeight: 1.6 }}>
          This will spin up Docker containers (Redis, API, Agent Swarm) and begin autonomous trading on Polymarket binary markets.
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4, marginBottom: 16, textAlign: "left" }}>
          {[
            { label: "Mode", value: "Paper Trading" },
            { label: "Max Position", value: "0.3% / trade" },
            { label: "Daily Limit", value: "3% max loss" },
            { label: "Markets", value: "BTC, ETH binaries" },
          ].map((item) => (
            <div key={item.label} style={{ background: "#0d1117", borderRadius: 4, padding: "6px 8px" }}>
              <div style={{ fontSize: 8, color: "#4a5568", textTransform: "uppercase", letterSpacing: 0.5 }}>{item.label}</div>
              <div style={{ fontSize: 11, color: "#c9d1d9", fontWeight: 600 }}>{item.value}</div>
            </div>
          ))}
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            onClick={() => setShowConfirm(false)}
            style={{
              flex: 1, padding: "10px 0", borderRadius: 6,
              border: "1px solid #374151", background: "transparent",
              color: "#6b7280", fontSize: 12, fontWeight: 600,
              cursor: "pointer", fontFamily: "inherit",
            }}
          >
            Cancel
          </button>
          <button
            onClick={confirmStart}
            style={{
              flex: 1, padding: "10px 0", borderRadius: 6,
              border: "none", background: "linear-gradient(135deg, #10b981 0%, #059669 100%)",
              color: "#060a13", fontSize: 12, fontWeight: 700,
              cursor: "pointer", fontFamily: "inherit",
              boxShadow: "0 4px 12px #10b98130",
            }}
          >
            Launch Bot
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div style={s.root}>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600;700;800&display=swap');
        @keyframes pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.4; }
        }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        ::-webkit-scrollbar { width: 4px; }
        ::-webkit-scrollbar-track { background: #0d1117; }
        ::-webkit-scrollbar-thumb { background: #1b2332; border-radius: 2px; }
        ::-webkit-scrollbar-thumb:hover { background: #2d3748; }
        button:hover { filter: brightness(1.15); }
        button:active { transform: scale(0.98); }
      `}</style>

      {/* Top Bar */}
      <div style={s.topBar}>
        <div style={s.logo}>
          <div style={s.logoIcon}>PS</div>
          <span style={s.logoText}>POLYSCALPER</span>
          <span style={s.logoSub}>AI Trading System</span>
        </div>

        <div style={s.navTabs}>
          {[
            { id: "command", label: "⌘ Command Center" },
            { id: "polymarket", label: "◎ Polymarket" },
            { id: "charts", label: "◫ Charts" },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveView(tab.id)}
              style={s.navTab(activeView === tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div style={s.topRight}>
          <div style={s.statusPill(botState)}>
            <div style={s.statusDot(botState)} />
            {botState}
          </div>
          <span style={s.clock}>{currentTime}</span>
        </div>
      </div>

      {/* Main Content */}
      <div style={s.mainGrid}>
        {activeView === "command" && <CommandView />}
        {activeView === "polymarket" && <PolymarketView />}
        {activeView === "charts" && <ChartsView />}
      </div>

      {/* Confirmation Modal */}
      {showConfirm && <ConfirmModal />}
    </div>
  );
}
