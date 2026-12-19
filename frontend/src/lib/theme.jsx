import React, { createContext, useContext, useEffect, useState } from "react";
import { Icon } from "./icons.jsx";

const KEY = "upi-copilot-theme";
const Ctx = createContext({ theme: "light", toggle: () => {}, chart: {} });

// Recharts needs real colour values (CSS variables do not work in SVG attributes).
// `cats` is the category palette: muted, and clear of green and red (those mean credit and debit).
const CHART = {
  light: { grid: "#e4e1da", axis: "#5f5c55", tipBg: "#ffffff", tipBorder: "#e4e1da", text: "#121316", cursor: "#12131610", green: "#0d5c3b", red: "#c84b31", amber: "#96590b", accent: "#121316",
    cats: ["#121316", "#b7791f", "#3f6c8f", "#7a5c99", "#d98e04", "#6b7a8f", "#a65d7a", "#4c7a8c"] },
  dark: { grid: "rgba(255,255,255,0.08)", axis: "#9b9da8", tipBg: "#13151a", tipBorder: "rgba(255,255,255,0.18)", text: "#f4f4f6", cursor: "#ffffff10", green: "#10b981", red: "#f43f5e", amber: "#f5b544", accent: "#10b981",
    cats: ["#e5e7eb", "#f5b544", "#60a5fa", "#a78bfa", "#fb923c", "#94a3b8", "#f472b6", "#22d3ee"] },
};

function initial() {
  try {
    const v = localStorage.getItem(KEY);
    return v === "dark" ? "dark" : "light"; // white theme is the default
  } catch {
    return "light";
  }
}

export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(initial);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem(KEY, theme); } catch { /* storage unavailable */ }
  }, [theme]);
  const value = { theme, toggle: () => setTheme((t) => (t === "dark" ? "light" : "dark")), chart: CHART[theme] };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useTheme = () => useContext(Ctx);

export function ThemeToggle({ fixed = false }) {
  const { theme, toggle } = useTheme();
  const dark = theme === "dark";
  return (
    <button className={fixed ? "btn ghost theme-toggle theme-fixed" : "btn ghost theme-toggle"} onClick={toggle} aria-label={dark ? "Switch to light mode" : "Switch to dark mode"} title={dark ? "Switch to light mode" : "Switch to dark mode"}>
      <Icon name={dark ? "sun" : "moon"} size={16} /> <span className="label">{dark ? "Light" : "Dark"}</span>
    </button>
  );
}
