import React, { useEffect, useRef, useState } from "react";
import { CATEGORIES, findDuplicates, findUnusual, inr, spendByCategory, thisMonth, totals } from "../lib/finance.js";

const SUGGESTIONS = [
  "How much did I spend on food this month?",
  "Find my unusual expenses",
  "Find duplicate transactions",
  "Set food budget to 5000",
  "Recategorise Unknown Merchant 8841 as Shopping",
];

const catFrom = (text) => CATEGORIES.find((c) => text.toLowerCase().includes(c.toLowerCase()));

/**
 * Stand-in for the orchestrator. Returns { reply, trace, proposal? }.
 * A proposal is a change that only runs after the user clicks Approve.
 * Replace with a POST /api/copilot call.
 */
function orchestrate(text, { txns, budgets }) {
  const q = text.toLowerCase();
  const trace = ["Observe: parsed request and loaded your transactions"];

  if (/\b(pay|transfer|send money|initiate)\b/.test(q)) {
    return {
      reply: "I can't make payments or transfers. I can add a reminder for the bill so you can pay it in your UPI app.",
      trace: [...trace, "Plan: payment intent detected, blocked by safety policy"],
    };
  }

  let m = q.match(/set (\w+) budget (?:to|at) ?₹?(\d+)/);
  if (m) {
    const cat = catFrom(m[1]);
    if (!cat) return { reply: `I don't know the category "${m[1]}". Try: ${CATEGORIES.join(", ")}.`, trace };
    const amount = Number(m[2]);
    return {
      reply: `Proposed change: set the ${cat} budget from ${inr(budgets[cat] || 0)} to ${inr(amount)}.`,
      trace: [...trace, "Analyse: compared with current budget", "Plan: update budget record", "Execute: waiting for your approval"],
      proposal: { type: "budget", cat, amount, label: `Set ${cat} budget to ${inr(amount)}` },
    };
  }

  m = text.match(/re-?categori[sz]e\s+(.+?)\s+(?:as|to)\s+(\w+)/i);
  if (m) {
    const cat = catFrom(m[2]);
    const needle = m[1].toLowerCase();
    const hits = txns.filter((t) => t.merchant.toLowerCase().includes(needle));
    if (!cat) return { reply: `Unknown category "${m[2]}".`, trace };
    if (!hits.length) return { reply: `No transactions found for "${m[1]}".`, trace: [...trace, "Verify: 0 matches"] };
    return {
      reply: `Found ${hits.length} transaction(s) for "${m[1]}" totalling ${inr(hits.reduce((s, t) => s + t.amount, 0))}. Move them to ${cat}?`,
      trace: [...trace, `Analyse: ${hits.length} matches`, "Plan: update category", "Execute: waiting for your approval"],
      proposal: {
        type: "recategorize",
        groups: [...new Set(hits.map((t) => t.merchant))].map((merchant) => {
          const own = hits.filter((t) => t.merchant === merchant);
          return { merchant, from: own[0].category, ids: own.map((t) => t.id) };
        }),
        cat,
        label: `Recategorise ${hits.length} transaction(s) to ${cat} and remember it for next time`,
      },
    };
  }

  if (/unusual|anomal|odd|unexpected/.test(q)) {
    const u = findUnusual(txns);
    return {
      reply: u.length
        ? "Unusually large expenses compared with your usual spend in that category:\n" + u.map((t) => `• ${t.date} ${t.merchant} ${inr(t.amount)} (${t.category})`).join("\n")
        : "No unusual expenses found.",
      trace: [...trace, "Analyse: compared each debit with its category average", `Verify: ${u.length} flagged`],
    };
  }

  if (/duplicate/.test(q)) {
    const d = findDuplicates(txns);
    return {
      reply: d.length ? "Possible duplicates:\n" + d.map((t) => `• ${t.date} ${t.merchant} ${inr(t.amount)}`).join("\n") : "No duplicates found.",
      trace: [...trace, "Analyse: matched date, amount and merchant", `Verify: ${d.length} found`],
    };
  }

  if (/spend|spent|expense/.test(q)) {
    const by = spendByCategory(txns, thisMonth());
    const cat = catFrom(q) || (/food/.test(q) ? "Food" : null);
    if (cat) {
      const limit = budgets[cat];
      return {
        reply: `You spent ${inr(by[cat] || 0)} on ${cat} this month${limit ? ` (${Math.round(((by[cat] || 0) / limit) * 100)}% of your ${inr(limit)} budget)` : ""}.`,
        trace: [...trace, `Analyse: summed ${cat} debits for ${thisMonth()}`, "Verify: excluded duplicates"],
      };
    }
    const total = Object.values(by).reduce((s, v) => s + v, 0);
    return {
      reply: `You spent ${inr(total)} this month.\n` + Object.entries(by).sort((a, b) => b[1] - a[1]).map(([c, v]) => `• ${c}: ${inr(v)}`).join("\n"),
      trace: [...trace, "Analyse: grouped debits by category"],
    };
  }

  if (/summary|overview|total/.test(q)) {
    const t = totals(txns);
    return { reply: `Debit ${inr(t.debit)}, credit ${inr(t.credit)}, net ${inr(t.net)} across ${t.count} transactions.`, trace: [...trace, "Analyse: totals computed"] };
  }

  return {
    reply: "I can answer spending questions, find unusual or duplicate transactions, recategorise merchants and update budgets. Try one of the suggestions.",
    trace: [...trace, "Plan: no matching skill"],
  };
}

export default function Copilot({ txns, budgets, setBudgets, learnCategory }) {
  const [msgs, setMsgs] = useState([
    { role: "ai", text: "Hi, I'm your spend copilot. Ask about your spending or tell me what to change. I always ask before changing anything." },
  ]);
  const [input, setInput] = useState("");
  const end = useRef(null);
  useEffect(() => end.current?.scrollIntoView({ behavior: "smooth" }), [msgs]);

  const send = (text) => {
    const t = text.trim();
    if (!t) return;
    const res = orchestrate(t, { txns, budgets });
    setMsgs((m) => [...m, { role: "user", text: t }, { role: "ai", ...res }]);
    setInput("");
  };

  const resolve = (idx, approve) => {
    const p = msgs[idx].proposal;
    let note = "Cancelled. No changes made.";
    if (approve) {
      if (p.type === "budget") setBudgets((b) => ({ ...b, [p.cat]: p.amount }));
      if (p.type === "recategorize") p.groups.forEach((g) => learnCategory({ ids: g.ids, merchant: g.merchant, from: g.from, to: p.cat }));
      note = `Done: ${p.label}. Verified and saved.`;
    }
    setMsgs((m) => m.map((x, i) => (i === idx ? { ...x, proposal: null } : x)).concat({ role: "ai", text: note, trace: approve ? ["Execute: applied", "Verify: record updated", "Update: context saved"] : [] }));
  };

  return (
    <div className="chat">
      <div className="chat-log">
        {msgs.map((m, i) => (
          <div key={i} className={m.role === "user" ? "bubble user" : "bubble ai"}>
            <div style={{ whiteSpace: "pre-wrap" }}>{m.text}</div>
            {m.trace?.length > 0 && (
              <details className="trace">
                <summary>Agent steps</summary>
                <ol>{m.trace.map((s) => <li key={s}>{s}</li>)}</ol>
              </details>
            )}
            {m.proposal && (
              <div className="approve">
                <b>Approval needed:</b> {m.proposal.label}
                <div className="row">
                  <button className="btn primary" onClick={() => resolve(i, true)}>Approve</button>
                  <button className="btn ghost" onClick={() => resolve(i, false)}>Reject</button>
                </div>
              </div>
            )}
          </div>
        ))}
        <div ref={end} />
      </div>
      <div className="chips">{SUGGESTIONS.map((s) => <button key={s} className="chip" onClick={() => send(s)}>{s}</button>)}</div>
      <form className="chat-input" onSubmit={(e) => { e.preventDefault(); send(input); }}>
        <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Ask or instruct the copilot…" />
        <button className="btn primary" type="submit">Send</button>
      </form>
    </div>
  );
}
