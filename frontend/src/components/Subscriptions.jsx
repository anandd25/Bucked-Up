import React, { useState } from "react";
import { detectRecurring, inr } from "../lib/finance.js";

const daysUntil = (iso) => Math.ceil((new Date(iso) - new Date(new Date().toISOString().slice(0, 10))) / 86400000);

export default function Subscriptions({ subs, setSubs, txns }) {
  const [f, setF] = useState({ name: "", amount: "", cycle: "Monthly", nextDue: "", kind: "bill" });
  const recurring = detectRecurring(txns).filter((r) => !subs.some((s) => s.name.toLowerCase() === r.merchant.toLowerCase()));

  const add = (e) => {
    e.preventDefault();
    if (!f.name || !f.amount || !f.nextDue) return;
    setSubs([...subs, { ...f, id: `s${Date.now()}`, amount: Number(f.amount), autoDetected: false }]);
    setF({ name: "", amount: "", cycle: "Monthly", nextDue: "", kind: "bill" });
  };
  const track = (r) =>
    setSubs([...subs, { id: `s${Date.now()}`, name: r.merchant, amount: r.amount, cycle: "Monthly", nextDue: new Date(Date.now() + 7 * 864e5).toISOString().slice(0, 10), kind: "subscription", autoDetected: true }]);
  const markPaid = (id) => {
    setSubs(subs.map((s) => {
      if (s.id !== id) return s;
      const d = new Date(s.nextDue);
      if (s.cycle === "Weekly") d.setDate(d.getDate() + 7);
      else if (s.cycle === "Yearly") d.setFullYear(d.getFullYear() + 1);
      else d.setMonth(d.getMonth() + 1);
      return { ...s, nextDue: d.toISOString().slice(0, 10) };
    }));
  };

  const sorted = [...subs].sort((a, b) => a.nextDue.localeCompare(b.nextDue));
  const monthly = subs.filter((s) => s.cycle === "Monthly").reduce((t, s) => t + s.amount, 0);

  return (
    <div className="stack">
      <div className="grid4">
        <div className="card stat"><span className="muted">Tracked items</span><b>{subs.length}</b></div>
        <div className="card stat"><span className="muted">Monthly commitments</span><b>{inr(monthly)}</b></div>
        <div className="card stat"><span className="muted">Due in 7 days</span><b>{subs.filter((s) => daysUntil(s.nextDue) <= 7).length}</b></div>
      </div>

      <div className="card">
        <h3>Upcoming</h3>
        {sorted.map((s) => {
          const d = daysUntil(s.nextDue);
          return (
            <div key={s.id} className="list-row">
              <div>
                <b>{s.name}</b> <span className="pill gray">{s.kind}</span> {s.autoDetected && <span className="pill green">auto-detected</span>}
                <div className="muted small">{s.cycle} · {inr(s.amount)} · due {s.nextDue}</div>
              </div>
              <div className="row">
                <span className={d < 0 ? "pill red" : d <= 3 ? "pill amber" : "pill gray"}>{d < 0 ? `${-d}d overdue` : d === 0 ? "today" : `in ${d}d`}</span>
                <button className="btn ghost" onClick={() => markPaid(s.id)} title="Records that you paid it yourself. No payment is made.">Mark as paid</button>
                <button className="link" onClick={() => setSubs(subs.filter((x) => x.id !== s.id))}>Remove</button>
              </div>
            </div>
          );
        })}
        {!subs.length && <p className="muted">Nothing tracked yet.</p>}
        <p className="muted small">Reminders only. This app never initiates payments.</p>
      </div>

      {!!recurring.length && (
        <div className="card">
          <h3>Detected recurring payments</h3>
          {recurring.map((r) => (
            <div key={r.merchant + r.amount} className="list-row">
              <span>{r.merchant} · {inr(r.amount)} · seen {r.occurrences} times</span>
              <button className="btn ghost" onClick={() => track(r)}>Track &amp; remind</button>
            </div>
          ))}
        </div>
      )}

      <form className="card form-grid" onSubmit={add}>
        <h3>Add bill or subscription</h3>
        <label>Name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label>Amount (₹)<input type="number" min="0" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} /></label>
        <label>Cycle<select value={f.cycle} onChange={(e) => setF({ ...f, cycle: e.target.value })}><option>Weekly</option><option>Monthly</option><option>Yearly</option></select></label>
        <label>Next due<input type="date" value={f.nextDue} onChange={(e) => setF({ ...f, nextDue: e.target.value })} /></label>
        <label>Type<select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="bill">bill</option><option value="subscription">subscription</option></select></label>
        <button className="btn primary" type="submit">Add reminder</button>
      </form>
    </div>
  );
}
