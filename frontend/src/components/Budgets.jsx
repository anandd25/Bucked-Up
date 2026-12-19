import React, { useState } from "react";
import MoneyBar from "./MoneyBar.jsx";
import { useTheme } from "../lib/theme.jsx";
import { buildSegments, typicalMonth } from "../lib/planner.js";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { budgetProjection, inr } from "../lib/finance.js";
import Money from "./Money.jsx";

const STATUS = {
  on_track: { label: "On track", cls: "green" },
  near: { label: "Near limit", cls: "amber" },
  will_exceed: { label: "Likely to exceed", cls: "red" },
  over: { label: "Over budget", cls: "red" },
};

export default function Budgets({ txns, budgets, profile, setPage }) {
  const { chart: c } = useTheme();
  const [view, setView] = useState("typical");
  const { rows, dim, elapsed, left } = budgetProjection(txns, budgets);
  const base = typicalMonth(txns, profile);
  const monthSpend = Object.fromEntries(rows.map((r) => [r.category, r.spent]));
  const bar = buildSegments(view === "typical" ? base.byCat : monthSpend, base.income);
  const planned = rows.reduce((s, r) => s + r.planned, 0);
  const spent = rows.reduce((s, r) => s + r.spent, 0);
  const projected = rows.reduce((s, r) => s + r.projected, 0);
  const risky = rows.filter((r) => r.status === "will_exceed" || r.status === "over");
  const chart = rows.map((r) => ({ name: r.category, Planned: r.planned, Spent: r.spent, Projected: r.projected }));

  return (
    <div className="stack">
      <div className="grid4">
        <div className="card stat"><span className="muted">Planned budget (month)</span><b><Money value={planned} /></b></div>
        <div className="card stat"><span className="muted">Spent so far</span><b><Money value={spent} tone="neg" /></b><span className="muted small">{planned ? Math.round((spent / planned) * 100) : 0}% of plan</span></div>
        <div className="card stat"><span className="muted">Projected month-end</span><b><Money value={projected} tone={projected > planned ? "neg" : "pos"} /></b><span className="muted small">at the current pace</span></div>
        <div className="card stat"><span className="muted">Days left</span><b>{left}</b><span className="muted small">day {elapsed} of {dim}</span></div>
      </div>

      <div className="card">
        <div className="row between">
          <h3>Where your income goes</h3>
          <div className="tabs">
            <button className={view === "typical" ? "tab active" : "tab"} onClick={() => setView("typical")}>Typical month</button>
            <button className={view === "month" ? "tab active" : "tab"} onClick={() => setView("month")}>This month so far</button>
          </div>
        </div>
        {base.income > 0 ? <MoneyBar {...bar} /> : <p className="muted">Set income in Profile.</p>}
      </div>

      <div className={risky.length ? "card warn-card" : "card ok-card"}>
        {risky.length ? (
          <>
            <b className="neg">At this pace, {risky.length} categor{risky.length > 1 ? "ies" : "y"} will exceed budget</b>
            <ul>
              {risky.map((r) => (
                <li key={r.category}>
                  {r.category}: {r.status === "over" ? `${inr(r.spent - r.planned)} over` : `${inr(r.exceedBy)} over by month end`}
                  {r.status === "will_exceed" && ` · max ${inr(r.safeDaily)}/day`}
                </li>
              ))}
            </ul>
          </>
        ) : (
          <b className="pos">On track for every budget</b>
        )}
        <p className="muted small">Estimate from past spending{elapsed < 5 ? ", early in month" : ""}.</p>
      </div>

      <div className="card">
        <h3>Planned vs spent vs projected</h3>
        <ResponsiveContainer width="100%" height={280}>
          <BarChart data={chart}>
            <CartesianGrid stroke={c.grid} strokeDasharray="3 3" />
            <XAxis dataKey="name" stroke={c.axis} fontSize={12} />
            <YAxis stroke={c.axis} fontSize={12} />
            <Tooltip formatter={(v) => inr(v)} contentStyle={{ background: c.tipBg, border: `1px solid ${c.tipBorder}`, borderRadius: 8, color: c.text }} itemStyle={{ color: c.text }} labelStyle={{ color: c.text }} cursor={{ fill: c.cursor }} />
            <Legend wrapperStyle={{ color: c.text }} />
            <Bar dataKey="Planned" fill={c.accent} radius={[4, 4, 0, 0]} />
            <Bar dataKey="Spent" fill={c.red} radius={[4, 4, 0, 0]} />
            <Bar dataKey="Projected" fill={c.amber} radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="card">
        <div className="row between"><h3>By category</h3><button className="btn ghost" onClick={() => setPage("profile")}>Edit budget limits</button></div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Category</th><th className="hide-sm">Planned</th><th>Spent</th><th>Used</th><th className="hide-sm">Per day so far</th><th className="hide-sm">Projected</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.category}>
                  <td>{r.category}</td>
                  <td className="hide-sm"><Money value={r.planned} /></td>
                  <td><Money value={r.spent} /></td>
                  <td style={{ minWidth: 140 }}>
                    <div className="bar"><div className={r.pct >= 100 ? "fill over" : r.pct >= 80 ? "fill warn" : "fill"} style={{ width: `${Math.min(100, r.pct)}%` }} /></div>
                    <span className="muted small">{Math.round(r.pct)}%</span>
                  </td>
                  <td className="hide-sm"><Money value={r.dailyRate} /></td>
                  <td className="hide-sm"><Money value={r.projected} tone={r.projected > r.planned ? "neg" : undefined} /></td>
                  <td><span className={`pill ${STATUS[r.status].cls}`}>{STATUS[r.status].label}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
