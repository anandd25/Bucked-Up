import React, { useState } from "react";
import { ALERT_TYPES, groupForCategory } from "../lib/alerts.js";
import { advanceDue, inr } from "../lib/finance.js";

const SEV_CLS = { high: "red", medium: "amber", low: "gray" };
const LABELS = {
  markDup: "Mark extra copies as duplicate",
  viewTxns: "Open Transaction Table",
  track: "Track & remind",
  viewBudgets: "View budgets",
  editBudget: "Edit budget limit",
  paid: "I paid it, mark as paid",
  openSubs: "Open Subscriptions & Bills",
};

export default function Alerts({ alertList, dismissed, setDismissed, setTxns, subs, setSubs, setPage }) {
  const [type, setType] = useState("all");
  const [showDismissed, setShowDismissed] = useState(false);
  const [selId, setSelId] = useState(null);
  const [note, setNote] = useState("");

  const isDismissed = (a) => dismissed.includes(a.id);
  const open = alertList.filter((a) => !isDismissed(a));
  const pool = showDismissed ? alertList.filter(isDismissed) : open;
  const list = pool.filter((a) => type === "all" || a.type === type);
  const sel = alertList.find((a) => a.id === selId);
  const count = (t) => open.filter((a) => t === "all" || a.type === t).length;

  const dismiss = (a) => { setDismissed((d) => [...d, a.id]); setSelId(null); setNote("Alert dismissed."); };
  const restore = (a) => { setDismissed((d) => d.filter((x) => x !== a.id)); setNote("Alert restored."); };

  const run = (a, key) => {
    if (key === "markDup") {
      const sorted = [...a.evidence].sort((x, y) => x.id.localeCompare(y.id));
      const extras = sorted.slice(1).map((t) => t.id);
      setTxns((all) => all.map((t) => (extras.includes(t.id) ? { ...t, status: "duplicate", flags: [...(t.flags || []), "duplicate"] } : t)));
      setNote(`Marked ${extras.length} transaction(s) as duplicate. They no longer count in totals.`);
      setSelId(null);
    } else if (key === "track") {
      const due = new Date(Date.now() + 7 * 864e5).toISOString().slice(0, 10);
      setSubs((s) => [...s, { id: `s${Date.now()}`, name: a.data.merchant, group: groupForCategory(a.data.category), amount: a.data.amount, cycle: "Monthly", nextDue: due, kind: "subscription", autoDetected: true }]);
      setNote(`Now tracking ${a.data.merchant}. A reminder is scheduled.`);
      setSelId(null);
    } else if (key === "paid") {
      setSubs((all) => all.map((s) => (s.id === a.data.subId ? { ...s, nextDue: advanceDue(s) } : s)));
      setNote("Recorded as paid by you. The next reminder is scheduled. No payment was made by this app.");
      setSelId(null);
    } else if (key === "viewTxns") setPage("table");
    else if (key === "viewBudgets") setPage("budgets");
    else if (key === "editBudget") setPage("profile");
    else if (key === "openSubs") setPage("subs");
  };

  return (
    <div className="stack">
      {note && <div className="success">{note}</div>}
      <div className="card">
        <div className="row between">
          <div className="row">
            {["all", ...Object.keys(ALERT_TYPES)].map((t) => (
              <button key={t} className={type === t ? "chip active-chip" : "chip"} onClick={() => setType(t)}>
                {t === "all" ? "All" : ALERT_TYPES[t]} ({count(t)})
              </button>
            ))}
          </div>
          <label className="check">
            <input type="checkbox" checked={showDismissed} onChange={(e) => { setShowDismissed(e.target.checked); setSelId(null); }} />
            Show dismissed
          </label>
        </div>
      </div>

      <div className="alerts-layout">
        <div className="card alert-list">
          {!list.length && <p className="muted">{showDismissed ? "No dismissed alerts." : "No alerts. Your spending looks normal."}</p>}
          {list.map((a) => (
            <button key={a.id} className={a.id === selId ? "alert-row selected" : "alert-row"} onClick={() => { setSelId(a.id); setNote(""); }}>
              <span className={`dot ${SEV_CLS[a.severity]}`} />
              <span className="alert-text">
                <b>{a.title}</b>
                <span className="muted small">{a.summary}</span>
              </span>
              <span className="pill gray">{ALERT_TYPES[a.type]}</span>
            </button>
          ))}
        </div>

        <div className="card alert-detail">
          {!sel && <p className="muted">Select an alert to see why it was raised and what you can do.</p>}
          {sel && (
            <>
              <div className="row">
                <span className={`pill ${SEV_CLS[sel.severity]}`}>{sel.severity} priority</span>
                <span className="pill gray">{ALERT_TYPES[sel.type]}</span>
                <span className="muted small">{sel.date}</span>
              </div>
              <h3 style={{ marginTop: 10 }}>{sel.title}</h3>
              <p>{sel.summary}</p>

              <div className="grid4">
                {sel.stats.map((s) => (
                  <div key={s.label} className="card stat"><span className="muted small">{s.label}</span><b style={{ fontSize: 17 }}>{s.value}</b></div>
                ))}
              </div>

              <h4>Why this was flagged</h4>
              <ul className="explain">{sel.explain.map((e) => <li key={e}>{e}</li>)}</ul>

              {sel.evidence.length > 0 && (
                <>
                  <h4>Related transactions</h4>
                  <div className="table-wrap short">
                    <table>
                      <thead><tr><th>Date</th><th>Merchant</th><th>Category</th><th>Amount</th></tr></thead>
                      <tbody>
                        {sel.evidence.map((t) => (
                          <tr key={t.id}><td>{t.date}</td><td>{t.merchant}</td><td>{t.category}</td><td className="neg">{inr(t.amount)}</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}

              <div className="row" style={{ marginTop: 12 }}>
                {isDismissed(sel) ? (
                  <button className="btn ghost" onClick={() => restore(sel)}>Restore alert</button>
                ) : (
                  <>
                    {sel.actions.map((k, i) => (
                      <button key={k} className={i === 0 ? "btn primary" : "btn ghost"} onClick={() => run(sel, k)}>{LABELS[k]}</button>
                    ))}
                    <button className="btn ghost" onClick={() => dismiss(sel)}>{["unusual", "unexpected"].includes(sel.type) ? "It's expected, dismiss" : "Dismiss"}</button>
                  </>
                )}
              </div>
              {sel.type === "duplicate" && <p className="muted small">Nothing is deleted. Duplicates stay in the table with a duplicate tag.</p>}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
