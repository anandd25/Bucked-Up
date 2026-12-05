import React, { useMemo, useState } from "react";
import { CATEGORIES, inr } from "../lib/finance.js";

export default function TransactionTable({ txns, setTxns }) {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("All");
  const [type, setType] = useState("All");
  const [status, setStatus] = useState("All");
  const [sort, setSort] = useState({ key: "date", dir: -1 });
  const [page, setPage] = useState(0);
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
  const update = (id, patch) => setTxns((all) => all.map((t) => (t.id === id ? { ...t, ...patch } : t)));
  const remove = (id) => {
    if (window.confirm("Delete this transaction?")) setTxns((all) => all.filter((t) => t.id !== id));
  };
  const reset = (fn) => (e) => { fn(e.target.value); setPage(0); };

  return (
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
                  <select value={t.category} onChange={(e) => update(t.id, { category: e.target.value, status: t.status === "needs_review" ? "ok" : t.status })}>
                    {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
                  </select>
                </td>
                <td>{t.type}</td>
                <td className={t.type === "debit" ? "neg" : "pos"}>{t.type === "debit" ? "-" : "+"}{inr(t.amount)}</td>
                <td>
                  {t.status === "duplicate" && <span className="pill red">duplicate</span>}
                  {t.status === "needs_review" && <span className="pill amber">review</span>}
                  {t.status === "ok" && <span className="pill green">ok</span>}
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
  );
}
