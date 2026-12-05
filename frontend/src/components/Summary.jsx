import React, { useMemo, useState } from "react";
import Charts from "./Charts.jsx";
import { daysAgoISO, inr, inRange, monthStartISO, spendInRange, todayISO, totals } from "../lib/finance.js";

const PRESETS = [
  { label: "This month", get: () => [monthStartISO(), todayISO()] },
  { label: "Last 7 days", get: () => [daysAgoISO(6), todayISO()] },
  { label: "Last 30 days", get: () => [daysAgoISO(29), todayISO()] },
];

export default function Summary({ txns, profile }) {
  const [from, setFrom] = useState(monthStartISO());
  const [to, setTo] = useState(todayISO());
  const invalid = from && to && from > to;

  const ranged = useMemo(() => (invalid ? [] : inRange(txns, from, to)), [txns, from, to, invalid]);
  const t = totals(ranged);
  const byCat = spendInRange(txns, invalid ? "9999" : from, to);
  const sorted = Object.entries(byCat).sort((a, b) => b[1] - a[1]);
  const maxCat = Math.max(1, ...Object.values(byCat));
  const days = from && to && !invalid ? Math.round((new Date(to) - new Date(from)) / 86400000) + 1 : 0;
  const incomePct = profile.monthlyIncome && days ? Math.round((t.debit / ((profile.monthlyIncome / 30) * days)) * 100) : null;

  return (
    <div className="stack">
      <div className="card">
        <div className="row between">
          <div className="row">
            <label className="inline">From<input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></label>
            <label className="inline">To<input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></label>
          </div>
          <div className="row">
            {PRESETS.map((p) => (
              <button key={p.label} className="chip" onClick={() => { const [a, b] = p.get(); setFrom(a); setTo(b); }}>{p.label}</button>
            ))}
            <button className="chip" onClick={() => { setFrom(""); setTo(""); }}>All time</button>
          </div>
        </div>
        {invalid && <div className="error">"From" date must be on or before "To" date.</div>}
        {!invalid && <p className="muted small">Everything on this page is limited to {from || "the beginning"} to {to || "today"}.</p>}
      </div>

      <div className="grid4">
        <div className="card stat"><span className="muted">Transactions</span><b>{t.count}</b></div>
        <div className="card stat"><span className="muted">Total debit</span><b className="neg">{inr(t.debit)}</b></div>
        <div className="card stat"><span className="muted">Total credit</span><b className="pos">{inr(t.credit)}</b></div>
        <div className="card stat"><span className="muted">Net</span><b className={t.net >= 0 ? "pos" : "neg"}>{inr(t.net)}</b></div>
      </div>

      <div className="card">
        <h3>Spending summary</h3>
        <div className="grid4">
          <div><span className="muted">Spent</span><div className="big neg">{inr(t.debit)}</div></div>
          <div><span className="muted">Average per day</span><div className="big">{days ? inr(t.debit / days) : "-"}</div></div>
          <div><span className="muted">Top category</span><div className="big">{sorted[0] ? sorted[0][0] : "-"}</div></div>
          <div>
            <span className="muted">Share of income</span>
            <div className="big">{incomePct !== null ? `${incomePct}%` : "Set income in Profile"}</div>
          </div>
        </div>
      </div>

      <Charts txns={ranged} />

      <div className="card">
        <h3>Spend by category</h3>
        {sorted.map(([cat, v]) => (
          <div key={cat} className="bar-row">
            <span className="bar-label">{cat}</span>
            <div className="bar"><div className="fill alt" style={{ width: `${(v / maxCat) * 100}%` }} /></div>
            <span className="bar-val">{inr(v)}</span>
            <span />
          </div>
        ))}
        {!sorted.length && <p className="muted">No spending in this date range.</p>}
      </div>
    </div>
  );
}
