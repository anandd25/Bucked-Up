import React, { useState } from "react";

// UI only. Real auth (hashed passwords, JWT/session cookies, MFA) belongs to the backend.
export default function Auth({ onAuth }) {
  const [mode, setMode] = useState("login");
  const [f, setF] = useState({ name: "", email: "", password: "", confirm: "" });
  const [err, setErr] = useState("");
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const submit = (e) => {
    e.preventDefault();
    if (!/^\S+@\S+\.\S+$/.test(f.email)) return setErr("Enter a valid email.");
    if (f.password.length < 8) return setErr("Password must be at least 8 characters.");
    if (mode === "register") {
      if (!f.name.trim()) return setErr("Enter your name.");
      if (f.password !== f.confirm) return setErr("Passwords do not match.");
    }
    setErr("");
    onAuth({ email: f.email, name: f.name || f.email.split("@")[0] });
  };

  return (
    <div className="auth-wrap">
      <div className="auth-hero">
        <h1>₹ UPI Spend Copilot</h1>
        <p>An agent team that imports your statements, categorises spending, tracks budgets and reminds you of bills.</p>
        <ul>
          <li>Orchestrated agents: processing, categorisation, analysis, budgeting, reminders</li>
          <li>Nothing is changed or paid without your approval</li>
          <li>We never ask for banking passwords or PINs</li>
        </ul>
      </div>
      <form className="card auth-card" onSubmit={submit}>
        <div className="tabs">
          <button type="button" className={mode === "login" ? "tab active" : "tab"} onClick={() => setMode("login")}>Login</button>
          <button type="button" className={mode === "register" ? "tab active" : "tab"} onClick={() => setMode("register")}>Register</button>
        </div>
        {mode === "register" && (
          <label>Full name<input value={f.name} onChange={set("name")} autoComplete="name" /></label>
        )}
        <label>Email<input type="email" value={f.email} onChange={set("email")} autoComplete="email" /></label>
        <label>Password<input type="password" value={f.password} onChange={set("password")} autoComplete={mode === "login" ? "current-password" : "new-password"} /></label>
        {mode === "register" && (
          <label>Confirm password<input type="password" value={f.confirm} onChange={set("confirm")} autoComplete="new-password" /></label>
        )}
        {err && <div className="error">{err}</div>}
        <button className="btn primary" type="submit">{mode === "login" ? "Login" : "Create account"}</button>
        <p className="muted small">Demo mode: any valid email and 8+ character password works.</p>
      </form>
    </div>
  );
}
