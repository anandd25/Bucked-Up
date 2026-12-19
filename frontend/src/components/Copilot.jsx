import React, { useEffect, useRef, useState } from "react";
import { Icon } from "../lib/icons.jsx";
import { api } from "../lib/api.js";
import { inr } from "../lib/finance.js";
import SlideToConfirm from "./SlideToConfirm.jsx";

// Agents that did real work for an answer (the orchestrator and plain conversation are left out).
const SKIP_AGENTS = new Set(["orchestrator", "conversation", "guardrail"]);
const agentsOf = (steps) => [...new Set((steps || []).map((s) => s?.agent).filter((a) => typeof a === "string" && a && !SKIP_AGENTS.has(a)))];
const shortDate = (d) => {
  if (typeof d !== "string" || !/^\d{4}-\d{2}-\d{2}/.test(d)) return "";
  return new Date(`${d.slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
};

/** Rows the agents retrieved from the database, shown under the reply. */
function ResultTable({ table }) {
  const rows = Array.isArray(table?.rows) ? table.rows : [];
  if (!rows.length) return null;
  return (
    <div className="chat-results">
      <div className="muted small">{typeof table.title === "string" ? table.title : "Results"}</div>
      <table>
        <tbody>
          {rows.slice(0, 10).map((r, i) => (
            <tr key={r.id || i}>
              <td className="muted small">{shortDate(r.date)}</td>
              <td>
                {String(r.merchant ?? "")}
                {r.category && <div className="muted small">{String(r.category)}{r.reason ? ` · ${String(r.reason)}` : ""}</div>}
              </td>
              <td className={r.direction === "credit" ? "pos" : "neg"} style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                {r.direction === "credit" ? "+" : "-"}{inr(Number(r.amount) || 0)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > 10 && <div className="muted small">+{rows.length - 10} more</div>}
    </div>
  );
}

const stepText = (s) => (s && typeof s === "object" ? `${s.agent ?? ""}: ${s.step ?? ""}${s.detail ? ` (${s.detail})` : ""}` : String(s ?? ""));
const asText = (v, fallback) => (typeof v === "string" && v.trim() ? v : v == null || v === "" ? fallback : typeof v === "object" ? JSON.stringify(v) : String(v));

/**
 * Chat with the backend orchestrator. The server answers with numbers it computed itself and, when a change is useful,
 * returns proposals. Nothing changes until the user approves a proposal here.
 */
export default function Copilot({ refreshAll }) {
  const [msgs, setMsgs] = useState([
    { role: "ai", text: "Hi, I'm your spend copilot. Ask about your spending or tell me what to change. I always ask before changing anything." },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  // Groq health as the server reports it: { configured, ok, issue }. Shown as a banner when the AI model is off or failing.
  const [llm, setLlm] = useState(null);
  const end = useRef(null);
  useEffect(() => {
    api.copilotStatus().then((r) => setLlm(r?.llm || null)).catch(() => {});
  }, []);
  // Block body on purpose: newer browsers make scrollIntoView return a Promise, and React would call it as a cleanup function.
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgs, busy]);

  const send = async (text) => {
    const t = text.trim();
    if (!t || busy) return;
    // The last few turns go along so follow-ups like "and travel?" or "why?" make sense. The welcome line is skipped.
    const history = msgs
      .slice(1)
      .filter((m) => typeof m.text === "string" && m.text.trim() && !m.error)
      .slice(-10)
      .map((m) => ({ role: m.role === "user" ? "user" : "assistant", text: m.text.slice(0, 2000) }));
    setMsgs((m) => [...m, { role: "user", text: t }]);
    setInput("");
    setBusy(true);
    try {
      const res = await api.chat(t, history);
      if (!res || typeof res !== "object") throw new Error("The server sent an empty reply. Check that VITE_API_URL points to the backend, not this website.");
      const info = res.llm && typeof res.llm === "object" ? res.llm : null;
      if (info) setLlm({ configured: !!info.configured, ok: !info.issue, issue: typeof info.issue === "string" ? info.issue : null, recovered: !!info.recovered });
      setMsgs((m) => [
        ...m,
        {
          role: "ai",
          // "no answer" replies stay out of the history sent with later questions
          error: res.mode === "unavailable" || res.mode === "unverified",
          text: asText(res.reply, "The copilot returned no text. Please try again."),
          trace: Array.isArray(res.steps) ? res.steps.map(stepText) : [],
          agents: Array.isArray(res.steps) ? agentsOf(res.steps) : [],
          // per-answer note only when Groq is set up but failed on this message (the "not configured" case is the banner)
          llmIssue: info?.configured && typeof info.issue === "string" ? info.issue : null,
          results: Array.isArray(res.results) ? res.results.filter((t) => t && Array.isArray(t.rows) && t.rows.length) : [],
          proposals: Array.isArray(res.proposals) ? res.proposals.filter((p) => p && p.id && p.status === "pending") : [],
        },
      ]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "ai", error: true, text: asText(e?.message, "Something went wrong. Please try again.") }]);
    } finally {
      setBusy(false);
    }
  };

  const decide = async (msgIdx, proposal, approve) => {
    setBusy(true);
    let note;
    try {
      const res = approve ? await api.approveProposal(proposal.id) : await api.rejectProposal(proposal.id);
      if (!approve) note = "Cancelled. No changes made.";
      else if (res?.status === "applied") note = `Done: ${asText(proposal.reason, "change applied")}. Verified and saved.`;
      else note = "I couldn't apply that change safely, so nothing was changed.";
      if (approve) await refreshAll();
    } catch (e) {
      note = asText(e?.message, "Something went wrong. Please try again.");
    }
    setMsgs((m) =>
      m.map((x, i) => (i === msgIdx ? { ...x, proposals: x.proposals.filter((p) => p.id !== proposal.id) } : x)).concat({ role: "ai", text: note })
    );
    setBusy(false);
  };

  return (
    <div className="chat">
      {llm && (!llm.configured || llm.issue) && (
        <div className="llm-warn" role="status">
          <Icon name="bell" size={16} />
          <div>
            <b>{llm.configured ? (llm.recovered ? "AI model fallback" : "AI model issue") : "AI model off"}</b>
            <div>
              {llm.issue || "No AI model is configured on the server."}
            </div>
          </div>
        </div>
      )}
      <div className="chat-log">
        {msgs.map((m, i) => (
          <div key={i} className={m.role === "user" ? "bubble user" : "bubble ai"}>
            <div style={{ whiteSpace: "pre-wrap" }}>{asText(m.text, "")}</div>
            {m.results?.map((t, j) => <ResultTable key={j} table={t} />)}
            {m.llmIssue && <div className="llm-warn"><b>AI model:</b> {m.llmIssue}</div>}
            {m.trace?.length > 0 && (
              <details className="trace">
                <summary>{m.agents?.length ? `Agents: ${m.agents.join(" · ")}` : "Agent steps"}</summary>
                <ol>{m.trace.map((s, j) => <li key={j}>{s}</li>)}</ol>
              </details>
            )}
            {m.proposals?.map((p) => (
              <div key={p.id} className="approve">
                <b>Approval needed:</b> {asText(p.reason, p.type)}
                <div className="row">
                  <SlideToConfirm label="Slide to approve" doneLabel="Applying…" busy={busy} onConfirm={() => decide(i, p, true)} />
                  <button className="btn ghost sm" disabled={busy} onClick={() => decide(i, p, false)}>Reject</button>
                </div>
              </div>
            ))}
          </div>
        ))}
        {busy && <div className="bubble ai muted">Thinking…</div>}
        <div ref={end} />
      </div>
      <form className="chat-input" onSubmit={(e) => { e.preventDefault(); send(input); }}>
        <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Ask the copilot…" />
        <button className="send-btn" type="submit" disabled={!input.trim() || busy} aria-label="Send" title="Send">
          <Icon name="send" size={18} />
        </button>
      </form>
    </div>
  );
}
