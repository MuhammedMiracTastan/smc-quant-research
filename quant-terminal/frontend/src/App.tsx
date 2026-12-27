// Tarih / Saat: 2026-12-17 23:28 (+03:00)
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  createStreamWebSocket,
  fetchHealth,
  fetchJournal,
  fetchPaperState,
  fetchRiskState,
  fetchSnapshot,
  managePaperOrder,
  placePaperOrder,
  resetPaperAccount,
  syncM1Cache,
  updatePaperSettings,
  updateRiskConfig,
} from "./api";
import { ChartPane } from "./components/ChartPane";
import { PaperTradePanel } from "./components/PaperTradePanel";
import { RiskJournalDrawer } from "./components/RiskJournalDrawer";
import { TopBar } from "./components/TopBar";
import type {
  DataMode,
  HealthResponse,
  JournalEntry,
  LayoutMode,
  PaperAccountState,
  ReplayStepMode,
  RiskState,
  SnapshotResponse,
  Timeframe,
  TradePlanSummary,
} from "./types";

const TF_SEC: Record<Timeframe, number> = {
  M3: 180,
  M5: 300,
  M15: 900,
  M30: 1800,
  H1: 3600,
  H4: 14400,
};

function _playSignalChime() {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(660, now);
    osc.frequency.setValueAtTime(880, now + 0.11);
    gain.gain.setValueAtTime(0.08, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.35);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.36);
  } catch {
    // ignore browser autoplay restriction until user interacts
  }
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

class TerminalErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, message: error?.message || String(error) };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          style={{
            padding: "24px",
            color: "#ff5252",
            background: "#131722",
            height: "100%",
            fontFamily: "Consolas, monospace",
          }}
        >
          <h3>Arayuz Hatasi</h3>
          <p style={{ marginTop: "8px", color: "#d1d4dc" }}>{this.state.message}</p>
        </div>
      );
    }
    return this.props.children;
  }
}

export const App: React.FC = () => {
  const [layout, setLayout] = useState<LayoutMode>("split");
  const [dataMode, setDataMode] = useState<DataMode>("replay");
  const [xauTf, setXauTf] = useState<Timeframe>("M15");
  const [nqTf, setNqTf] = useState<Timeframe>("M15");

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [syncingCache, setSyncingCache] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const [soundEnabled, setSoundEnabled] = useState(true);

  const [playing, setPlaying] = useState(false);
  const [replaySpeed, setReplaySpeed] = useState(2);
  const [stepMode, setStepMode] = useState<ReplayStepMode>("active_tf");
  const [scissorsMode, setScissorsMode] = useState(false);
  const [cursorTs, setCursorTs] = useState<number | null>(null);

  const [xauSnap, setXauSnap] = useState<SnapshotResponse | null>(null);
  const [nqSnap, setNqSnap] = useState<SnapshotResponse | null>(null);
  const [loadingXau, setLoadingXau] = useState(false);
  const [loadingNq, setLoadingNq] = useState(false);
  const [errXau, setErrXau] = useState<string | null>(null);
  const [errNq, setErrNq] = useState<string | null>(null);

  const [riskState, setRiskState] = useState<RiskState | null>(null);
  const [journal, setJournal] = useState<JournalEntry[]>([]);
  const [livePaper, setLivePaper] = useState<PaperAccountState | null>(null);
  const [replayPaper, setReplayPaper] = useState<PaperAccountState | null>(null);
  const [focusXauTs, setFocusXauTs] = useState<number | null>(null);
  const [focusNqTs, setFocusNqTs] = useState<number | null>(null);

  const seenLiveUidRef = useRef<Set<string>>(new Set());
  const wsXauRef = useRef<WebSocket | null>(null);
  const wsNqRef = useRef<WebSocket | null>(null);

  const showXau = layout === "split" || layout === "xau";
  const showNq = layout === "split" || layout === "nq";
  const activePaperAccount: "live" | "replay" = dataMode === "replay" ? "replay" : "live";
  const activePaperState = activePaperAccount === "live" ? livePaper : replayPaper;

  const refreshSideData = useCallback(async () => {
    try {
      const [r, j, lp, rp] = await Promise.all([
        fetchRiskState(),
        fetchJournal(undefined, 150),
        fetchPaperState("live"),
        fetchPaperState("replay"),
      ]);
      setRiskState(r);
      setJournal(j);
      setLivePaper(lp);
      setReplayPaper(rp);
    } catch {
      // ignore transient boot error
    }
  }, []);

  // Auto-detect best mode on initial boot via /api/health
  useEffect(() => {
    fetchHealth()
      .then((h) => {
        setHealth(h);
        if (h.ctrader_available) {
          setDataMode("ctrader");
        } else if (h.mt5_available) {
          setDataMode("mt5");
        }
      })
      .catch(() => {});
  }, []);

  const handleIncomingSnapshot = useCallback(
    (snap: SnapshotResponse) => {
      if (snap.symbol === "XAUUSD") {
        setXauSnap(snap);
        setErrXau(null);
      } else if (snap.symbol === "USTEC") {
        setNqSnap(snap);
        setErrNq(null);
      }
      if (snap.risk_state) {
        setRiskState(snap.risk_state);
      }
      if (dataMode !== "replay" && soundEnabled && snap.active_plan) {
        const uid = snap.active_plan.uid;
        if (!seenLiveUidRef.current.has(uid) && seenLiveUidRef.current.size > 0) {
          _playSignalChime();
        }
        seenLiveUidRef.current.add(uid);
      }
    },
    [dataMode, soundEnabled]
  );

  const loadSnapshots = useCallback(
    async (cts: number | null) => {
      const reqs: Promise<void>[] = [];
      const ctsParam = dataMode === "replay" ? cts : null;

      if (showXau) {
        setLoadingXau(true);
        reqs.push(
          fetchSnapshot({ symbol: "XAUUSD", tf: xauTf, mode: dataMode, cursor_ts: ctsParam, bars: 600 })
            .then((s) => {
              handleIncomingSnapshot(s);
              if (dataMode === "replay" && cts === null) {
                setCursorTs(s.cursor_ts);
              }
            })
            .catch((e) => setErrXau(e instanceof Error ? e.message : String(e)))
            .finally(() => setLoadingXau(false))
        );
      }
      if (showNq) {
        setLoadingNq(true);
        reqs.push(
          fetchSnapshot({ symbol: "USTEC", tf: nqTf, mode: dataMode, cursor_ts: ctsParam, bars: 600 })
            .then((s) => {
              handleIncomingSnapshot(s);
              if (dataMode === "replay" && cts === null && !showXau) {
                setCursorTs(s.cursor_ts);
              }
            })
            .catch((e) => setErrNq(e instanceof Error ? e.message : String(e)))
            .finally(() => setLoadingNq(false))
        );
      }
      await Promise.all(reqs);
      await refreshSideData();
    },
    [showXau, showNq, xauTf, nqTf, dataMode, handleIncomingSnapshot, refreshSideData]
  );

  // Reload whenever layout, timeframe, or mode changes
  useEffect(() => {
    setPlaying(false);
    setScissorsMode(false);
    void loadSnapshots(dataMode === "replay" ? cursorTs : null);
  }, [layout, xauTf, nqTf, dataMode]); // eslint-disable-line react-hooks/exhaustive-deps

  // Replay timer stepping synchronized cursor_ts across panes
  useEffect(() => {
    if (dataMode !== "replay" || !playing) return;
    const msMap: Record<number, number> = { 1: 950, 2: 500, 5: 250, 10: 140 };
    const intervalMs = msMap[replaySpeed] ?? 500;
    const primaryTf = showXau ? xauTf : nqTf;
    const stepSec = stepMode === "1m" ? 60 : TF_SEC[primaryTf];

    const id = window.setInterval(() => {
      setCursorTs((prev) => {
        const base = prev ?? xauSnap?.cursor_ts ?? nqSnap?.cursor_ts;
        if (!base) return prev;
        const maxTs = Math.max(xauSnap?.replay_max_ts ?? base, nqSnap?.replay_max_ts ?? base);
        const nxt = Math.min(maxTs, base + stepSec);
        if (nxt >= maxTs) setPlaying(false);
        void loadSnapshots(nxt);
        return nxt;
      });
    }, intervalMs);

    return () => window.clearInterval(id);
  }, [dataMode, playing, replaySpeed, stepMode, showXau, xauTf, nqTf, xauSnap, nqSnap, loadSnapshots]);

  // Live WebSocket push subscriptions (ctrader / mt5 only) with clean reconnect
  useEffect(() => {
    if (dataMode === "replay") {
      setWsConnected(false);
      return;
    }
    let closed = false;

    const connectWs = (sym: "XAUUSD" | "USTEC", tf: Timeframe, slot: "xau" | "nq") => {
      const ws = createStreamWebSocket(
        (snap) => {
          handleIncomingSnapshot(snap);
          void refreshSideData();
        },
        (conn) => setWsConnected(conn)
      );
      ws.onopen = () => {
        setWsConnected(true);
        ws.send(
          JSON.stringify({
            action: "subscribe",
            symbol: sym,
            tf,
            mode: dataMode,
            bars: 600,
          })
        );
      };
      ws.onclose = () => {
        if (!closed) {
          window.setTimeout(() => {
            if (!closed) {
              const retry = connectWs(sym, tf, slot);
              if (slot === "xau") wsXauRef.current = retry;
              else wsNqRef.current = retry;
            }
          }, 2500);
        }
      };
      return ws;
    };

    if (showXau) wsXauRef.current = connectWs("XAUUSD", xauTf, "xau");
    if (showNq) wsNqRef.current = connectWs("USTEC", nqTf, "nq");

    return () => {
      closed = true;
      wsXauRef.current?.close();
      wsNqRef.current?.close();
      wsXauRef.current = null;
      wsNqRef.current = null;
    };
  }, [dataMode, showXau, showNq, xauTf, nqTf]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSyncCache = async () => {
    setSyncingCache(true);
    try {
      await syncM1Cache("auto", 30);
      const h = await fetchHealth();
      setHealth(h);
      await loadSnapshots(cursorTs);
    } finally {
      setSyncingCache(false);
    }
  };

  const handleStepTs = (deltaSec: number) => {
    setPlaying(false);
    const cur = cursorTs ?? xauSnap?.cursor_ts ?? nqSnap?.cursor_ts;
    if (!cur) return;
    const nxt = cur + deltaSec;
    setCursorTs(nxt);
    void loadSnapshots(nxt);
  };

  const handleStepActiveTf = (dir: number) => {
    const primaryTf = showXau ? xauTf : nqTf;
    handleStepTs(dir * TF_SEC[primaryTf]);
  };

  const handleJumpTs = (ts: number) => {
    setPlaying(false);
    setScissorsMode(false);
    setCursorTs(ts);
    void loadSnapshots(ts);
  };

  const handleResetCursor = () => {
    setPlaying(false);
    setScissorsMode(false);
    setCursorTs(null);
    void loadSnapshots(null);
  };

  const handlePlaceSignalOrder = async (
    plan: TradePlanSummary,
    orderType: "limit" | "market",
    riskPct: number
  ) => {
    const snap = plan.symbol === "XAUUSD" ? xauSnap : nqSnap;
    const res = await placePaperOrder({
      account: activePaperAccount,
      symbol: plan.symbol,
      tf: snap?.tf ?? plan.tf,
      tier: plan.tier,
      direction: plan.direction,
      order_type: orderType,
      risk_pct: riskPct,
      entry: orderType === "limit" ? plan.entry : null,
      sl: plan.sl,
      tp1: plan.tp1,
      tp2: plan.tp2,
      cost_profile: activePaperState?.cost_profile,
      signal_uid: plan.uid,
      notes: plan.notes,
      current_ts: dataMode === "replay" ? (snap?.cursor_ts ?? cursorTs) : null,
    });
    if (activePaperAccount === "live") setLivePaper(res.state);
    else setReplayPaper(res.state);
  };

  const handlePlaceManualOrder = async (payload: {
    symbol: string;
    tf: string;
    direction: number;
    order_type: "market" | "limit";
    risk_pct: number;
    entry?: number | null;
    sl: number;
    tp2?: number | null;
  }) => {
    const snap = payload.symbol === "XAUUSD" ? xauSnap : nqSnap;
    const res = await placePaperOrder({
      account: activePaperAccount,
      symbol: payload.symbol,
      tf: payload.tf,
      tier: "MANUEL",
      direction: payload.direction,
      order_type: payload.order_type,
      risk_pct: payload.risk_pct,
      entry: payload.entry ?? null,
      sl: payload.sl,
      tp2: payload.tp2 ?? null,
      cost_profile: activePaperState?.cost_profile,
      current_ts: dataMode === "replay" ? (snap?.cursor_ts ?? cursorTs) : null,
    });
    if (activePaperAccount === "live") setLivePaper(res.state);
    else setReplayPaper(res.state);
  };

  const handleManagePaperOrder = async (
    orderId: number,
    action: "move_be" | "lock_15r" | "close_half" | "close_all" | "cancel",
    sym: string
  ) => {
    const snap = sym === "XAUUSD" ? xauSnap : nqSnap;
    const res = await managePaperOrder(
      orderId,
      action,
      snap?.last_price ?? null,
      dataMode === "replay" ? (snap?.cursor_ts ?? cursorTs) : null
    );
    if (activePaperAccount === "live") setLivePaper(res.state);
    else setReplayPaper(res.state);
  };

  const handleResetPaper = async () => {
    const st = await resetPaperAccount(activePaperAccount, 10000);
    if (activePaperAccount === "live") setLivePaper(st);
    else setReplayPaper(st);
  };

  const handlePaperSettings = async (costProfile: string, autoManage: boolean) => {
    const st = await updatePaperSettings({
      account: activePaperAccount,
      cost_profile: costProfile,
      auto_manage: autoManage,
    });
    if (activePaperAccount === "live") setLivePaper(st);
    else setReplayPaper(st);
  };

  const handleSaveRisk = async (payload: {
    balance: number;
    xau_risk_pct: number;
    nq_risk_pct: number;
    daily_dd_limit_pct: number;
    max_dd_limit_pct: number;
    concurrent_ny_risk_cap_pct: number;
  }) => {
    const updated = await updateRiskConfig(payload);
    setRiskState(updated);
    await loadSnapshots(cursorTs);
  };

  const handleFocusSignal = (symbol: string, _tf: string, timestamp: number) => {
    if (symbol === "XAUUSD") {
      if (!showXau) setLayout("split");
      setFocusXauTs(timestamp);
    } else if (symbol === "USTEC") {
      if (!showNq) setLayout("split");
      setFocusNqTs(timestamp);
    }
  };

  const activeSnap = xauSnap || nqSnap;
  const m1Synced = Boolean(
    health?.m1_cache?.XAUUSD?.exists || xauSnap?.m1_cache_available || nqSnap?.m1_cache_available
  );
  const spreadText = [
    xauSnap ? `XAU Spr: ${xauSnap.last_spread.toFixed(2)}` : "",
    nqSnap ? `NQ Spr: ${nqSnap.last_spread.toFixed(2)}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  const allActivePaperOrders = [
    ...(activePaperState?.open_orders ?? []),
    ...(activePaperState?.pending_orders ?? []),
  ];

  return (
    <div className="app-shell">
      <TopBar
        layout={layout}
        onLayoutChange={setLayout}
        dataMode={dataMode}
        onDataModeChange={(m) => {
          setCursorTs(null);
          setDataMode(m);
        }}
        ctraderAvailable={Boolean(health?.ctrader_available || activeSnap?.ctrader_available)}
        ctraderNote={health?.ctrader_note || activeSnap?.ctrader_note || ""}
        mt5Available={Boolean(health?.mt5_available || activeSnap?.mt5_available)}
        mt5Note={health?.mt5_note || activeSnap?.mt5_note || ""}
        m1Synced={m1Synced}
        syncingCache={syncingCache}
        onSyncCache={handleSyncCache}
        wsConnected={wsConnected}
        soundEnabled={soundEnabled}
        onToggleSound={() => setSoundEnabled((s) => !s)}
        playing={playing}
        onTogglePlay={() => setPlaying((p) => !p)}
        onStepTs={handleStepTs}
        onStepActiveTf={handleStepActiveTf}
        onJumpTs={handleJumpTs}
        onResetCursor={handleResetCursor}
        scissorsMode={scissorsMode}
        onToggleScissors={() => setScissorsMode((s) => !s)}
        replaySpeed={replaySpeed}
        onSpeedChange={setReplaySpeed}
        stepMode={stepMode}
        onStepModeChange={setStepMode}
        cursorTs={cursorTs ?? activeSnap?.cursor_ts ?? 0}
        replayMinTs={activeSnap?.replay_min_ts ?? 0}
        replayMaxTs={activeSnap?.replay_max_ts ?? 0}
        lastTimeNy={activeSnap?.last_time_ny ?? ""}
        lastTimeTr={activeSnap?.last_time_tr ?? ""}
        spreadText={spreadText}
      />

      <main className="main-workspace">
        <TerminalErrorBoundary>
          <div className="workspace-split">
            <div className={`charts-grid ${layout === "split" ? "split" : "single"}`}>
              {showXau && (
                <ChartPane
                  symbolLabel="XAUUSD"
                  timeframe={xauTf}
                  onTimeframeChange={setXauTf}
                  snapshot={xauSnap}
                  loading={loadingXau}
                  error={errXau}
                  focusTimestamp={focusXauTs}
                  scissorsMode={scissorsMode}
                  onScissorsSelectTs={handleJumpTs}
                  paperOrders={allActivePaperOrders}
                />
              )}
              {showNq && (
                <ChartPane
                  symbolLabel="USTEC"
                  timeframe={nqTf}
                  onTimeframeChange={setNqTf}
                  snapshot={nqSnap}
                  loading={loadingNq}
                  error={errNq}
                  focusTimestamp={focusNqTs}
                  scissorsMode={scissorsMode}
                  onScissorsSelectTs={handleJumpTs}
                  paperOrders={allActivePaperOrders}
                />
              )}
            </div>

            <PaperTradePanel
              paperState={activePaperState}
              accountMode={activePaperAccount}
              xauSnap={xauSnap}
              nqSnap={nqSnap}
              onPlaceSignalOrder={handlePlaceSignalOrder}
              onPlaceManualOrder={handlePlaceManualOrder}
              onManageOrder={handleManagePaperOrder}
              onResetAccount={handleResetPaper}
              onUpdateSettings={handlePaperSettings}
            />
          </div>
        </TerminalErrorBoundary>
      </main>

      <RiskJournalDrawer
        riskState={riskState}
        journal={journal}
        livePaper={livePaper}
        replayPaper={replayPaper}
        onSaveRisk={handleSaveRisk}
        onFocusSignal={handleFocusSignal}
      />
    </div>
  );
};

export default App;
