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
import { Celebration, Toasts } from "./components/Celebration.jsx";
import { BADGES, earnedIds, levelFor } from "./lib/rewards.js";
import Coupons from "./components/Coupons.jsx";
import { addDaysISO, todayISO } from "./lib/finance.js";
import { BADGE_COUPONS, COUPON_VALID_DAYS, makeCode } from "./lib/coupons.js";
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
  { id: "coupons", label: "Coupons", icon: "🎟️" },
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
  const [badges, setBadges] = useState(saved?.badges ?? {}); // { badgeId: dateUnlocked }
  const [coupons, setCoupons] = useState(saved?.coupons ?? []);
  const [celebration, setCelebration] = useState(null);
  const [toasts, setToasts] = useState([]);
  const [page, setPage] = useState("summary");
  const [copilotOpen, setCopilotOpen] = useState(true);

  const dismissToast = (id) => setToasts((t) => t.filter((x) => x.id !== id));
  const toast = (icon, title, body) => {
    const id = `${Date.now()}${Math.random()}`;
    setToasts((t) => [...t.slice(-3), { id, icon, title, body }]);
    setTimeout(() => dismissToast(id), 6000);
  };

  /** Issue one coupon per source (e.g. "goal:g1", "badge:hat_trick"). Returns the coupon, or null if already issued. */
  const issueCoupon = (source, template) => {
    if (coupons.some((c) => c.source === source)) return null;
    const today = todayISO();
    const c = { ...template, id: `cp${Date.now()}${Math.floor(Math.random() * 1000)}`, source, code: makeCode(), issuedAt: today, expiresAt: addDaysISO(today, COUPON_VALID_DAYS), status: "new" };
    setCoupons((all) => (all.some((x) => x.source === source) ? all : [c, ...all]));
    return c;
  };

  useEffect(() => {
    localStorage.setItem(KEY, JSON.stringify({ session, profile, txns, subs, budgets, imports, rules, corrections, dismissed, goals, badges, coupons }));
  }, [session, profile, txns, subs, budgets, imports, rules, corrections, dismissed, goals, badges, coupons]);

  // Unlock badges as soon as their condition becomes true, and announce each one once.
  useEffect(() => {
    if (!session) return;
    const fresh = earnedIds({ goals, txns, budgets, imports, subs, corrections }).filter((id) => !badges[id]);
    if (!fresh.length) return;
    const today = todayISO();
    setBadges((b) => ({ ...b, ...Object.fromEntries(fresh.map((id) => [id, today])) }));
    fresh.forEach((id) => {
      const b = BADGES.find((x) => x.id === id);
      const reward = BADGE_COUPONS[id] ? issueCoupon(`badge:${id}`, BADGE_COUPONS[id]) : null;
      toast(b.icon, `Badge unlocked: ${b.title}`, `${b.desc} (+${b.points} points)${reward ? `. You also won a coupon: ${reward.offer}` : ""}`);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session, goals, txns, budgets, imports, subs, corrections, badges]);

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
    alertList, dismissed, setDismissed, goals, setGoals, badges, toast, celebrate: setCelebration, coupons, setCoupons, issueCoupon,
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
              {n.id === "coupons" && coupons.some((c) => c.status === "new") && <span className="badge">{coupons.filter((c) => c.status === "new").length}</span>}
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
            <button className="chip" onClick={() => setPage("goals")} title="View your rewards">
              {levelFor(BADGES.filter((b) => badges[b.id]).reduce((s, b) => s + b.points, 0)).icon}{" "}
              {levelFor(BADGES.filter((b) => badges[b.id]).reduce((s, b) => s + b.points, 0)).name}
            </button>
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
        {page === "coupons" && <Coupons {...ctx} />}
        {page === "subs" && <Subscriptions {...ctx} />}
        {page === "profile" && <Profile {...ctx} />}
      </main>
      {copilotOpen && (
        <aside className="copilot-panel">
          <div className="panel-head"><b>✦ AI Copilot</b><span className="muted small">Asks before changing anything</span></div>
          <Copilot {...ctx} />
        </aside>
      )}
      {celebration && <Celebration goal={celebration} onClose={() => setCelebration(null)} onViewCoupons={() => { setCelebration(null); setPage("coupons"); }} />}
      <Toasts items={toasts} onDismiss={dismissToast} />
    </div>
  );
}
