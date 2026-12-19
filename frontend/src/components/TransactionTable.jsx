import React, { useMemo, useState } from "react";
import { CATEGORIES } from "../lib/finance.js";
import { Icon } from "../lib/icons.jsx";
import { api } from "../lib/api.js";
import Money from "./Money.jsx";
import SlideToConfirm from "./SlideToConfirm.jsx";

/** AI layer for rows the categoriser wasn't sure about: shows its suggestions and applies them only after approval. */
function AiCategorise({ txns, refreshTxns }) {
  const [state, setState] = useState({ status: "idle" }); // idle | loading | ready | applying | done | error
  const pending = txns.filter((t) => t.status !== "duplicate" && (t.category === "Other" || t.status === "needs_review")).length;

  const run = async () => {
    setState({ status: "loading" });
    try {
      const res = await api.aiCategorise();
      if (!res?.proposal) {
        setState({ status: "done", msg: `Nothing to change: no better category was found.${res?.llm ? "" : " The AI model is off, so only built-in merchant knowledge was used."}` });
      } else setState({ status: "ready", res });
    } catch (e) {
      setState({ status: "error", msg: e.message });
    }
  };
  const decide = async (approve) => {
    const id = state.res.proposal.id;
    setState((s) => ({ ...s, status: "applying" }));
    try {
      const out = approve ? await api.approveProposal(id) : await api.rejectProposal(id);
      if (approve) await refreshTxns();
      setState({ status: "done", msg: !approve ? "Discarded. Nothing changed." : out?.status === "applied" ? "Categories updated and verified. Shops are remembered for next time." : "Some changes could not be verified, please check the table." });
    } catch (e) {
      setState({ status: "error", msg: e.message });
    }
  };

  const s = state.res?.suggestions || [];
  return (
    <div className="card">
      <div className="row between">
        <div>
          <h3 className="row" style={{ margin: 0 }}><Icon name="sparkles" size={18} /> AI categorise</h3>
          <span className="muted small">{pending} transaction(s) in Other or needing review</span>
        </div>
        {(state.status === "idle" || state.status === "done" || state.status === "error") && (
          <button className="btn primary" disabled={!pending} onClick={run}>Suggest categories</button>
        )}
        {state.status === "loading" && <span className="muted">Thinking…</span>}
      </div>
      {state.msg && <p className={state.status === "error" ? "error" : "muted"}>{state.msg}</p>}
      {(state.status === "ready" || state.status === "applying") && (
        <>
          <div className="table-wrap short">
            <table>
              <thead><tr><th>Merchant</th><th>Now</th><th>Suggested</th><th>Txns</th><th>Amount</th></tr></thead>
              <tbody>
                {s.map((g, i) => (
                  <tr key={`${g.merchant}${i}`}>
                    <td>{g.merchant}</td>
                    <td className="muted">{(g.from || []).join(", ")}</td>
                    <td><b>{g.to}</b> {g.sure ? <span className="pill green">confident</span> : <span className="pill amber">best guess</span>}</td>
                    <td>{g.count}</td>
                    <td><Money value={g.total} fixed /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row">
            <SlideToConfirm label="Slide to approve all" doneLabel="Applying…" busy={state.status === "applying"} onConfirm={() => decide(true)} />
            <button className="btn ghost" disabled={state.status === "applying"} onClick={() => decide(false)}>Discard</button>
          </div>
          <span className="muted small">Nothing changes until you slide. You can still change any single row afterwards.</span>
        </>
      )}
    </div>
  );
}

export default function TransactionTable({ txns, setTxns, learnCategory, rules, corrections, refreshTxns }) {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("All");
  const [type, setType] = useState("All");
  const [status, setStatus] = useState("All");
  const [sort, setSort] = useState({ key: "date", dir: -1 });
  const [page, setPage] = useState(0);
  const [edit, setEdit] = useState(null); // { id, to, applyAll }
  const [note, setNote] = useState("");
  const size = 15;

  const rows = useMemo(() => {
    const f = txns.filter(
      (t) =>
        (cat === "All" || t.category === cat) &&
        (type === "All" || t.type === type) &&
        (status === "All" || t.status === status) &&
        (!q || `${t.merchant} ${t.description}`.toLowerCase().includes(q.toLowerCase()))
    );
    return f.sort((a, b) => (a[sort.key] > b[sort.key] ? 1 : a[sort.key] < b[sort.key] ? -1 : 0) * sort.dir);
  }, [txns, q, cat, type, status, sort]);

  const pages = Math.max(1, Math.ceil(rows.length / size));
  const view = rows.slice(page * size, page * size + size);
  const head = (key, label) => (
    <th className="sortable" onClick={() => setSort((s) => ({ key, dir: s.key === key ? -s.dir : 1 }))}>
      {label}{sort.key === key && <Icon name={sort.dir > 0 ? "up" : "down"} size={12} style={{ marginLeft: 4 }} />}
    </th>
  );
  const reset = (fn) => (e) => { fn(e.target.value); setPage(0); };

  const startEdit = (t) => setEdit({ id: t.id, to: t.category, applyAll: true });
  const save = (t) => {
    if (edit.to === t.category) return setEdit(null);
    const ids = edit.applyAll ? txns.filter((x) => x.merchant === t.merchant).map((x) => x.id) : [t.id];
    learnCategory({ ids, merchant: t.merchant, from: t.category, to: edit.to, applyAll: edit.applyAll });
    setNote(`${t.merchant} → ${edit.to} (${ids.length}). Learned.`);
    setEdit(null);
  };

  return (
    <div className="stack">
      {note && <div className="success">{note}</div>}
      <AiCategorise txns={txns} refreshTxns={refreshTxns} />
      <div className="card">
        <div className="filters">
          <input placeholder="Search merchant…" value={q} onChange={reset(setQ)} />
          <select value={cat} onChange={reset(setCat)}><option>All</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
          <select value={type} onChange={reset(setType)}><option>All</option><option>debit</option><option>credit</option></select>
          <span className="muted">{rows.length} results</span>
        </div>
        <div className="table-wrap">
          <table className="txn-table">
            <thead>
              <tr>{head("date", "Date")}{head("merchant", "Merchant")}{head("category", "Category")}{head("amount", "Amount")}</tr>
            </thead>
            <tbody>
              {view.map((t) => (
                <tr key={t.id} className={t.status === "duplicate" ? "dim" : ""}>
                  <td>{t.date}</td>
                  <td>{t.merchant}</td>
                  <td>
                    {edit?.id === t.id ? (
                      <div className="edit-cat">
                        <select value={edit.to} onChange={(e) => setEdit({ ...edit, to: e.target.value })}>
                          {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
                        </select>
                        <label className="check">
                          <input type="checkbox" checked={edit.applyAll} onChange={(e) => setEdit({ ...edit, applyAll: e.target.checked })} />
                          All "{t.merchant}" transactions
                        </label>
                        <div className="row">
                          <button className="btn primary sm" onClick={() => save(t)}>Save</button>
                          <button className="btn ghost sm" onClick={() => setEdit(null)}>Cancel</button>
                        </div>
                      </div>
                    ) : (
                      <span className="row">
                        <span>{t.category}</span>
                        <button className="link" onClick={() => startEdit(t)}>Change</button>
                      </span>
                    )}
                  </td>
                  <td className="txn-amt"><Money value={t.amount} sign={t.type === "debit" ? "-" : "+"} tone={t.type === "debit" ? "neg" : "pos"} fixed /></td>
                </tr>
              ))}
              {!view.length && <tr><td colSpan="4" className="muted">No transactions match.</td></tr>}
            </tbody>
          </table>
        </div>
        <div className="row between">
          <button className="btn ghost" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
          <span className="muted">Page {page + 1} of {pages}</span>
          <button className="btn ghost" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      </div>

      <div className="card">
        <h3>What the AI has learned from your corrections</h3>
        <p className="muted small">{rules.length} rule(s) learned</p>
        {!corrections.length && <p className="muted">No corrections yet.</p>}
        {corrections.slice(0, 8).map((c) => (
          <div key={c.id} className="list-row">
            <span>{c.merchant}: {c.from} → <b>{c.to}</b> ({c.count} txn)</span>
            <span className="muted small">{new Date(c.at).toLocaleString()}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
