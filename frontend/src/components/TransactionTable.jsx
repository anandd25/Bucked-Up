import React, { useMemo, useState } from "react";
import { CATEGORIES, inr } from "../lib/finance.js";

export default function TransactionTable({ txns, setTxns, learnCategory, rules, corrections }) {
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
      {label}{sort.key === key ? (sort.dir > 0 ? " ▲" : " ▼") : ""}
    </th>
  );
  const remove = (id) => {
    if (window.confirm("Delete this transaction?")) setTxns((all) => all.filter((t) => t.id !== id));
  };
  const reset = (fn) => (e) => { fn(e.target.value); setPage(0); };

  const startEdit = (t) => setEdit({ id: t.id, to: t.category, applyAll: true });
  const save = (t) => {
    if (edit.to === t.category) return setEdit(null);
    const ids = edit.applyAll ? txns.filter((x) => x.merchant === t.merchant).map((x) => x.id) : [t.id];
    learnCategory({ ids, merchant: t.merchant, from: t.category, to: edit.to });
    setNote(`Saved. ${ids.length} transaction(s) from "${t.merchant}" moved to ${edit.to}. The copilot will use ${edit.to} for "${t.merchant}" from now on.`);
    setEdit(null);
  };

  return (
    <div className="stack">
      {note && <div className="success">{note}</div>}
      <div className="card">
        <div className="filters">
          <input placeholder="Search merchant…" value={q} onChange={reset(setQ)} />
          <select value={cat} onChange={reset(setCat)}><option>All</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select>
          <select value={type} onChange={reset(setType)}><option>All</option><option>debit</option><option>credit</option></select>
          <select value={status} onChange={reset(setStatus)}><option>All</option><option>ok</option><option>needs_review</option><option>duplicate</option></select>
          <span className="muted">{rows.length} results</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>{head("date", "Date")}{head("merchant", "Merchant")}{head("category", "Category")}{head("type", "Type")}{head("amount", "Amount")}<th>Status</th><th /></tr>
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
                        <span className="pill gray">{t.category}</span>
                        <button className="link" onClick={() => startEdit(t)}>Change</button>
                      </span>
                    )}
                  </td>
                  <td>{t.type}</td>
                  <td className={t.type === "debit" ? "neg" : "pos"}>{t.type === "debit" ? "-" : "+"}{inr(t.amount)}</td>
                  <td>
                    {t.status === "duplicate" && <span className="pill red">duplicate</span>}
                    {t.status === "needs_review" && <span className="pill amber">review</span>}
                    {t.status === "ok" && <span className="pill green">ok</span>}
                    {t.categorySource === "user" && <span className="pill gray">user set</span>}
                  </td>
                  <td><button className="link" onClick={() => remove(t.id)}>Delete</button></td>
                </tr>
              ))}
              {!view.length && <tr><td colSpan="7" className="muted">No transactions match.</td></tr>}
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
        <p className="muted small">Categories are fixed. Changing one is saved as a correction and becomes a rule for future imports. {rules.length} rule(s) learned.</p>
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
