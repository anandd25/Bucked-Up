import React, { useState } from "react";
import { SUB_GROUPS, SUB_SUGGESTIONS } from "../data/mock.js";
import { CHANNELS, advanceDue, categorize, daysUntilISO, detectRecurring, getRemind, inr, remindDate, todayISO } from "../lib/finance.js";

const GROUP_NOTE = {
  Needs: "Essentials such as LPG, water, electricity",
  Entertainment: "Streaming and leisure such as Netflix, Spotify",
  Finance: "Card payments, EMIs, insurance",
  Other: "Everything else",
};
const groupFromCategory = (c) => (c === "Entertainment" ? "Entertainment" : c === "Bills" ? "Needs" : "Other");
const DAYS = [0, 1, 2, 3, 5, 7, 14];

export default function Subscriptions({ subs, setSubs, txns }) {
  const blank = { name: "", amount: "", cycle: "Monthly", nextDue: "", kind: "bill", group: "Needs", daysBefore: 3, channel: "in_app" };
  const [f, setF] = useState(blank);
  const recurring = detectRecurring(txns).filter((r) => !subs.some((s) => s.name.toLowerCase().includes(r.merchant.toLowerCase())));
  const today = todayISO();

  const add = (e) => {
    e.preventDefault();
    if (!f.name || !f.amount || !f.nextDue) return;
    const { daysBefore, channel, ...rest } = f;
    setSubs([...subs, { ...rest, id: `s${Date.now()}`, amount: Number(f.amount), autoDetected: false, remind: { enabled: true, daysBefore: Number(daysBefore), channel } }]);
    setF({ ...f, name: "", amount: "", nextDue: "" });
  };
  const track = (r) => {
    const group = groupFromCategory(categorize(r.merchant));
    const due = new Date(Date.now() + 7 * 864e5).toISOString().slice(0, 10);
    setSubs([...subs, { id: `s${Date.now()}`, name: r.merchant, group, amount: r.amount, cycle: "Monthly", nextDue: due, kind: "subscription", autoDetected: true }]);
  };
  const markPaid = (id) => setSubs(subs.map((s) => (s.id === id ? { ...s, nextDue: advanceDue(s) } : s)));
  const setRemind = (id, patch) => setSubs(subs.map((s) => (s.id === id ? { ...s, remind: { ...getRemind(s), ...patch } } : s)));

  const monthly = subs.filter((s) => s.cycle === "Monthly").reduce((t, s) => t + s.amount, 0);
  const schedule = subs.filter((s) => getRemind(s).enabled).sort((a, b) => remindDate(a).localeCompare(remindDate(b)));
  const dueSoon = subs.filter((s) => daysUntilISO(s.nextDue) <= 7).length;

  return (
    <div className="stack">
      <div className="grid4">
        <div className="card stat"><span className="muted">Tracked items</span><b>{subs.length}</b></div>
        <div className="card stat"><span className="muted">Monthly commitments</span><b>{inr(monthly)}</b></div>
        <div className="card stat"><span className="muted">Due within 7 days</span><b>{dueSoon}</b></div>
        <div className="card stat"><span className="muted">Reminders scheduled</span><b>{schedule.length}</b></div>
      </div>

      <div className="card">
        <h3>Reminder schedule</h3>
        <p className="muted small">
          Reminders appear in the Alerts panel on the reminder date. Email, SMS and push are saved as your preference and are sent once the backend scheduler is connected.
        </p>
        {schedule.map((s) => {
          const rd = remindDate(s);
          const state = daysUntilISO(s.nextDue) < 0 ? "overdue" : rd <= today ? "due now" : "scheduled";
          return (
            <div key={s.id} className="list-row">
              <span><b>{s.name}</b> <span className="muted small">due {s.nextDue}</span></span>
              <span className="row">
                <span className="muted small">Remind {rd} via {CHANNELS[getRemind(s).channel]}</span>
                <span className={state === "scheduled" ? "pill gray" : state === "overdue" ? "pill red" : "pill amber"}>{state}</span>
              </span>
            </div>
          );
        })}
        {!schedule.length && <p className="muted">No reminders scheduled.</p>}
      </div>

      {SUB_GROUPS.map((g) => {
        const items = subs.filter((s) => (s.group || "Other") === g).sort((a, b) => a.nextDue.localeCompare(b.nextDue));
        if (!items.length) return null;
        return (
          <div className="card" key={g}>
            <div className="row between">
              <div><h3>{g}</h3><span className="muted small">{GROUP_NOTE[g]}</span></div>
              <b>{inr(items.filter((s) => s.cycle === "Monthly").reduce((t, s) => t + s.amount, 0))}<span className="muted small"> / month</span></b>
            </div>
            {items.map((s) => {
              const d = daysUntilISO(s.nextDue);
              const r = getRemind(s);
              return (
                <div key={s.id} className="list-row">
                  <div>
                    <b>{s.name}</b> <span className="pill gray">{s.kind}</span> {s.autoDetected && <span className="pill green">auto-detected</span>}
                    <div className="muted small">{s.cycle} · {inr(s.amount)} · due {s.nextDue}</div>
                    <div className="row remind-edit">
                      <label className="check"><input type="checkbox" checked={r.enabled} onChange={(e) => setRemind(s.id, { enabled: e.target.checked })} />Remind me</label>
                      <select disabled={!r.enabled} value={r.daysBefore} onChange={(e) => setRemind(s.id, { daysBefore: Number(e.target.value) })}>
                        {DAYS.map((n) => <option key={n} value={n}>{n === 0 ? "On the day" : `${n} day${n > 1 ? "s" : ""} before`}</option>)}
                      </select>
                      <select disabled={!r.enabled} value={r.channel} onChange={(e) => setRemind(s.id, { channel: e.target.value })}>
                        {Object.entries(CHANNELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                      </select>
                    </div>
                  </div>
                  <div className="row">
                    <span className={d < 0 ? "pill red" : d <= 3 ? "pill amber" : "pill gray"}>{d < 0 ? `${-d}d overdue` : d === 0 ? "today" : `in ${d}d`}</span>
                    <button className="btn ghost" onClick={() => markPaid(s.id)} title="Records that you paid it yourself. No payment is made.">Mark as paid</button>
                    <button className="link" onClick={() => setSubs(subs.filter((x) => x.id !== s.id))}>Remove</button>
                  </div>
                </div>
              );
            })}
          </div>
        );
      })}
      {!subs.length && <div className="card muted">Nothing tracked yet.</div>}
      <p className="muted small">Reminders only. This app never initiates payments.</p>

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
        <h3>Add bill, subscription or payment deadline</h3>
        <label>Group
          <select value={f.group} onChange={(e) => setF({ ...f, group: e.target.value })}>{SUB_GROUPS.map((g) => <option key={g}>{g}</option>)}</select>
        </label>
        <label>Name
          <input list="sub-suggest" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder={SUB_SUGGESTIONS[f.group][0] || "Name"} />
          <datalist id="sub-suggest">{SUB_SUGGESTIONS[f.group].map((s) => <option key={s} value={s} />)}</datalist>
        </label>
        <label>Amount (₹)<input type="number" min="0" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} /></label>
        <label>Cycle<select value={f.cycle} onChange={(e) => setF({ ...f, cycle: e.target.value })}><option>Weekly</option><option>Monthly</option><option>Yearly</option></select></label>
        <label>Due date<input type="date" value={f.nextDue} onChange={(e) => setF({ ...f, nextDue: e.target.value })} /></label>
        <label>Type
          <select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="bill">bill</option><option value="subscription">subscription</option><option value="deadline">payment deadline</option></select>
        </label>
        <label>Remind me
          <select value={f.daysBefore} onChange={(e) => setF({ ...f, daysBefore: e.target.value })}>
            {DAYS.map((n) => <option key={n} value={n}>{n === 0 ? "On the day" : `${n} day${n > 1 ? "s" : ""} before`}</option>)}
          </select>
        </label>
        <label>Channel
          <select value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })}>{Object.entries(CHANNELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        </label>
        <button className="btn primary" type="submit">Schedule reminder</button>
      </form>
    </div>
  );
}
