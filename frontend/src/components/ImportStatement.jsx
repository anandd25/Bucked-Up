import React, { useRef, useState } from "react";
import { CATEGORIES, inr, markDuplicates, parseStatement, detectRecurring, findUnusual } from "../lib/finance.js";

const STEPS = ["Observe", "Analyse", "Plan", "Execute", "Verify", "Update"];

export default function ImportStatement({ txns, setTxns, imports, setImports, setPage, rules, setRules, setCorrections }) {
  const ref = useRef(null);
  const [draft, setDraft] = useState(null); // { fileName, rows, errors, insights, step }
  const [msg, setMsg] = useState("");

  const onFile = async (file) => {
    if (!file) return;
    setMsg("");
    if (!/\.(csv|txt)$/i.test(file.name)) {
      setDraft({ fileName: file.name, rows: [], errors: ["Only CSV files are supported in this build. PDF/Excel need the backend parser."], step: 0 });
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setDraft({ fileName: file.name, rows: [], errors: ["File is larger than 5 MB."], step: 0 });
      return;
    }
    const text = await file.text();
    const { rows, errors } = parseStatement(text, file.name, rules); // Observe
    const checked = markDuplicates(rows, txns); // Analyse
    const insights = {
      total: checked.length,
      duplicates: checked.filter((r) => r.status === "duplicate").length,
      review: checked.filter((r) => r.status === "needs_review").length,
      unusual: findUnusual([...txns, ...checked]).filter((t) => checked.some((c) => c.id === t.id)).length,
      recurring: detectRecurring([...txns, ...checked]).length,
      debit: checked.filter((r) => r.type === "debit" && r.status !== "duplicate").reduce((s, r) => s + r.amount, 0),
      credit: checked.filter((r) => r.type === "credit" && r.status !== "duplicate").reduce((s, r) => s + r.amount, 0),
    };
    setDraft({ fileName: file.name, rows: checked, errors, insights, step: 2 }); // Plan: wait for user
  };

  const setCat = (id, category) =>
    setDraft((d) => ({ ...d, rows: d.rows.map((r) => (r.id === id ? { ...r, category, status: r.status === "needs_review" ? "ok" : r.status } : r)) }));
  const toggleSkip = (id) =>
    setDraft((d) => ({ ...d, rows: d.rows.map((r) => (r.id === id ? { ...r, status: r.status === "duplicate" ? "ok" : "duplicate" } : r)) }));

  const commit = () => {
    const toAdd = draft.rows.filter((r) => r.status !== "duplicate"); // Execute
    // Categories the user changed during review are saved as corrections the AI learns from.
    const changed = toAdd.filter((r) => r.category !== r.autoCategory);
    const merchants = [...new Set(changed.map((r) => r.merchant))];
    if (merchants.length) {
      const now = new Date().toISOString();
      setRules((rs) => [
        ...rs.filter((x) => !merchants.some((m) => m.toLowerCase() === x.pattern)),
        ...merchants.map((m) => ({ pattern: m.toLowerCase(), category: changed.find((r) => r.merchant === m).category, updatedAt: now })),
      ]);
      setCorrections((cs) => [
        ...merchants.map((m) => {
          const rows = changed.filter((r) => r.merchant === m);
          return { id: `c${Date.now()}${m}`, merchant: m, from: rows[0].autoCategory, to: rows[0].category, count: rows.length, at: now };
        }),
        ...cs,
      ]);
    }
    setTxns((t) => [...toAdd.map((r) => (r.category !== r.autoCategory ? { ...r, categorySource: "user" } : r)), ...t]);
    setImports((i) => [
      { id: `imp${Date.now()}`, fileName: draft.fileName, at: new Date().toISOString(), added: toAdd.length, skipped: draft.rows.length - toAdd.length },
      ...i,
    ]); // Update
    setMsg(`Imported ${toAdd.length} transactions from ${draft.fileName}. Skipped ${draft.rows.length - toAdd.length} duplicates.`); // Verify
    setDraft(null);
  };

  return (
    <div className="stack">
      <div className="card">
        <h3>Import a bank / UPI statement</h3>
        <p className="muted">
          Upload a CSV with date, description and amount (or debit/credit) columns. The statement is analysed on its own first.
          Nothing is saved until you confirm.
        </p>
        <div className="drop" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); onFile(e.dataTransfer.files[0]); }}>
          <button className="btn primary" onClick={() => ref.current.click()}>Import statement</button>
          <span className="muted">or drop a CSV here</span>
          <input ref={ref} type="file" accept=".csv,.txt" hidden onChange={(e) => { onFile(e.target.files[0]); e.target.value = ""; }} />
        </div>
        {msg && <div className="success">{msg} <button className="link" onClick={() => setPage("table")}>View table</button></div>}
      </div>

      {draft && (
        <div className="card">
          <h3>Analysis of {draft.fileName}</h3>
          <div className="steps">
            {STEPS.map((s, i) => (
              <span key={s} className={i < draft.step ? "step done" : i === draft.step ? "step current" : "step"}>{s}</span>
            ))}
          </div>
          {draft.errors.map((e) => <div key={e} className="error">{e}</div>)}
          {draft.insights && (
            <>
              <div className="grid4">
                <div className="card stat"><span className="muted">Rows read</span><b>{draft.insights.total}</b></div>
                <div className="card stat"><span className="muted">Debit</span><b className="neg">{inr(draft.insights.debit)}</b></div>
                <div className="card stat"><span className="muted">Credit</span><b className="pos">{inr(draft.insights.credit)}</b></div>
                <div className="card stat"><span className="muted">Duplicates</span><b>{draft.insights.duplicates}</b></div>
              </div>
              <p className="muted">
                {draft.insights.review} need review (missing details or uncategorised), {draft.insights.unusual} unusual, {draft.insights.recurring} recurring merchants detected.
              </p>
              <div className="table-wrap short">
                <table>
                  <thead><tr><th>Date</th><th>Merchant</th><th>Amount</th><th>Category</th><th>Status</th><th /></tr></thead>
                  <tbody>
                    {draft.rows.map((r) => (
                      <tr key={r.id} className={r.status === "duplicate" ? "dim" : ""}>
                        <td>{r.date}</td>
                        <td>{r.merchant}</td>
                        <td className={r.type === "debit" ? "neg" : "pos"}>{r.type === "debit" ? "-" : "+"}{inr(r.amount)}</td>
                        <td>
                          <select value={r.category} onChange={(e) => setCat(r.id, e.target.value)}>
                            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
                          </select>
                        </td>
                        <td>
                          {r.status === "duplicate" && <span className="pill red">duplicate</span>}
                          {r.status === "needs_review" && <span className="pill amber">{r.flags.length ? r.flags.join(", ") : "review"}</span>}
                          {r.status === "ok" && <span className="pill green">ok</span>}
                        </td>
                        <td><button className="link" onClick={() => toggleSkip(r.id)}>{r.status === "duplicate" ? "Keep" : "Skip"}</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="row">
                <button className="btn primary" onClick={commit}>Approve &amp; save to database</button>
                <button className="btn ghost" onClick={() => setDraft(null)}>Discard</button>
              </div>
            </>
          )}
        </div>
      )}

      <div className="card">
        <h3>Import history</h3>
        {!imports.length && <p className="muted">No statements imported yet.</p>}
        {imports.map((i) => (
          <div key={i.id} className="list-row">
            <span>{i.fileName}</span>
            <span className="muted">{new Date(i.at).toLocaleString()} · {i.added} added · {i.skipped} skipped</span>
          </div>
        ))}
      </div>
    </div>
  );
}
