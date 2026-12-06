import React from "react";
import { inr } from "../lib/finance.js";

/** Horizontal stacked bar. segs: [{ label, detail, amount, color }]. total = full width in rupees. */
export default function MoneyBar({ segs, total, over = 0 }) {
  return (
    <div>
      <div className="money-bar" role="img" aria-label="Income split">
        {segs.map((s) => {
          const pct = (s.amount / total) * 100;
          return (
            <div key={s.label} className="money-seg" style={{ width: `${pct}%`, background: s.color }} title={`${s.label}: ${inr(s.amount)} (${pct.toFixed(1)}%)`}>
              {pct >= 7 && <span>{Math.round(pct)}%</span>}
            </div>
          );
        })}
      </div>
      <div className="money-legend">
        {segs.map((s) => (
          <span key={s.label} className="legend-item">
            <i style={{ background: s.color }} />
            <b>{s.label}</b> {inr(s.amount)} · {((s.amount / total) * 100).toFixed(0)}%
          </span>
        ))}
      </div>
      {over > 0 && <p className="error">Spending exceeds income by {inr(over)}, so there is no surplus.</p>}
    </div>
  );
}
