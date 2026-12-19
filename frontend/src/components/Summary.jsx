import React, { useMemo, useState } from "react";
import Charts from "./Charts.jsx";
import Money from "./Money.jsx";
import { PrivacyToggle } from "../lib/privacy.jsx";
import { daysAgoISO, inRange, monthStartISO, spendInRange, todayISO, totals } from "../lib/finance.js";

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
  const range = !from && !to ? "All time" : `${from || "…"} to ${to || "today"}`;

  return (
    <div className="stack">
      <div className="card hero">
        <div className="hero-top">
          <span className="eyebrow">Net · {range}</span>
          <PrivacyToggle />
        </div>
        <Money value={t.net} sign={t.net < 0 ? "-" : t.net > 0 ? "+" : ""} tone={t.net >= 0 ? "pos" : "neg"} size="xl" />
        <div className="hero-split">
          <span><span className="muted small">Money in</span><Money value={t.credit} tone="pos" /></span>
          <span><span className="muted small">Money out</span><Money value={t.debit} tone="neg" /></span>
          <span><span className="muted small">Transactions</span><b>{t.count}</b></span>
        </div>
      </div>

      <div className="card filter-bar">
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
      </div>

      <div className="grid4">
        <div className="card stat"><span className="muted">Average per day</span><b>{days ? <Money value={t.debit / days} /> : "-"}</b></div>
        <div className="card stat"><span className="muted">Top category</span><b>{sorted[0] ? sorted[0][0] : "-"}</b></div>
        <div className="card stat">
          <span className="muted">Share of income</span>
          <b>{incomePct !== null ? `${incomePct}%` : <span className="muted small">Set income in Profile</span>}</b>
        </div>
      </div>

      <Charts txns={ranged} />

      <details className="card disclose">
        <summary>Category breakdown <span className="muted small">{sorted.length} categor{sorted.length === 1 ? "y" : "ies"}</span></summary>
        <div className="disclose-body">
          {sorted.map(([cat, v]) => (
            <div key={cat} className="bar-row">
              <span className="bar-label">{cat}</span>
              <div className="bar"><div className="fill alt" style={{ width: `${(v / maxCat) * 100}%` }} /></div>
              <span className="bar-val"><Money value={v} /></span>
              <span />
            </div>
          ))}
          {!sorted.length && <p className="muted">No spending in this date range.</p>}
        </div>
      </details>
    </div>
  );
}
