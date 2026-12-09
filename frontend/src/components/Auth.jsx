import React, { useState } from "react";
import { ThemeToggle } from "../lib/theme.jsx";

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
      <ThemeToggle fixed />
      <div className="auth-hero">
        <h1 className="logo logo-lg" aria-label="Bucked Up">BUCKED<span className="logo-up">UP</span></h1>
        <p>Your AI money copilot.</p>
        <ul>
          <li>Nothing changes without your approval</li>
          <li>We never ask for banking credentials</li>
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
        <p className="muted small">Demo: any email, 8+ character password.</p>
      </form>
    </div>
  );
}
