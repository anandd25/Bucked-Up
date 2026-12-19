import React, { useState } from "react";
import { ThemeToggle } from "../lib/theme.jsx";

export default function Auth({ onSignIn, onSignUp, devMode }) {
  const [mode, setMode] = useState("login");
  const [f, setF] = useState({ name: "", email: "", password: "", confirm: "" });
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const submit = async (e) => {
    e.preventDefault();
    setInfo("");
    if (!/^\S+@\S+\.\S+$/.test(f.email)) return setErr("Enter a valid email.");
    if (f.password.length < 8) return setErr("Password must be at least 8 characters.");
    if (mode === "register") {
      if (!f.name.trim()) return setErr("Enter your name.");
      if (f.password !== f.confirm) return setErr("Passwords do not match.");
    }
    setErr("");
    setBusy(true);
    try {
      if (mode === "login") await onSignIn({ email: f.email.trim(), password: f.password });
      else {
        const r = await onSignUp({ name: f.name.trim(), email: f.email.trim(), password: f.password });
        if (r?.needsConfirm) {
          setMode("login");
          setInfo("Account created. Check your email to confirm it, then log in.");
        }
      }
    } catch (ex) {
      setErr(ex.message || "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-wrap">
      <ThemeToggle fixed />
      <div className="auth-hero">
        <h1 className="logo logo-lg" aria-label="Bucked Up">BUCKED<span className="logo-up">UP</span></h1>
        <p className="auth-tag">Your AI money copilot.</p>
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
        {info && <div className="success">{info}</div>}
        <button className="btn primary" type="submit" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Login" : "Create account"}</button>
        {devMode && <p className="muted small">Dev mode: Supabase keys are not set, so any email and an 8+ character password signs in locally.</p>}
      </form>
    </div>
  );
}
