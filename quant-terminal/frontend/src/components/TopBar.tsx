// Tarih / Saat: 2026-12-17 23:18 (+03:00)
import React, { useState } from "react";
import type { DataMode, LayoutMode, ReplayStepMode } from "../types";

interface TopBarProps {
  layout: LayoutMode;
  onLayoutChange: (m: LayoutMode) => void;
  dataMode: DataMode;
  onDataModeChange: (m: DataMode) => void;
  ctraderAvailable: boolean;
  ctraderNote: string;
  mt5Available: boolean;
  mt5Note: string;
  m1Synced: boolean;
  syncingCache: boolean;
  onSyncCache: () => void;
  wsConnected: boolean;
  soundEnabled: boolean;
  onToggleSound: () => void;
  // Replay controls
  playing: boolean;
  onTogglePlay: () => void;
  onStepTs: (deltaSec: number) => void;
  onStepActiveTf: (dir: number) => void;
  onJumpTs: (ts: number) => void;
  onResetCursor: () => void;
  scissorsMode: boolean;
  onToggleScissors: () => void;
  replaySpeed: number;
  onSpeedChange: (spd: number) => void;
  stepMode: ReplayStepMode;
  onStepModeChange: (sm: ReplayStepMode) => void;
  cursorTs: number;
  replayMinTs: number;
  replayMaxTs: number;
  lastTimeNy: string;
  lastTimeTr: string;
  spreadText: string;
}

function _toDateTimeLocal(unixSec: number): string {
  if (!unixSec) return "";
  const d = new Date((unixSec + 3 * 3600) * 1000); // Display in UTC+3 (TR)
  return d.toISOString().slice(0, 16);
}

export const TopBar: React.FC<TopBarProps> = ({
  layout,
  onLayoutChange,
  dataMode,
  onDataModeChange,
  ctraderAvailable,
  ctraderNote,
  mt5Available,
  mt5Note,
  m1Synced,
  syncingCache,
  onSyncCache,
  wsConnected,
  soundEnabled,
  onToggleSound,
  playing,
  onTogglePlay,
  onStepTs,
  onStepActiveTf,
  onJumpTs,
  onResetCursor,
  scissorsMode,
  onToggleScissors,
  replaySpeed,
  onSpeedChange,
  stepMode,
  onStepModeChange,
  cursorTs,
  replayMinTs,
  replayMaxTs,
  lastTimeNy,
  lastTimeTr,
  spreadText,
}) => {
  const [jumpDateInput, setJumpDateInput] = useState("");

  const handleDateJump = () => {
    if (!jumpDateInput) return;
    // Interpret input as TR (UTC+03:00)
    const ms = Date.parse(jumpDateInput + ":00+03:00");
    if (!Number.isNaN(ms)) {
      onJumpTs(Math.floor(ms / 1000));
    }
  };

  return (
    <div className="topbar-wrap">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand-pill">
            <span className={`brand-dot ${wsConnected ? "" : "off"}`} />
            <span>QUANT &amp; SMC TERMINAL V2</span>
          </div>

          <div className="seg-group" role="group" aria-label="Grafik Yerleşimi">
            <button
              className={`seg-btn ${layout === "split" ? "active" : ""}`}
              onClick={() => onLayoutChange("split")}
            >
              Split (XAU + NQ)
            </button>
            <button
              className={`seg-btn ${layout === "xau" ? "active" : ""}`}
              onClick={() => onLayoutChange("xau")}
            >
              XAU Tekli
            </button>
            <button
              className={`seg-btn ${layout === "nq" ? "active" : ""}`}
              onClick={() => onLayoutChange("nq")}
            >
              NQ Tekli
            </button>
          </div>
        </div>

        <div className="topbar-center">
          <div className="seg-group" role="group" aria-label="Veri Kaynağı">
            <button
              className={`seg-btn ${dataMode === "ctrader" ? "live-active" : ""}`}
              onClick={() => onDataModeChange("ctrader")}
              title={ctraderNote || "cTrader Open API Canlı Push Akışı"}
            >
              {ctraderAvailable ? "🟢" : "⚪"} cTrader Live
            </button>
            <button
              className={`seg-btn ${dataMode === "mt5" ? "mt5-active" : ""}`}
              onClick={() => onDataModeChange("mt5")}
              title={mt5Note || "MetaTrader 5 Canlı Yedek"}
            >
              {mt5Available ? "🟡" : "⚪"} MT5 Live
            </button>
            <button
              className={`seg-btn ${dataMode === "replay" ? "active" : ""}`}
              onClick={() => onDataModeChange("replay")}
              title="30 Günlük M1/M5 Bar Replay"
            >
              ⏪ Bar Replay (30G)
            </button>
          </div>

          <button
            className={`icon-btn ${m1Synced ? "synced" : ""}`}
            onClick={onSyncCache}
            disabled={syncingCache}
            title="cTrader veya MT5 üzerinden son 30 günlük M1 önbelleğini indir"
          >
            {syncingCache ? "⟳ İndiriliyor..." : m1Synced ? "✓ 30G M1 Hazır" : "⬇ 30G M1 Senkronize Et"}
          </button>
        </div>

        <div className="topbar-right">
          {spreadText && <span className="status-chip">{spreadText}</span>}
          <button
            className="icon-btn"
            onClick={onToggleSound}
            title="Yeni Canlı Sinyal Sesli Uyarısı"
          >
            {soundEnabled ? "🔊 Ses Açık" : "🔇 Sessiz"}
          </button>
        </div>
      </header>

      {dataMode === "replay" && (
        <div className="replay-bar">
          <div className="replay-group">
            <button
              className={`icon-btn ${scissorsMode ? "scissors-active" : ""}`}
              onClick={onToggleScissors}
              title="Grafikte herhangi bir muma tıklayarak Replay'i o noktadan başlat"
            >
              ✂ {scissorsMode ? "Mumu Seç (Aktif)" : "Bar Seç"}
            </button>

            <input
              type="datetime-local"
              className="dt-input"
              value={jumpDateInput || _toDateTimeLocal(cursorTs)}
              min={_toDateTimeLocal(replayMinTs)}
              max={_toDateTimeLocal(replayMaxTs)}
              onChange={(e) => setJumpDateInput(e.target.value)}
            />
            <button className="icon-btn" onClick={handleDateJump} title="Seçili TR (+03:00) tarihine git">
              Git
            </button>
          </div>

          <div className="replay-group">
            <button className="icon-btn" onClick={() => onStepActiveTf(-1)} title="1 Bar Geri">
              ◀ -1
            </button>
            <button
              className={`icon-btn ${playing ? "playing" : ""}`}
              onClick={onTogglePlay}
              title="Oynat / Duraklat"
            >
              {playing ? "⏸ Duraklat" : "▶ Play"}
            </button>
            <button className="icon-btn" onClick={() => onStepActiveTf(1)} title="Aktif TF 1 Bar İleri">
              ⏭ +1 Bar
            </button>
            <button className="icon-btn" onClick={() => onStepTs(60)} title="1 Dakika (M1) İleri — Kısmi Mum Testi">
              +1m
            </button>
            <select
              className="select-sm"
              value={stepMode}
              onChange={(e) => onStepModeChange(e.target.value as ReplayStepMode)}
              title="Play Adım Boyutu"
            >
              <option value="active_tf">Adım: Aktif TF</option>
              <option value="1m">Adım: 1m (Partial)</option>
            </select>
            <select
              className="select-sm"
              value={replaySpeed}
              onChange={(e) => onSpeedChange(Number(e.target.value))}
              title="Oynatma Hızı"
            >
              <option value={1}>1x</option>
              <option value={2}>2x</option>
              <option value={5}>5x</option>
              <option value={10}>10x</option>
            </select>
            <button className="icon-btn" onClick={onResetCursor} title="En Son Bara Dön">
              Sona Git
            </button>
          </div>

          <div className="replay-clock">
            <span>🕒 {lastTimeNy || "-"}</span>
            <span style={{ color: "#82b1ff" }}>| {lastTimeTr || "-"}</span>
          </div>
        </div>
      )}
    </div>
  );
};
