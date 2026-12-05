import React, { useState } from "react";
import { inr, totals, spendByCategory, thisMonth } from "../lib/finance.js";

function periodFilter(txns, period) {
  const now = new Date();
  const start = new Date(now);
  if (period === "daily") start.setHours(0, 0, 0, 0);
  else if (period === "weekly") start.setDate(now.getDate() - 6);
  else start.setDate(1);
  const s = start.toISOString().slice(0, 10);
  return txns.filter((t) => t.date >= s);
}

export default function Summary({ txns, budgets, profile }) {
  const [period, setPeriod] = useState("monthly");
  const all = totals(txns);
  const p = totals(periodFilter(txns, period));
  const byCat = spendByCategory(txns);
  const maxCat = Math.max(1, ...Object.values(byCat));
  const monthSpend = Object.values(byCat).reduce((s, v) => s + v, 0);

  return (
    <div className="stack">
      <div className="grid4">
        <div className="card stat"><span className="muted">Total transactions</span><b>{all.count}</b></div>
        <div className="card stat"><span className="muted">Total debit</span><b className="neg">{inr(all.debit)}</b></div>
        <div className="card stat"><span className="muted">Total credit</span><b className="pos">{inr(all.credit)}</b></div>
        <div className="card stat"><span className="muted">Net</span><b className={all.net >= 0 ? "pos" : "neg"}>{inr(all.net)}</b></div>
      </div>

      <div className="card">
        <div className="row between">
          <h3>Spending summary</h3>
          <div className="tabs">
            {["daily", "weekly", "monthly"].map((x) => (
              <button key={x} className={period === x ? "tab active" : "tab"} onClick={() => setPeriod(x)}>{x}</button>
            ))}
          </div>
        </div>
        <div className="grid4">
          <div><span className="muted">Spent</span><div className="big neg">{inr(p.debit)}</div></div>
          <div><span className="muted">Received</span><div className="big pos">{inr(p.credit)}</div></div>
          <div><span className="muted">Transactions</span><div className="big">{p.count}</div></div>
          <div>
            <span className="muted">Income used (this month)</span>
            <div className="big">{profile.monthlyIncome ? `${Math.round((monthSpend / profile.monthlyIncome) * 100)}%` : "Set income"}</div>
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Budget utilisation ({thisMonth()})</h3>
        {Object.entries(budgets).map(([cat, limit]) => {
          const spent = byCat[cat] || 0;
          const pct = limit ? (spent / limit) * 100 : 0;
          const warn = pct >= (profile.alertThreshold || 80);
          return (
            <div key={cat} className="bar-row">
              <span className="bar-label">{cat}</span>
              <div className="bar"><div className={pct >= 100 ? "fill over" : warn ? "fill warn" : "fill"} style={{ width: `${Math.min(100, pct)}%` }} /></div>
              <span className="bar-val">{inr(spent)} / {inr(limit)}</span>
              {warn && <span className={pct >= 100 ? "pill red" : "pill amber"}>{pct >= 100 ? "Over" : "Near limit"}</span>}
            </div>
          );
        })}
      </div>

      <div className="card">
        <h3>Spend by category (this month)</h3>
        {Object.entries(byCat).sort((a, b) => b[1] - a[1]).map(([cat, v]) => (
          <div key={cat} className="bar-row">
            <span className="bar-label">{cat}</span>
            <div className="bar"><div className="fill alt" style={{ width: `${(v / maxCat) * 100}%` }} /></div>
            <span className="bar-val">{inr(v)}</span>
          </div>
        ))}
        {!Object.keys(byCat).length && <p className="muted">No spending recorded this month.</p>}
      </div>
    </div>
  );
}
