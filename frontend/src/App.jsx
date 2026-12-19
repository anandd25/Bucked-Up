import React, { useEffect, useState } from "react";
import Auth from "./components/Auth.jsx";
import Profile from "./components/Profile.jsx";
import Summary from "./components/Summary.jsx";
import ImportStatement from "./components/ImportStatement.jsx";
import TransactionTable from "./components/TransactionTable.jsx";
import Copilot from "./components/Copilot.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import Subscriptions from "./components/Subscriptions.jsx";
import Budgets from "./components/Budgets.jsx";
import Alerts from "./components/Alerts.jsx";
import { buildAlerts } from "./lib/alerts.js";
import Goals from "./components/Goals.jsx";
import { Celebration, Toasts } from "./components/Celebration.jsx";
import { BADGES, earnedIds, levelFor } from "./lib/rewards.js";
import Coupons from "./components/Coupons.jsx";
import { Icon } from "./lib/icons.jsx";
import { ThemeToggle } from "./lib/theme.jsx";
import { PrivacyToggle } from "./lib/privacy.jsx";
import { addDaysISO, getRemind, todayISO } from "./lib/finance.js";
import { BADGE_COUPONS, COUPON_VALID_DAYS, makeCode } from "./lib/coupons.js";
import { emptyProfile } from "./data/mock.js";
import { api, toGoal, toImport, toProfile, toSub, toTxn } from "./lib/api.js";
import { useSession } from "./lib/session.js";

// Only things the backend does not store live in the browser, and they are kept per user.
const localKeyFor = (userId) => `bucked-up-local-v3:${userId}`;

function readLocal(userId) {
  try {
    return JSON.parse(localStorage.getItem(localKeyFor(userId)));
  } catch {
    return null;
  }
}

const NAV = [
  { id: "summary", label: "Summary", icon: "dashboard" },
  { id: "alerts", label: "Alerts", icon: "bell" },
  { id: "import", label: "Import", icon: "upload" },
  { id: "table", label: "Transactions", icon: "table" },
  { id: "budgets", label: "Budgets", icon: "wallet" },
  { id: "goals", label: "Goals", icon: "target" },
  { id: "coupons", label: "Coupons", icon: "ticket" },
  { id: "subs", label: "Bills", icon: "calendar" },
  { id: "profile", label: "Profile", icon: "user" },
];

const PAGE_TITLES = {
  summary: ["Summary", "Where your money went."],
  alerts: ["Alerts", "Things worth a second look."],
  import: ["Import", "Bring in a bank or UPI statement."],
  table: ["Transactions", "Every payment, in one place."],
  budgets: ["Budgets", "Limits and pace for this month."],
  goals: ["Goals", "Plan what you're saving for."],
  coupons: ["Coupons", "Rewards you've earned."],
  subs: ["Bills", "Subscriptions and reminders."],
  profile: ["Profile", "Your details and limits."],
};

const resolve = (next, current) => (typeof next === "function" ? next(current) : next);

function Status({ children }) {
  return (
    <div className="auth-wrap">
      <div className="card auth-card">{children}</div>
    </div>
  );
}

export default function App() {
  const { session, loading, signIn, signUp, signOut, devMode } = useSession();
  if (loading) return <Status><p className="muted">Loading…</p></Status>;
  if (!session) return <Auth onSignIn={signIn} onSignUp={signUp} devMode={devMode} />;
  return <Main key={session.userId} session={session} onLogout={signOut} />;
}

function Main({ session, onLogout }) {
  const local = readLocal(session.userId);

  // Server data (source of truth is the backend / Supabase)
  const [profile, setProfile] = useState({ ...emptyProfile, ...(local?.extras ?? {}), name: session.name, email: session.email });
  const [txns, setTxns] = useState([]);
  const [subs, setSubs] = useState([]);
  const [budgets, setBudgets] = useState({});
  const [goals, setGoals] = useState([]);
  const [imports, setImports] = useState([]);
  const [load, setLoad] = useState({ status: "loading", error: "" });

  // Browser-only extras
  const [rules, setRules] = useState(local?.rules ?? []);
  const [corrections, setCorrections] = useState(local?.corrections ?? []);
  const [dismissed, setDismissed] = useState(local?.dismissed ?? []);
  const [badges, setBadges] = useState(local?.badges ?? {}); // { badgeId: dateUnlocked }
  const [coupons, setCoupons] = useState(local?.coupons ?? []);

  const [celebration, setCelebration] = useState(null);
  const [toasts, setToasts] = useState([]);
  const [page, setPage] = useState("summary");
  const [copilotOpen, setCopilotOpen] = useState(false);

  const dismissToast = (id) => setToasts((t) => t.filter((x) => x.id !== id));
  const toast = (icon, title, body) => {
    const id = `${Date.now()}${Math.random()}`;
    setToasts((t) => [...t.slice(-3), { id, icon, title, body }]);
    setTimeout(() => dismissToast(id), 6000);
  };

  // ---------------------------------------------------------------- loading from the backend
  const reload = {
    txns: async () => setTxns((await api.transactions()).map(toTxn)),
    budgets: async () => setBudgets(Object.fromEntries((await api.budgets()).rows.map((r) => [r.category, Number(r.limit)]))),
    goals: async () => setGoals((await api.goals()).map(toGoal)),
    subs: async () => setSubs((await api.recurring()).map(toSub)),
    imports: async () => setImports((await api.imports()).map(toImport)),
    profile: async () => {
      const m = await api.me();
      setProfile((p) => ({ ...p, ...toProfile(m.profile), name: m.profile.name || p.name }));
    },
  };
  const loadAll = async () => {
    setLoad({ status: "loading", error: "" });
    try {
      await Promise.all(Object.values(reload).map((f) => f()));
      setLoad({ status: "ready", error: "" });
    } catch (e) {
      setLoad({ status: "error", error: e.message });
    }
  };
  const refreshAll = () => Promise.all(Object.values(reload).map((f) => f().catch(() => {})));
  useEffect(() => {
    loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const { phone, address, city, pincode } = profile;
    localStorage.setItem(
      localKeyFor(session.userId),
      JSON.stringify({ rules, corrections, dismissed, badges, coupons, extras: { phone, address, city, pincode } })
    );
  }, [session.userId, rules, corrections, dismissed, badges, coupons, profile]);

  /** Save to the backend, tell the user if it failed, then re-read the server's version so the screen never drifts from the database. */
  const run = async (fn, after) => {
    try {
      await fn();
    } catch (e) {
      toast("close", "Couldn't save that", e.message);
    }
    try {
      await after?.();
    } catch {
      /* the next load will show the real state */
    }
  };

  // Components keep calling the same setters as before; each one now writes through to the backend.
  const saveBudgets = (next) => {
    const value = resolve(next, budgets);
    const changes = Object.entries(value).filter(([c, v]) => Number(v || 0) !== Number(budgets[c] || 0));
    setBudgets(value);
    if (changes.length) run(async () => { for (const [c, v] of changes) await api.setBudget(c, Number(v) || 0); }, reload.budgets);
  };

  const saveProfile = (next) => {
    const p = resolve(next, profile);
    const changed = ["name", "monthlyIncome", "savingsGoal", "alertThreshold"].some((k) => p[k] !== profile[k]);
    setProfile(p);
    if (changed)
      run(() => api.saveProfile({ name: p.name, monthly_income: p.monthlyIncome, savings_goal: p.savingsGoal, alert_threshold: p.alertThreshold }), reload.profile);
  };

  const saveGoals = (next) => {
    const value = resolve(next, goals);
    const old = new Map(goals.map((g) => [g.id, g]));
    const keep = new Set(value.map((g) => g.id));
    setGoals(value);
    run(async () => {
      for (const g of goals) if (!keep.has(g.id)) await api.deleteGoal(g.id);
      for (const g of value) {
        const o = old.get(g.id);
        if (!o) await api.addGoal(g);
        else if (g.saved > o.saved) await api.contribute(g.id, g.saved - o.saved);
      }
    }, reload.goals);
  };

  const saveSubs = (next) => {
    const value = resolve(next, subs);
    const old = new Map(subs.map((s) => [s.id, s]));
    const keep = new Set(value.map((s) => s.id));
    setSubs(value);
    run(async () => {
      for (const s of subs) if (!keep.has(s.id)) await api.deleteRecurring(s.id);
      for (const s of value) {
        const o = old.get(s.id);
        if (!o) await api.addRecurring(s);
        else if (s.nextDue !== o.nextDue) await api.markPaid(s.id); // the user says they paid it; no money moves
        else if (JSON.stringify(getRemind(s)) !== JSON.stringify(getRemind(o))) await api.setReminder(s.id, getRemind(s));
      }
    }, reload.subs);
  };

  // Only "mark as duplicate" changes transactions from the UI; imports and corrections have their own calls.
  const saveTxns = (next) => {
    const value = resolve(next, txns);
    const was = new Map(txns.map((t) => [t.id, t.status]));
    const newlyDup = value.filter((t) => t.status === "duplicate" && was.get(t.id) !== "duplicate").map((t) => t.id);
    setTxns(value);
    if (newlyDup.length) run(() => api.markDuplicates(newlyDup), reload.txns);
  };

  /** Record a user category change: update rows, remember it, and let the backend learn a merchant rule. */
  const learnCategory = ({ ids, merchant, from, to, applyAll = true }) => {
    setTxns((all) =>
      all.map((t) => (ids.includes(t.id) ? { ...t, category: to, categorySource: "user", status: t.status === "needs_review" ? "ok" : t.status } : t))
    );
    const pattern = merchant.toLowerCase();
    setRules((r) => [...r.filter((x) => x.pattern !== pattern), { pattern, category: to, updatedAt: new Date().toISOString() }]);
    setCorrections((c) => [{ id: `c${Date.now()}`, merchant, from, to, count: ids.length, at: new Date().toISOString() }, ...c]);
    run(() => api.correctCategory(ids[0], to, applyAll), reload.txns);
  };

  /** Issue one coupon per source (e.g. "goal:g1", "badge:hat_trick"). Returns the coupon, or null if already issued. */
  const issueCoupon = (source, template) => {
    if (coupons.some((c) => c.source === source)) return null;
    const today = todayISO();
    const c = { ...template, id: `cp${Date.now()}${Math.floor(Math.random() * 1000)}`, source, code: makeCode(), issuedAt: today, expiresAt: addDaysISO(today, COUPON_VALID_DAYS), status: "new" };
    setCoupons((all) => (all.some((x) => x.source === source) ? all : [c, ...all]));
    return c;
  };

  // Unlock badges as soon as their condition becomes true, and announce each one once (after real data has loaded).
  useEffect(() => {
    if (load.status !== "ready") return;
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
  }, [load.status, goals, txns, budgets, imports, subs, corrections, badges]);

  if (load.status === "loading") return <Status><p className="muted">Loading your data…</p></Status>;
  if (load.status === "error")
    return (
      <Status>
        <h3>Couldn't load your data</h3>
        <div className="error">{load.error}</div>
        <div className="row">
          <button className="btn primary" onClick={loadAll}>Try again</button>
          <button className="btn ghost" onClick={onLogout}>Log out</button>
        </div>
      </Status>
    );

  const level = levelFor(BADGES.filter((b) => badges[b.id]).reduce((s, b) => s + b.points, 0));
  const alertList = buildAlerts({ txns, budgets, subs, profile });
  const openAlerts = alertList.filter((a) => !dismissed.includes(a.id));

  const ctx = {
    alertList, dismissed, setDismissed, goals, setGoals: saveGoals, badges, toast, celebrate: setCelebration, coupons, setCoupons, issueCoupon,
    profile, setProfile: saveProfile, txns, setTxns: saveTxns, subs, setSubs: saveSubs, budgets, setBudgets: saveBudgets,
    imports, rules, setRules, corrections, setCorrections, learnCategory, setPage,
    refreshTxns: reload.txns, refreshImports: reload.imports, refreshAll,
  };

  return (
    <div className="shell">
      <header className="topnav">
        <div className="brand logo" aria-label="Bucked Up">BUCKED<span className="logo-up">UP</span></div>
        <nav className="nav-links" aria-label="Main">
          {NAV.map((n) => (
            <button key={n.id} className={page === n.id ? "nav active" : "nav"} onClick={() => setPage(n.id)}>
              <Icon name={n.icon} size={17} />
              {n.label}
              {n.id === "coupons" && coupons.some((c) => c.status === "new") && <span className="badge">{coupons.filter((c) => c.status === "new").length}</span>}
              {n.id === "alerts" && openAlerts.length > 0 && (
                <span className={openAlerts.some((a) => a.severity === "high") ? "badge hot" : "badge"}>{openAlerts.length}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="nav-right">
          <button className="chip" onClick={() => setPage("goals")} title="Rewards"><Icon name={level.icon} size={14} /> {level.name}</button>
          <PrivacyToggle />
          <ThemeToggle />
          <button className="btn ghost" onClick={() => { setPage("summary"); setCopilotOpen(false); onLogout(); }} title={session.email}>Log out</button>
        </div>
      </header>
      <main className="main">
        <header className="page-head" key={page}>
          <div>
            <h1 className="page-title">{PAGE_TITLES[page][0]}</h1>
            <p className="page-sub">{PAGE_TITLES[page][1]}</p>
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
      {!copilotOpen && (
        <button className="copilot-fab" onClick={() => setCopilotOpen(true)} aria-label="Open AI Copilot" title="AI Copilot"><Icon name="sparkles" size={24} /></button>
      )}
      <aside className={copilotOpen ? "copilot-panel open" : "copilot-panel"} aria-hidden={!copilotOpen}>
        <div className="panel-head">
          <b className="row"><Icon name="sparkles" size={18} /> AI Copilot</b>
          <button className="link" onClick={() => setCopilotOpen(false)} aria-label="Close copilot"><Icon name="close" size={20} /></button>
        </div>
        <ErrorBoundary inline title="The copilot hit an error">
          <Copilot {...ctx} />
        </ErrorBoundary>
      </aside>
      {celebration && <Celebration goal={celebration} onClose={() => setCelebration(null)} onViewCoupons={() => { setCelebration(null); setPage("coupons"); }} />}
      <Toasts items={toasts} onDismiss={dismissToast} />
    </div>
  );
}
