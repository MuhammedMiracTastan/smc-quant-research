// Tarih / Saat: 2026-12-17 23:24 (+03:00)
import React, { useEffect, useState } from "react";
import type { JournalEntry, PaperAccountState, PaperOrder, RiskState } from "../types";

interface RiskJournalDrawerProps {
  riskState: RiskState | null;
  journal: JournalEntry[];
  livePaper: PaperAccountState | null;
  replayPaper: PaperAccountState | null;
  onSaveRisk: (payload: {
    balance: number;
    xau_risk_pct: number;
    nq_risk_pct: number;
    daily_dd_limit_pct: number;
    max_dd_limit_pct: number;
    concurrent_ny_risk_cap_pct: number;
  }) => Promise<void>;
  onFocusSignal: (symbol: string, tf: string, timestamp: number) => void;
}

export const RiskJournalDrawer: React.FC<RiskJournalDrawerProps> = ({
  riskState,
  journal,
  livePaper,
  replayPaper,
  onSaveRisk,
  onFocusSignal,
}) => {
  const [open, setOpen] = useState(true);
  const [tab, setTab] = useState<"signals" | "paper">("signals");
  const [paperFilter, setPaperFilter] = useState<"all" | "live" | "replay">("all");
  const [saving, setSaving] = useState(false);

  const [balance, setBalance] = useState(10000);
  const [xauRisk, setXauRisk] = useState(1.0);
  const [nqRisk, setNqRisk] = useState(0.5);
  const [dailyLim, setDailyLim] = useState(4.0);
  const [maxLim, setMaxLim] = useState(8.0);
  const [capPct, setCapPct] = useState(1.5);

  useEffect(() => {
    if (!riskState) return;
    setBalance(riskState.balance);
    setXauRisk(riskState.xau_risk_pct);
    setNqRisk(riskState.nq_risk_pct);
    setDailyLim(riskState.daily_dd_limit_pct);
    setMaxLim(riskState.max_dd_limit_pct);
    setCapPct(riskState.concurrent_ny_risk_cap_pct);
  }, [riskState]);

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSaveRisk({
        balance: Number(balance),
        xau_risk_pct: Number(xauRisk),
        nq_risk_pct: Number(nqRisk),
        daily_dd_limit_pct: Number(dailyLim),
        max_dd_limit_pct: Number(maxLim),
        concurrent_ny_risk_cap_pct: Number(capPct),
      });
    } finally {
      setSaving(false);
    }
  };

  const dailyPctRatio = riskState
    ? Math.min(100, (riskState.daily_dd_pct / Math.max(0.1, riskState.daily_dd_limit_pct)) * 100)
    : 0;
  const totalPctRatio = riskState
    ? Math.min(100, (riskState.total_dd_pct / Math.max(0.1, riskState.max_dd_limit_pct)) * 100)
    : 0;

  const combinedPaperClosed: PaperOrder[] = [
    ...(paperFilter === "replay" ? [] : livePaper?.closed_orders ?? []),
    ...(paperFilter === "live" ? [] : replayPaper?.closed_orders ?? []),
  ].sort((a, b) => (b.closed_ts || b.created_ts) - (a.closed_ts || a.created_ts));

  return (
    <section className={`bottom-drawer ${open ? "open" : "closed"}`}>
      <div className="drawer-bar">
        <div className="drawer-tabs">
          <button className="icon-btn" onClick={() => setOpen((v) => !v)}>
            {open ? "▾ Alt Panel" : "▸ Alt Panel"}
          </button>

          <div className="seg-group">
            <button
              className={`seg-btn ${tab === "signals" ? "active" : ""}`}
              onClick={() => { setTab("signals"); setOpen(true); }}
            >
              Sinyal Günlüğü ({journal.length})
            </button>
            <button
              className={`seg-btn ${tab === "paper" ? "active" : ""}`}
              onClick={() => { setTab("paper"); setOpen(true); }}
            >
              Paper Geçmişi ({(livePaper?.closed_orders.length ?? 0) + (replayPaper?.closed_orders.length ?? 0)})
            </button>
          </div>

          {tab === "paper" && (
            <div className="seg-group">
              <button className={`seg-btn ${paperFilter === "all" ? "active" : ""}`} onClick={() => setPaperFilter("all")}>
                Tümü
              </button>
              <button className={`seg-btn ${paperFilter === "live" ? "active" : ""}`} onClick={() => setPaperFilter("live")}>
                Live Paper
              </button>
              <button className={`seg-btn ${paperFilter === "replay" ? "active" : ""}`} onClick={() => setPaperFilter("replay")}>
                Replay Paper
              </button>
            </div>
          )}

          {riskState && (
            <span style={{ fontSize: "11px", color: "#d1d4dc" }}>
              Prop Bakiye: <b>${riskState.balance.toFixed(0)}</b> · Günlük DD:{" "}
              <b>%{riskState.daily_dd_pct.toFixed(2)}</b> / %{riskState.daily_dd_limit_pct.toFixed(1)} ·
              Toplam DD: <b>%{riskState.total_dd_pct.toFixed(2)}</b> / %{riskState.max_dd_limit_pct.toFixed(1)}
            </span>
          )}
        </div>

        {riskState?.concurrent_ny_warning && (
          <div className="concurrent-banner">⚠ {riskState.concurrent_ny_detail}</div>
        )}
      </div>

      {open && (
        <div className="drawer-content">
          <div className="risk-card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong style={{ fontSize: "11px", color: "#ffffff" }}>ORTAK PROP RİSK HAVUZU</strong>
              <button className="icon-btn" onClick={handleSave} disabled={saving}>
                {saving ? "Kaydediliyor..." : "Ayarları Kaydet"}
              </button>
            </div>

            <div className="risk-grid">
              <div className="risk-field">
                <label>Sermaye ($)</label>
                <input type="number" step={500} value={balance} onChange={(e) => setBalance(Number(e.target.value))} />
              </div>
              <div className="risk-field">
                <label>Concurrent NY Tavan (%)</label>
                <input type="number" step={0.1} value={capPct} onChange={(e) => setCapPct(Number(e.target.value))} />
              </div>
              <div className="risk-field">
                <label>XAU Risk (%)</label>
                <input type="number" step={0.1} value={xauRisk} onChange={(e) => setXauRisk(Number(e.target.value))} />
              </div>
              <div className="risk-field">
                <label>NQ Risk (%)</label>
                <input type="number" step={0.1} value={nqRisk} onChange={(e) => setNqRisk(Number(e.target.value))} />
              </div>
              <div className="risk-field">
                <label>Günlük DD Limit (%)</label>
                <input type="number" step={0.5} value={dailyLim} onChange={(e) => setDailyLim(Number(e.target.value))} />
              </div>
              <div className="risk-field">
                <label>Max DD Limit (%)</label>
                <input type="number" step={0.5} value={maxLim} onChange={(e) => setMaxLim(Number(e.target.value))} />
              </div>
            </div>

            <div className="dd-meter-wrap">
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: "10px" }}>
                <span>Günlük DD: %{riskState?.daily_dd_pct.toFixed(2) ?? "0.00"}</span>
                <span>Toplam DD: %{riskState?.total_dd_pct.toFixed(2) ?? "0.00"}</span>
              </div>
              <div className="dd-bar-bg">
                <div className="dd-bar-fill" style={{ width: `${Math.max(dailyPctRatio, totalPctRatio)}%` }} />
              </div>
            </div>
          </div>

          <div className="journal-wrap">
            {tab === "signals" ? (
              <table className="journal-table">
                <thead>
                  <tr>
                    <th>Zaman (UTC)</th>
                    <th>Sembol</th>
                    <th>Kademe</th>
                    <th>Yön</th>
                    <th>Giriş</th>
                    <th>SL</th>
                    <th>TP1 / TP2</th>
                    <th>SL%</th>
                    <th>Vol / ADR</th>
                    <th>Durum</th>
                    <th>Sonuç R</th>
                  </tr>
                </thead>
                <tbody>
                  {journal.map((row) => {
                    const isWin = row.result_r > 0;
                    const isLoss = row.result_r < 0;
                    return (
                      <tr
                        key={row.uid}
                        onClick={() => onFocusSignal(row.symbol, row.tf, row.timestamp)}
                        title="Grafikte bu sinyale odaklan"
                      >
                        <td>{row.time_iso}</td>
                        <td><b>{row.symbol}</b> {row.tf}</td>
                        <td>{row.tier}</td>
                        <td>
                          <span className={`badge ${row.direction === "LONG" ? "badge-long" : "badge-short"}`}>
                            {row.direction}
                          </span>
                        </td>
                        <td>{row.entry.toFixed(2)}</td>
                        <td>{row.sl.toFixed(2)}</td>
                        <td>{row.tp1 != null ? row.tp1.toFixed(2) : "-"} / {row.tp2 != null ? row.tp2.toFixed(2) : "-"}</td>
                        <td>%{row.sl_pct.toFixed(2)}</td>
                        <td>{row.vol_ratio.toFixed(2)}x · %{row.adr_pct.toFixed(0)}</td>
                        <td>{row.status}</td>
                        <td>
                          <span className={`badge ${isWin ? "badge-win" : isLoss ? "badge-loss" : "badge-neutral"}`}>
                            {row.result_r > 0 ? `+${row.result_r.toFixed(2)}R` : `${row.result_r.toFixed(2)}R`}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : (
              <table className="journal-table">
                <thead>
                  <tr>
                    <th>Hesap</th>
                    <th>Zaman (UTC)</th>
                    <th>Sembol</th>
                    <th>Kademe</th>
                    <th>Yön / Lot</th>
                    <th>Giriş</th>
                    <th>SL</th>
                    <th>Komisyon</th>
                    <th>Net $</th>
                    <th>Sonuç R</th>
                    <th>Neden</th>
                  </tr>
                </thead>
                <tbody>
                  {combinedPaperClosed.map((p) => {
                    const isWin = p.realized_pnl_usd > 0;
                    const isLoss = p.realized_pnl_usd < 0;
                    return (
                      <tr
                        key={p.id}
                        onClick={() => onFocusSignal(p.symbol, p.tf, p.filled_ts || p.created_ts)}
                        title="Grafikte bu Paper işleme odaklan"
                      >
                        <td>
                          <span className="badge badge-neutral">
                            {p.account_name === "live" ? "LIVE" : "REPLAY"}
                          </span>
                        </td>
                        <td>{p.created_iso}</td>
                        <td><b>{p.symbol}</b> {p.tf}</td>
                        <td>{p.tier}</td>
                        <td>
                          <span className={`badge ${p.direction === 1 ? "badge-long" : "badge-short"}`}>
                            {p.direction === 1 ? "BUY" : "SELL"} {p.lots.toFixed(2)}L
                          </span>
                        </td>
                        <td>{(p.fill_price ?? p.req_entry).toFixed(2)}</td>
                        <td>{p.sl.toFixed(2)}</td>
                        <td>${p.commission_usd.toFixed(2)}</td>
                        <td style={{ color: isWin ? "#00e676" : isLoss ? "#ff5252" : "#d1d4dc", fontWeight: 700 }}>
                          {p.realized_pnl_usd >= 0 ? "+" : ""}${p.realized_pnl_usd.toFixed(2)}
                        </td>
                        <td>
                          <span className={`badge ${isWin ? "badge-win" : isLoss ? "badge-loss" : "badge-neutral"}`}>
                            {p.realized_r >= 0 ? "+" : ""}{p.realized_r.toFixed(2)}R
                          </span>
                        </td>
                        <td>{p.close_reason}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </section>
  );
};
