import React, { useEffect, useState } from "react";
import Auth from "./components/Auth.jsx";
import Profile from "./components/Profile.jsx";
import Summary from "./components/Summary.jsx";
import ImportStatement from "./components/ImportStatement.jsx";
import TransactionTable from "./components/TransactionTable.jsx";
import Copilot from "./components/Copilot.jsx";
import Subscriptions from "./components/Subscriptions.jsx";
import Budgets from "./components/Budgets.jsx";
import Alerts from "./components/Alerts.jsx";
import { buildAlerts } from "./lib/alerts.js";
import Goals from "./components/Goals.jsx";
import { emptyProfile, seedBudgets, seedGoals, seedSubscriptions, seedTransactions } from "./data/mock.js";

const KEY = "upi-copilot-state-v2";

function load() {
  try {
    return JSON.parse(localStorage.getItem(KEY));
  } catch {
    return null;
  }
}

const NAV = [
  { id: "summary", label: "Transactions Summary", icon: "▦" },
  { id: "alerts", label: "Alerts", icon: "🔔" },
  { id: "import", label: "Import Statement", icon: "⇪" },
  { id: "table", label: "Transaction Table", icon: "☰" },
  { id: "budgets", label: "Budgets", icon: "◔" },
  { id: "goals", label: "Goals", icon: "🎯" },
  { id: "subs", label: "Subscriptions & Bills", icon: "⏰" },
  { id: "profile", label: "Profile", icon: "☺" },
];

export default function App() {
  const saved = load();
  const [session, setSession] = useState(saved?.session ?? null);
  const [profile, setProfile] = useState(saved?.profile ?? emptyProfile);
  const [txns, setTxns] = useState(saved?.txns ?? seedTransactions);
  const [subs, setSubs] = useState(saved?.subs ?? seedSubscriptions);
  const [budgets, setBudgets] = useState(saved?.budgets ?? seedBudgets);
  const [imports, setImports] = useState(saved?.imports ?? []);
  // Learned categorisation: user corrections become rules the agents apply to future data.
  const [rules, setRules] = useState(saved?.rules ?? []);
  const [corrections, setCorrections] = useState(saved?.corrections ?? []);
  const [dismissed, setDismissed] = useState(saved?.dismissed ?? []);
  const [goals, setGoals] = useState(saved?.goals ?? seedGoals);
  const [page, setPage] = useState("summary");
  const [copilotOpen, setCopilotOpen] = useState(true);

  useEffect(() => {
    localStorage.setItem(KEY, JSON.stringify({ session, profile, txns, subs, budgets, imports, rules, corrections, dismissed, goals }));
  }, [session, profile, txns, subs, budgets, imports, rules, corrections, dismissed, goals]);

  if (!session)
    return (
      <Auth
        onAuth={(s) => {
          setSession(s);
          setProfile((p) => ({ ...p, name: p.name || s.name, email: s.email }));
        }}
      />
    );

  /** Record a user category change: update rows, store the correction, and learn a merchant rule. */
  const learnCategory = ({ ids, merchant, from, to }) => {
    setTxns((all) =>
      all.map((t) => (ids.includes(t.id) ? { ...t, category: to, categorySource: "user", status: t.status === "needs_review" ? "ok" : t.status } : t))
    );
    const pattern = merchant.toLowerCase();
    setRules((r) => [...r.filter((x) => x.pattern !== pattern), { pattern, category: to, updatedAt: new Date().toISOString() }]);
    setCorrections((c) => [{ id: `c${Date.now()}`, merchant, from, to, count: ids.length, at: new Date().toISOString() }, ...c]);
  };

  const alertList = buildAlerts({ txns, budgets, subs, profile });
  const openAlerts = alertList.filter((a) => !dismissed.includes(a.id));

  const ctx = {
    alertList, dismissed, setDismissed, goals, setGoals,
    profile, setProfile, txns, setTxns, subs, setSubs, budgets, setBudgets,
    imports, setImports, rules, setRules, corrections, setCorrections, learnCategory, setPage,
  };

  return (
    <div className={copilotOpen ? "shell with-panel" : "shell"}>
      <aside className="sidebar">
        <div className="brand">₹ Spend Copilot</div>
        <nav>
          {NAV.map((n) => (
            <button key={n.id} className={page === n.id ? "nav active" : "nav"} onClick={() => setPage(n.id)}>
              <span className="icon">{n.icon}</span>
              {n.label}
              {n.id === "alerts" && openAlerts.length > 0 && (
                <span className={openAlerts.some((a) => a.severity === "high") ? "badge hot" : "badge"}>{openAlerts.length}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="muted small">{session.email}</div>
          <button className="btn ghost" onClick={() => { setSession(null); setPage("summary"); }}>Log out</button>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <h1>{NAV.find((n) => n.id === page).label}</h1>
          <div className="row">
            <span className="muted">Hello, {profile.name || "there"}</span>
            <button className="btn ghost" onClick={() => setCopilotOpen((o) => !o)}>
              ✦ {copilotOpen ? "Hide" : "Show"} Copilot
            </button>
          </div>
        </header>
        {page === "summary" && <Summary {...ctx} />}
        {page === "alerts" && <Alerts {...ctx} />}
        {page === "import" && <ImportStatement {...ctx} />}
        {page === "table" && <TransactionTable {...ctx} />}
        {page === "budgets" && <Budgets {...ctx} />}
        {page === "goals" && <Goals {...ctx} />}
        {page === "subs" && <Subscriptions {...ctx} />}
        {page === "profile" && <Profile {...ctx} />}
      </main>
      {copilotOpen && (
        <aside className="copilot-panel">
          <div className="panel-head"><b>✦ AI Copilot</b><span className="muted small">Asks before changing anything</span></div>
          <Copilot {...ctx} />
        </aside>
      )}
    </div>
  );
}
