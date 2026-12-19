import React, { useRef, useState } from "react";
import { CATEGORIES } from "../lib/finance.js";
import { api, toStagedRow } from "../lib/api.js";
import Money from "./Money.jsx";
import SlideToConfirm from "./SlideToConfirm.jsx";

const STEPS = ["Observe", "Analyse", "Plan", "Execute", "Verify", "Update"];
const SHOWN = 300; // the server stages every row but only sends the first 300 for review

export default function ImportStatement({ imports, setPage, setRules, setCorrections, refreshTxns, refreshImports }) {
  const ref = useRef(null);
  const [draft, setDraft] = useState(null); // { fileName, importId, rows, total, quarantine, errors, insights, step, skipped:Set }
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const fail = (fileName, error) => setDraft({ fileName, rows: [], errors: [error], step: 0 });

  const onFile = async (file) => {
    if (!file) return;
    setMsg("");
    if (!/\.(csv|txt)$/i.test(file.name)) return fail(file.name, "Only CSV statements are supported right now. PDF parsing is planned.");
    if (file.size > 5 * 1024 * 1024) return fail(file.name, "File is larger than 5 MB.");
    setBusy(true);
    try {
      const s = await api.stageImport(file); // Observe + Analyse happen on the server; nothing is saved yet
      const i = s.insights;
      setDraft({
        fileName: file.name,
        importId: s.import_id,
        rows: s.rows.map(toStagedRow),
        total: i.rows,
        quarantine: s.quarantine || [],
        errors: [],
        skipped: new Set(),
        insights: {
          total: i.rows,
          duplicates: (i.already_imported || 0) + (i.duplicate_utr || 0),
          review: i.needs_review,
          unusual: i.unusual,
          recurring: i.recurring_merchants,
          uncategorised: i.uncategorised ?? 0,
          debit: Number(i.debit),
          credit: Number(i.credit),
        },
        step: 2, // Plan: wait for the user to approve
      });
    } catch (e) {
      fail(file.name, e.message);
    } finally {
      setBusy(false);
    }
  };

  const setCat = (id, category) =>
    setDraft((d) => ({ ...d, rows: d.rows.map((r) => (r.id === id ? { ...r, category, status: r.status === "needs_review" ? "ok" : r.status } : r)) }));
  const toggleSkip = (id) =>
    setDraft((d) => {
      const skipped = new Set(d.skipped);
      if (skipped.has(id)) skipped.delete(id);
      else skipped.add(id);
      return { ...d, skipped };
    });

  const commit = async () => {
    setBusy(true);
    try {
      const overrides = Object.fromEntries(draft.rows.filter((r) => r.category !== r.autoCategory && !draft.skipped.has(r.id)).map((r) => [r.id, r.category]));
      const res = await api.approveImport(draft.importId, { category_overrides: overrides, skip_ids: [...draft.skipped] }); // Execute + Verify
      // Categories the user changed during review are saved as corrections the AI learns from (the server stores the rule).
      const changed = draft.rows.filter((r) => overrides[r.id]);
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
      await Promise.all([refreshTxns(), refreshImports()]); // Update
      const left = draft.insights.uncategorised;
      setMsg(`Imported ${res.added} transactions from ${draft.fileName}. Skipped ${res.skipped}.${res.verified ? "" : " Verification found a mismatch, please check the table."}` +
        (left ? ` ${left} are still in Other: use AI categorise on the Transactions page.` : ""));
      setDraft(null);
    } catch (e) {
      setDraft((d) => ({ ...d, errors: [e.message] }));
    } finally {
      setBusy(false);
    }
  };

  const discard = async () => {
    const id = draft?.importId;
    setDraft(null);
    if (id) await api.discardImport(id).catch(() => {});
  };

  return (
    <div className="stack">
      <div className="card">
        <h3>Import a bank / UPI statement</h3>
        <div className="drop" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); onFile(e.dataTransfer.files[0]); }}>
          <button className="btn primary" disabled={busy} onClick={() => ref.current.click()}>{busy && !draft ? "Analysing…" : "Import statement"}</button>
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
          {draft.quarantine?.length > 0 && (
            <div className="error">
              {draft.quarantine.length} row(s) could not be read and will not be imported:
              {draft.quarantine.slice(0, 5).map((q) => <div key={q.row} className="small">Row {q.row}: {q.reason.replaceAll("_", " ")}</div>)}
            </div>
          )}
          {draft.insights && (
            <>
              <div className="grid4">
                <div className="card stat"><span className="muted">Rows read</span><b>{draft.insights.total}</b></div>
                <div className="card stat"><span className="muted">Debit</span><b><Money value={draft.insights.debit} tone="neg" /></b></div>
                <div className="card stat"><span className="muted">Credit</span><b><Money value={draft.insights.credit} tone="pos" /></b></div>
                <div className="card stat"><span className="muted">Duplicates</span><b>{draft.insights.duplicates}</b></div>
              </div>
              <p className="muted small">
                {draft.insights.review} to review · {draft.insights.uncategorised} uncategorised · {draft.insights.unusual} unusual · {draft.insights.recurring} recurring
              </p>
              {draft.total > SHOWN && <p className="muted small">Showing the first {SHOWN} of {draft.total} rows. The rest are imported with their automatic categories.</p>}
              <div className="table-wrap short">
                <table>
                  <thead><tr><th>Date</th><th>Merchant</th><th>Amount</th><th>Category</th><th>Status</th><th /></tr></thead>
                  <tbody>
                    {draft.rows.map((r) => {
                      const skipped = draft.skipped.has(r.id);
                      return (
                        <tr key={r.id} className={r.status === "duplicate" || skipped ? "dim" : ""}>
                          <td>{r.date}</td>
                          <td>{r.merchant}</td>
                          <td><Money value={r.amount} sign={r.type === "debit" ? "-" : "+"} tone={r.type === "debit" ? "neg" : "pos"} fixed /></td>
                          <td>
                            <select value={r.category} onChange={(e) => setCat(r.id, e.target.value)}>
                              {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
                            </select>
                          </td>
                          <td>
                            {r.status === "duplicate" && <span className="pill red">duplicate</span>}
                            {r.status !== "duplicate" && skipped && <span className="pill gray">skipped</span>}
                            {r.status === "needs_review" && !skipped && <span className="pill amber">{r.flags.length ? r.flags.join(", ").replaceAll("_", " ") : "review"}</span>}
                            {r.status === "ok" && !skipped && <span className="pill green">ok</span>}
                          </td>
                          <td>{r.status !== "duplicate" && <button className="link" onClick={() => toggleSkip(r.id)}>{skipped ? "Keep" : "Skip"}</button>}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="row">
                <SlideToConfirm label="Slide to approve & save" doneLabel="Saving…" busy={busy} onConfirm={commit} />
                <button className="btn ghost" disabled={busy} onClick={discard}>Discard</button>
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
