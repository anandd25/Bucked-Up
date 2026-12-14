import React, { useEffect, useRef, useState } from "react";
import { Icon } from "../lib/icons.jsx";
import { api } from "../lib/api.js";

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
  const end = useRef(null);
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
      setMsgs((m) => [
        ...m,
        {
          role: "ai",
          text: asText(res.reply, "The copilot returned no text. Please try again."),
          trace: Array.isArray(res.steps) ? res.steps.map(stepText) : [],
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
      <div className="chat-log">
        {msgs.map((m, i) => (
          <div key={i} className={m.role === "user" ? "bubble user" : "bubble ai"}>
            <div style={{ whiteSpace: "pre-wrap" }}>{asText(m.text, "")}</div>
            {m.trace?.length > 0 && (
              <details className="trace">
                <summary>Agent steps</summary>
                <ol>{m.trace.map((s, j) => <li key={j}>{s}</li>)}</ol>
              </details>
            )}
            {m.proposals?.map((p) => (
              <div key={p.id} className="approve">
                <b>Approval needed:</b> {asText(p.reason, p.type)}
                <div className="row">
                  <button className="btn primary" disabled={busy} onClick={() => decide(i, p, true)}>Approve</button>
                  <button className="btn ghost" disabled={busy} onClick={() => decide(i, p, false)}>Reject</button>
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
