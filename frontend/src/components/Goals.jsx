import React, { useMemo, useState } from "react";
import MoneyBar from "./MoneyBar.jsx";
import Rewards from "./Rewards.jsx";
import { goalCoupon } from "../lib/coupons.js";
import { inr, todayISO, addDaysISO } from "../lib/finance.js";
import { buildSegments, goalMath, planGoals, typicalMonth } from "../lib/planner.js";

const PRESETS = ["Bike", "Mobile", "Laptop", "Trip", "Emergency fund", "Other"];
const SRC = { profile: "from your profile", history: "from your credits", none: "not set" };

function CutTable({ plan }) {
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Category</th><th>Typical / month</th><th>Suggested cut</th><th>New monthly limit</th><th>Cut</th></tr></thead>
        <tbody>
          {plan.cuts.map((c) => (
            <tr key={c.category}>
              <td>{c.category}</td><td>{inr(c.current)}</td>
              <td className="pos">-{inr(c.cut)}</td><td>{inr(c.newAmount)}</td><td>{c.cutPct}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Advice({ plan, base }) {
  if (!plan.remaining) return null;
  if (base.incomeSource === "none") return <p className="error">Set your monthly income in Profile to get a savings plan.</p>;
  if (plan.onTrack)
    return <p className="pos">You need {inr(plan.required)} per month and your surplus is about {inr(plan.free)}. You can fund this without cutting anything.</p>;
  return (
    <div>
      <p>
        You need <b>{inr(plan.required)}</b> per month but your typical surplus is <b>{inr(plan.free)}</b>. That is a gap of <b className="neg">{inr(plan.gap)}</b> a month.
      </p>
      {plan.cuts.length > 0 && <p className="muted">Suggested cuts, spread across categories by how easy they are to trim:</p>}
      {plan.cuts.length > 0 && <CutTable plan={plan} />}
      {plan.shortfall > 0 ? (
        <p className="error">
          Even with these cuts you are still {inr(plan.shortfall)} a month short.
          {plan.earliest && ` The earliest realistic date is about ${plan.earliest}.`} You could also lower the target or add income.
        </p>
      ) : (
        <p className="pos">These cuts cover the gap.</p>
      )}
      {plan.atCurrent && <p className="muted small">With no cuts, your surplus alone reaches these goals around {plan.atCurrent}.</p>}
    </div>
  );
}

export default function Goals({ txns, profile, goals, setGoals, budgets, setBudgets, badges, toast, celebrate, coupons, issueCoupon }) {
  const blank = { name: "", type: "Bike", target: "", saved: "", targetDate: "" };
  const [f, setF] = useState(blank);
  const [add, setAdd] = useState({});
  const [note, setNote] = useState("");

  const base = useMemo(() => typicalMonth(txns, profile), [txns, profile]);
  const plan = useMemo(() => planGoals(goals, base), [goals, base]);

  const draft = Number(f.target) > 0 && f.targetDate && f.name.trim()
    ? { id: "draft", name: f.name, target: Number(f.target), saved: Number(f.saved) || 0, targetDate: f.targetDate }
    : null;
  const draftValid = draft && draft.targetDate > todayISO() && draft.saved < draft.target;
  const preview = useMemo(() => (draftValid ? planGoals([...goals, draft], base) : null), [draftValid, goals, base, f]); // eslint-disable-line

  const afterCuts = { ...base.byCat };
  plan.cuts.forEach((c) => (afterCuts[c.category] = c.newAmount));
  const goalAmt = Math.min(plan.required, plan.free + plan.cutTotal);
  const now = buildSegments(base.byCat, base.income);
  const withPlan = buildSegments(afterCuts, base.income, goalAmt);

  const submit = (e) => {
    e.preventDefault();
    if (!draftValid) return;
    setGoals([...goals, { id: `g${Date.now()}`, name: f.name.trim(), type: f.type, target: draft.target, saved: draft.saved, targetDate: f.targetDate, createdAt: todayISO() }]);
    setF(blank);
    setNote(`Goal "${f.name.trim()}" added.`);
  };
  const contribute = (id) => {
    const v = Number(add[id]);
    const g = goals.find((x) => x.id === id);
    if (!(v > 0) || !g) return;
    const saved = Math.min(g.target, g.saved + v);
    const done = saved >= g.target;
    const was = (g.saved / g.target) * 100;
    const now = (saved / g.target) * 100;
    const milestone = [75, 50, 25].find((m) => was < m && now >= m);
    const updated = { ...g, saved, reachedAt: done ? todayISO() : g.reachedAt };
    setGoals(goals.map((x) => (x.id === id ? updated : x)));
    setAdd({ ...add, [id]: "" });
    if (done) celebrate({ ...updated, coupon: issueCoupon(`goal:${g.id}`, goalCoupon(g.type, g.name)) });
    else if (milestone) toast("🎉", `${milestone}% of "${g.name}" saved`, milestone === 75 ? "Nearly there. Keep going!" : "Great progress. Keep it up!");
    else toast("👍", `Added ${inr(saved - g.saved)} to "${g.name}"`, "");
  };
  const applyCuts = () => {
    setBudgets((b) => ({ ...b, ...Object.fromEntries(plan.cuts.map((c) => [c.category, c.newAmount])) }));
    setNote("Budget limits updated to the suggested amounts. You can change them in Profile.");
  };

  return (
    <div className="stack">
      {note && <div className="success">{note}</div>}

      <div className="grid4">
        <div className="card stat"><span className="muted">Monthly income</span><b>{inr(base.income)}</b><span className="muted small">{SRC[base.incomeSource]}</span></div>
        <div className="card stat"><span className="muted">Typical monthly spend</span><b className="neg">{inr(base.spend)}</b><span className="muted small">last 90 days, one-offs excluded</span></div>
        <div className="card stat"><span className="muted">Monthly surplus</span><b className={base.surplus >= 0 ? "pos" : "neg"}>{inr(base.surplus)}</b></div>
        <div className="card stat"><span className="muted">Needed for goals / month</span><b>{inr(plan.required)}</b><span className="muted small">{goals.length} goal(s)</span></div>
      </div>

      <div className="card">
        <h3>Where your income goes (typical month)</h3>
        {base.income > 0 ? <MoneyBar {...now} /> : <p className="muted">Set your monthly income in Profile to see the split.</p>}
      </div>

      {goals.length > 0 && (
        <div className="card">
          <h3>Plan for your goals</h3>
          <Advice plan={plan} base={base} />
          {plan.remaining > 0 && base.income > 0 && (
            <>
              <h4 className="sub">Your income with the plan applied</h4>
              <MoneyBar {...withPlan} />
              {plan.cuts.length > 0 && (
                <div className="row" style={{ marginTop: 12 }}>
                  <button className="btn primary" onClick={applyCuts}>Apply these as my budget limits</button>
                  <span className="muted small">Only changes your budget limits. Nothing is paid or moved.</span>
                </div>
              )}
            </>
          )}
          <p className="muted small">Estimates based on your past spending. They are not guarantees, and this is not investment advice.</p>
        </div>
      )}

      <div className="goal-grid">
        {plan.items.map((g) => (
          <div key={g.id} className={g.done ? "card goal-won" : "card"}>
            <div className="row between">
              <h3 style={{ margin: 0 }}>{g.done ? "🏆 " : ""}{g.name} <span className="pill gray">{g.type}</span></h3>
              <button className="link" onClick={() => window.confirm(`Delete goal "${g.name}"?`) && setGoals(goals.filter((x) => x.id !== g.id))}>Delete</button>
            </div>
            <div className="bar" style={{ margin: "12px 0 6px" }}><div className="fill" style={{ width: `${g.progress}%` }} /></div>
            <div className="row between"><span>{inr(g.saved)} of {inr(g.target)}</span><span className="muted">{Math.round(g.progress)}%</span></div>
            {g.done ? (
              <div className="row between">
                <span className="pos">Goal reached{g.reachedAt ? ` on ${g.reachedAt}` : ""}. Well done!</span>
                <button className="link" onClick={() => celebrate({ ...g, coupon: coupons.find((c) => c.source === `goal:${g.id}`) })}>Celebrate again</button>
              </div>
            ) : (
              <p className="muted small">
                {g.pastDue ? "Target date has passed. " : `${g.months} month(s) to ${g.targetDate}. `}
                Needs about <b>{inr(g.required)}</b> per month.
              </p>
            )}
            {!g.done && (
              <div className="row">
                <input type="number" min="0" placeholder="Amount saved" value={add[g.id] || ""} onChange={(e) => setAdd({ ...add, [g.id]: e.target.value })} style={{ width: 130 }} />
                <button className="btn ghost" onClick={() => contribute(g.id)}>Add to savings</button>
              </div>
            )}
          </div>
        ))}
      </div>
      {!goals.length && <div className="card muted">No goals yet. Add one below and the copilot will show where to cut.</div>}

      <Rewards badges={badges} goals={goals} />

      <form className="card form-grid" onSubmit={submit}>
        <h3>Add a goal</h3>
        <label>What are you saving for?
          <select value={f.type} onChange={(e) => setF({ ...f, type: e.target.value, name: f.name || (e.target.value === "Other" ? "" : e.target.value) })}>
            {PRESETS.map((p) => <option key={p}>{p}</option>)}
          </select>
        </label>
        <label>Goal name<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Royal Enfield" /></label>
        <label>Target amount (₹)<input type="number" min="1" value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} /></label>
        <label>Already saved (₹)<input type="number" min="0" value={f.saved} onChange={(e) => setF({ ...f, saved: e.target.value })} /></label>
        <label>Buy by<input type="date" min={addDaysISO(todayISO(), 1)} value={f.targetDate} onChange={(e) => setF({ ...f, targetDate: e.target.value })} /></label>
        <button className="btn primary" type="submit" disabled={!draftValid}>Add goal</button>

        {draft && !draftValid && <p className="error full">Pick a future date and make sure the saved amount is below the target.</p>}
        {preview && (
          <div className="full preview">
            <b>Preview: {draft.name}</b>
            <p className="muted small">
              {inr(goalMath(draft).remaining)} to save over {goalMath(draft).months} month(s) is {inr(goalMath(draft).required)} per month.
            </p>
            <Advice plan={preview} base={base} />
            <MoneyBar {...buildSegments(
              Object.fromEntries(Object.entries(base.byCat).map(([k, v]) => [k, v - (preview.cuts.find((c) => c.category === k)?.cut || 0)])),
              base.income,
              Math.min(preview.required, preview.free + preview.cutTotal)
            )} />
          </div>
        )}
      </form>
    </div>
  );
}
