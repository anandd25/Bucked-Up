import React, { useEffect, useState } from "react";
import Auth from "./components/Auth.jsx";
import Profile from "./components/Profile.jsx";
import Summary from "./components/Summary.jsx";
import ImportStatement from "./components/ImportStatement.jsx";
import TransactionTable from "./components/TransactionTable.jsx";
import Copilot from "./components/Copilot.jsx";
import Subscriptions from "./components/Subscriptions.jsx";
import { emptyProfile, seedBudgets, seedSubscriptions, seedTransactions } from "./data/mock.js";

const KEY = "upi-copilot-state-v1";

function load() {
  try {
    return JSON.parse(localStorage.getItem(KEY));
  } catch {
    return null;
  }
}

const NAV = [
  { id: "summary", label: "Transactions Summary", icon: "▦" },
  { id: "import", label: "Import Statement", icon: "⇪" },
  { id: "table", label: "Transaction Table", icon: "☰" },
  { id: "copilot", label: "AI Copilot", icon: "✦" },
  { id: "subs", label: "Subscriptions & Bills", icon: "⏰" },
  { id: "profile", label: "Profile & Budgets", icon: "☺" },
];

export default function App() {
  const saved = load();
  const [session, setSession] = useState(saved?.session ?? null);
  const [profile, setProfile] = useState(saved?.profile ?? emptyProfile);
  const [txns, setTxns] = useState(saved?.txns ?? seedTransactions);
  const [subs, setSubs] = useState(saved?.subs ?? seedSubscriptions);
  const [budgets, setBudgets] = useState(saved?.budgets ?? seedBudgets);
  const [imports, setImports] = useState(saved?.imports ?? []);
  const [page, setPage] = useState("summary");

  useEffect(() => {
    localStorage.setItem(KEY, JSON.stringify({ session, profile, txns, subs, budgets, imports }));
  }, [session, profile, txns, subs, budgets, imports]);

  if (!session)
    return (
      <Auth
        onAuth={(s) => {
          setSession(s);
          setProfile((p) => ({ ...p, name: p.name || s.name, email: s.email }));
        }}
      />
    );

  const logout = () => {
    setSession(null);
    setPage("summary");
  };

  const ctx = { profile, setProfile, txns, setTxns, subs, setSubs, budgets, setBudgets, imports, setImports, setPage };

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">₹ Spend Copilot</div>
        <nav>
          {NAV.map((n) => (
            <button key={n.id} className={page === n.id ? "nav active" : "nav"} onClick={() => setPage(n.id)}>
              <span className="icon">{n.icon}</span>
              {n.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="muted small">{session.email}</div>
          <button className="btn ghost" onClick={logout}>Log out</button>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <h1>{NAV.find((n) => n.id === page).label}</h1>
          <span className="muted">Hello, {profile.name || "there"}</span>
        </header>
        {page === "summary" && <Summary {...ctx} />}
        {page === "import" && <ImportStatement {...ctx} />}
        {page === "table" && <TransactionTable {...ctx} />}
        {page === "copilot" && <Copilot {...ctx} />}
        {page === "subs" && <Subscriptions {...ctx} />}
        {page === "profile" && <Profile {...ctx} />}
      </main>
    </div>
  );
}
