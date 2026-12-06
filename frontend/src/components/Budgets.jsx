import React, { useState } from "react";
import MoneyBar from "./MoneyBar.jsx";
import { buildSegments, typicalMonth } from "../lib/planner.js";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { budgetProjection, inr } from "../lib/finance.js";

const STATUS = {
  on_track: { label: "On track", cls: "green" },
  near: { label: "Near limit", cls: "amber" },
  will_exceed: { label: "Likely to exceed", cls: "red" },
  over: { label: "Over budget", cls: "red" },
};

export default function Budgets({ txns, budgets, profile, setPage }) {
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
        <div className="card stat"><span className="muted">Planned budget (month)</span><b>{inr(planned)}</b></div>
        <div className="card stat"><span className="muted">Spent so far</span><b className="neg">{inr(spent)}</b><span className="muted small">{planned ? Math.round((spent / planned) * 100) : 0}% of plan</span></div>
        <div className="card stat"><span className="muted">Projected month-end</span><b className={projected > planned ? "neg" : "pos"}>{inr(projected)}</b><span className="muted small">at the current pace</span></div>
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
        {base.income > 0 ? <MoneyBar {...bar} /> : <p className="muted">Set your monthly income in Profile to see the split.</p>}
        <p className="muted small">Needs = Bills, Health and Food. Want to buy something big? Plan it under Goals.</p>
      </div>

      <div className={risky.length ? "card warn-card" : "card ok-card"}>
        {risky.length ? (
          <>
            <b>If you keep spending at this pace, {risky.length} categor{risky.length > 1 ? "ies" : "y"} will go over budget:</b>
            <ul>
              {risky.map((r) => (
                <li key={r.category}>
                  {r.category}: {r.status === "over" ? `already ${inr(r.spent - r.planned)} over` : `projected ${inr(r.projected)} vs ${inr(r.planned)}, about ${inr(r.exceedBy)} over`}
                  {r.status === "will_exceed" && `. Staying under needs about ${inr(r.safeDaily)} per day or less.`}
                </li>
              ))}
            </ul>
          </>
        ) : (
          <b>At the current pace you are projected to stay within every budget this month.</b>
        )}
        <p className="muted small">
          Projection = spent so far ÷ days elapsed × days in month. It is an estimate based on past spending, not a guarantee.
          {elapsed < 5 && " Early in the month it is less reliable."}
          {profile.monthlyIncome > 0 && ` Projected spend is ${Math.round((projected / profile.monthlyIncome) * 100)}% of your monthly income.`}
        </p>
      </div>

      <div className="card">
        <h3>Planned vs spent vs projected</h3>
        <ResponsiveContainer width="100%" height={280}>
          <BarChart data={chart}>
            <CartesianGrid stroke="#2b3157" strokeDasharray="3 3" />
            <XAxis dataKey="name" stroke="#9aa0c3" fontSize={12} />
            <YAxis stroke="#9aa0c3" fontSize={12} />
            <Tooltip formatter={(v) => inr(v)} contentStyle={{ background: "#1f2440", border: "1px solid #2b3157", borderRadius: 8 }} cursor={{ fill: "#ffffff10" }} />
            <Legend />
            <Bar dataKey="Planned" fill="#6c7bff" radius={[4, 4, 0, 0]} />
            <Bar dataKey="Spent" fill="#34d399" radius={[4, 4, 0, 0]} />
            <Bar dataKey="Projected" fill="#fbbf24" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="card">
        <div className="row between"><h3>By category</h3><button className="btn ghost" onClick={() => setPage("profile")}>Edit budget limits</button></div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Category</th><th>Planned</th><th>Spent</th><th>Used</th><th>Per day so far</th><th>Projected</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.category}>
                  <td>{r.category}</td>
                  <td>{inr(r.planned)}</td>
                  <td>{inr(r.spent)}</td>
                  <td style={{ minWidth: 140 }}>
                    <div className="bar"><div className={r.pct >= 100 ? "fill over" : r.pct >= 80 ? "fill warn" : "fill"} style={{ width: `${Math.min(100, r.pct)}%` }} /></div>
                    <span className="muted small">{Math.round(r.pct)}%</span>
                  </td>
                  <td>{inr(r.dailyRate)}</td>
                  <td className={r.projected > r.planned ? "neg" : ""}>{inr(r.projected)}</td>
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
