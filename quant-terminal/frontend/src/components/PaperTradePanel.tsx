// Tarih / Saat: 2026-12-17 23:22 (+03:00)
import React, { useEffect, useState } from "react";
import type { PaperAccountState, SnapshotResponse, TradePlanSummary } from "../types";

interface PaperTradePanelProps {
  paperState: PaperAccountState | null;
  accountMode: "live" | "replay";
  xauSnap: SnapshotResponse | null;
  nqSnap: SnapshotResponse | null;
  onPlaceSignalOrder: (plan: TradePlanSummary, orderType: "limit" | "market", riskPct: number) => Promise<void>;
  onPlaceManualOrder: (payload: {
    symbol: string;
    tf: string;
    direction: number;
    order_type: "market" | "limit";
    risk_pct: number;
    entry?: number | null;
    sl: number;
    tp2?: number | null;
  }) => Promise<void>;
  onManageOrder: (orderId: number, action: "move_be" | "lock_15r" | "close_half" | "close_all" | "cancel", sym: string) => Promise<void>;
  onResetAccount: () => Promise<void>;
  onUpdateSettings: (costProfile: string, autoManage: boolean) => Promise<void>;
}

function _previewLots(symbol: string, balance: number, riskPct: number, entry: number, sl: number): number {
  const usdUnit = symbol.toUpperCase().startsWith("XAU") ? 100.0 : 1.0;
  const dist = Math.max(Math.abs(entry - sl), 1e-6);
  const riskUsd = Math.max(1, balance) * (riskPct / 100.0);
  return Math.max(0.01, Number((riskUsd / (dist * usdUnit)).toFixed(2)));
}

export const PaperTradePanel: React.FC<PaperTradePanelProps> = ({
  paperState,
  accountMode,
  xauSnap,
  nqSnap,
  onPlaceSignalOrder,
  onPlaceManualOrder,
  onManageOrder,
  onResetAccount,
  onUpdateSettings,
}) => {
  const [collapsed, setCollapsed] = useState(false);
  const [riskPct, setRiskPct] = useState(0.5);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // Manual form state
  const [manSym, setManSym] = useState<"XAUUSD" | "USTEC">("XAUUSD");
  const [manDir, setManDir] = useState<1 | -1>(1);
  const [manType, setManType] = useState<"market" | "limit">("market");
  const [manEntry, setManEntry] = useState("");
  const [manSl, setManSl] = useState("");
  const [manTp, setManTp] = useState("");

  const refSnap = manSym === "XAUUSD" ? xauSnap : nqSnap;
  useEffect(() => {
    if (!refSnap) return;
    const px = refSnap.last_price;
    const atr = Math.max(refSnap.quant.atr14 || (manSym === "XAUUSD" ? 4.0 : 40.0), 0.5);
    if (!manSl) {
      setManEntry(px.toFixed(2));
      setManSl((px - manDir * atr * 1.2).toFixed(2));
      setManTp((px + manDir * atr * 2.4).toFixed(2));
    }
  }, [refSnap, manSym]); // eslint-disable-line react-hooks/exhaustive-deps

  const bal = paperState?.balance ?? 10000;
  const activeSignals = [xauSnap?.active_plan, nqSnap?.active_plan].filter(
    (p): p is TradePlanSummary => Boolean(p && !["EXPIRED", "SL HIT", "TP HIT", "EOD"].some((k) => p.status.includes(k)))
  );

  const runAction = async (fn: () => Promise<void>) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  if (collapsed) {
    return (
      <aside className="paper-panel collapsed">
        <button className="icon-btn" onClick={() => setCollapsed(false)} style={{ width: "100%", writingMode: "vertical-rl", padding: "12px 4px" }}>
          ◀ Paper Sim (${(paperState?.equity ?? 10000).toFixed(0)})
        </button>
      </aside>
    );
  }

  return (
    <aside className="paper-panel">
      <div className="paper-head">
        <div>
          <strong style={{ color: "#ffffff", fontSize: "11px" }}>
            {accountMode === "live" ? "🟢 LIVE PAPER" : "⏪ REPLAY PAPER"}
          </strong>
          <div style={{ fontSize: "10px", color: "#9598a1" }}>
            Bakiye: <b style={{ color: "#fff" }}>${bal.toFixed(2)}</b> · Eq:{" "}
            <b style={{ color: (paperState?.floating_pnl_usd ?? 0) >= 0 ? "#00e676" : "#ff5252" }}>
              ${(paperState?.equity ?? bal).toFixed(2)}
            </b>
          </div>
        </div>
        <div style={{ display: "flex", gap: "4px" }}>
          <button className="icon-btn" onClick={() => runAction(onResetAccount)} disabled={busy} title="Sanal Hesabı $10,000'a Sıfırla">
            Sıfırla
          </button>
          <button className="icon-btn" onClick={() => setCollapsed(true)} title="Paneli Daralt">
            ▸
          </button>
        </div>
      </div>

      {/* Cost & Auto Manage Bar */}
      <div className="paper-subbar">
        <select
          className="select-sm"
          value={paperState?.cost_profile ?? "ecn"}
          onChange={(e) => runAction(() => onUpdateSettings(e.target.value, paperState?.auto_manage ?? false))}
        >
          <option value="ecn">ECN ($7/lot)</option>
          <option value="futures">Futures ($1.5/lot)</option>
        </select>

        <label className="chk-lbl">
          <input
            type="checkbox"
            checked={Boolean(paperState?.auto_manage)}
            onChange={(e) => runAction(() => onUpdateSettings(paperState?.cost_profile ?? "ecn", e.target.checked))}
          />
          Oto BE/+1.5R
        </label>

        <div className="risk-pills">
          {[0.25, 0.5, 1.0].map((r) => (
            <button
              key={r}
              className={`tf-btn ${riskPct === r ? "active" : ""}`}
              onClick={() => setRiskPct(r)}
            >
              %{r}
            </button>
          ))}
        </div>
      </div>

      {err && <div className="paper-err">{err}</div>}

      <div className="paper-scroll">
        {/* 1-Click Signal Cards */}
        <div className="paper-sec-title">AKTİF SİNYALLER (1-TIK)</div>
        {activeSignals.length === 0 ? (
          <div className="paper-empty">Aktif bekleyen / canlı strateji sinyali yok.</div>
        ) : (
          activeSignals.map((sig) => {
            const lot = _previewLots(sig.symbol, bal, riskPct, sig.entry, sig.sl);
            return (
              <div className="signal-card" key={sig.uid}>
                <div className="sig-top">
                  <span>
                    <b>{sig.symbol}</b> · <span style={{ color: "#ce93d8" }}>{sig.tier}</span>
                  </span>
                  <span className={`badge ${sig.direction === 1 ? "badge-long" : "badge-short"}`}>
                    {sig.direction === 1 ? "LONG ▲" : "SHORT ▼"}
                  </span>
                </div>
                <div className="sig-meta">
                  Giriş: <b>{sig.entry.toFixed(2)}</b> | SL: <b>{sig.sl.toFixed(2)}</b> | TP2:{" "}
                  <b>{sig.tp2 != null ? sig.tp2.toFixed(2) : "-"}</b>
                </div>
                <div className="sig-meta">
                  Önerilen: <b>{lot.toFixed(2)} lot</b> (%{riskPct}) · {sig.status}
                </div>
                <div className="sig-actions">
                  <button
                    className="act-btn act-lim"
                    disabled={busy}
                    onClick={() => runAction(() => onPlaceSignalOrder(sig, "limit", riskPct))}
                  >
                    Paper Limit Gir
                  </button>
                  <button
                    className="act-btn act-mkt"
                    disabled={busy}
                    onClick={() => runAction(() => onPlaceSignalOrder(sig, "market", riskPct))}
                  >
                    Paper Market Gir
                  </button>
                </div>
              </div>
            );
          })
        )}

        {/* Open & Pending Orders */}
        <div className="paper-sec-title">
          AÇIK &amp; BEKLEYEN ({(paperState?.open_orders.length ?? 0) + (paperState?.pending_orders.length ?? 0)})
        </div>
        {[...(paperState?.open_orders ?? []), ...(paperState?.pending_orders ?? [])].map((ord) => {
          const posColor = ord.floating_pnl_usd >= 0 ? "#00e676" : "#ff5252";
          return (
            <div className="order-card" key={ord.id}>
              <div className="sig-top">
                <span>
                  <b>#{ord.id} {ord.symbol}</b> {ord.remaining_lots.toFixed(2)}L
                </span>
                {ord.status === "OPEN" ? (
                  <span style={{ color: posColor, fontWeight: 700 }}>
                    {ord.floating_pnl_usd >= 0 ? "+" : ""}${ord.floating_pnl_usd.toFixed(2)} (
                    {ord.floating_r >= 0 ? "+" : ""}{ord.floating_r.toFixed(2)}R)
                  </span>
                ) : (
                  <span className="badge badge-neutral">LIMIT BEKLIYOR</span>
                )}
              </div>
              <div className="sig-meta">
                {ord.direction === 1 ? "BUY" : "SELL"} @ <b>{(ord.fill_price ?? ord.req_entry).toFixed(2)}</b> · SL:{" "}
                <b>{ord.sl.toFixed(2)}</b> · TP: <b>{(ord.tp2 ?? ord.tp1 ?? 0).toFixed(2)}</b>
              </div>
              <div className="sig-actions">
                {ord.status === "OPEN" ? (
                  <>
                    <button className="act-mini" disabled={busy} onClick={() => runAction(() => onManageOrder(ord.id, "move_be", ord.symbol))}>
                      BE
                    </button>
                    <button className="act-mini" disabled={busy} onClick={() => runAction(() => onManageOrder(ord.id, "lock_15r", ord.symbol))}>
                      +1.5R
                    </button>
                    <button className="act-mini" disabled={busy} onClick={() => runAction(() => onManageOrder(ord.id, "close_half", ord.symbol))}>
                      %50
                    </button>
                    <button className="act-mini danger" disabled={busy} onClick={() => runAction(() => onManageOrder(ord.id, "close_all", ord.symbol))}>
                      Kapat
                    </button>
                  </>
                ) : (
                  <button className="act-mini danger" disabled={busy} onClick={() => runAction(() => onManageOrder(ord.id, "cancel", ord.symbol))}>
                    Emri İptal Et
                  </button>
                )}
              </div>
            </div>
          );
        })}

        {/* Manual Quick Order Form */}
        <div className="paper-sec-title">HIZLI MANUEL EMİR</div>
        <div className="manual-box">
          <div className="manual-row">
            <select className="select-sm" value={manSym} onChange={(e) => setManSym(e.target.value as "XAUUSD" | "USTEC")}>
              <option value="XAUUSD">XAUUSD</option>
              <option value="USTEC">USTEC (NQ)</option>
            </select>
            <select className="select-sm" value={manType} onChange={(e) => setManType(e.target.value as "market" | "limit")}>
              <option value="market">Market</option>
              <option value="limit">Limit</option>
            </select>
            <button
              className="tf-btn"
              onClick={() => {
                const px = refSnap?.last_price ?? Number(manEntry || 0);
                const atr = Math.max(refSnap?.quant.atr14 || 5, 0.5);
                setManEntry(px.toFixed(2));
                setManSl((px - manDir * atr * 1.2).toFixed(2));
                setManTp((px + manDir * atr * 2.4).toFixed(2));
              }}
              title="Mevcut Fiyattan Otomatik SL/TP Doldur"
            >
              Oto
            </button>
          </div>

          <div className="manual-grid">
            {manType === "limit" && (
              <div className="risk-field">
                <label>Giriş</label>
                <input type="number" step="0.01" value={manEntry} onChange={(e) => setManEntry(e.target.value)} />
              </div>
            )}
            <div className="risk-field">
              <label>SL</label>
              <input type="number" step="0.01" value={manSl} onChange={(e) => setManSl(e.target.value)} />
            </div>
            <div className="risk-field">
              <label>TP</label>
              <input type="number" step="0.01" value={manTp} onChange={(e) => setManTp(e.target.value)} />
            </div>
          </div>

          <div className="sig-actions">
            <button
              className="act-btn act-buy"
              disabled={busy}
              onClick={() => {
                setManDir(1);
                const slVal = Number(manSl);
                const tpVal = manTp ? Number(manTp) : null;
                const entVal = manType === "limit" ? Number(manEntry) : null;
                void runAction(() =>
                  onPlaceManualOrder({
                    symbol: manSym,
                    tf: refSnap?.tf ?? "M15",
                    direction: 1,
                    order_type: manType,
                    risk_pct: riskPct,
                    entry: entVal,
                    sl: slVal,
                    tp2: tpVal,
                  })
                );
              }}
            >
              BUY ▲
            </button>
            <button
              className="act-btn act-sell"
              disabled={busy}
              onClick={() => {
                setManDir(-1);
                const slVal = Number(manSl);
                const tpVal = manTp ? Number(manTp) : null;
                const entVal = manType === "limit" ? Number(manEntry) : null;
                void runAction(() =>
                  onPlaceManualOrder({
                    symbol: manSym,
                    tf: refSnap?.tf ?? "M15",
                    direction: -1,
                    order_type: manType,
                    risk_pct: riskPct,
                    entry: entVal,
                    sl: slVal,
                    tp2: tpVal,
                  })
                );
              }}
            >
              SELL ▼
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
};
