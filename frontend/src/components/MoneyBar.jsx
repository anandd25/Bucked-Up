import React from "react";
import { inr } from "../lib/finance.js";

/** Horizontal stacked bar with a table of the same split. segs: [{ label, amount, color }]. total = full width in rupees. */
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
      <div className="table-wrap">
        <table className="split-table">
          <thead><tr><th>Category</th><th>Amount</th><th>Share</th></tr></thead>
          <tbody>
            {segs.map((s) => (
              <tr key={s.label}>
                <td><i className="split-dot" style={{ background: s.color }} />{s.label}</td>
                <td>{inr(s.amount)}</td>
                <td>{((s.amount / total) * 100).toFixed(0)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {over > 0 && <p className="error">Spending exceeds income by {inr(over)}.</p>}
    </div>
  );
}
