import React, { createContext, useContext, useEffect, useState } from "react";

const KEY = "upi-copilot-theme";
const Ctx = createContext({ theme: "light", toggle: () => {}, chart: {} });

// Recharts needs real colour values (CSS variables do not work in SVG attributes).
const CHART = {
  light: { grid: "#d5dbe8", axis: "#475069", tipBg: "#ffffff", tipBorder: "#d5dbe8", text: "#0a0d1a", cursor: "#00000008", green: "#15803d", red: "#dc2626", amber: "#b45309", accent: "#4338ca" },
  dark: { grid: "#2b3157", axis: "#9aa0c3", tipBg: "#1f2440", tipBorder: "#2b3157", text: "#e8eaf6", cursor: "#ffffff10", green: "#34d399", red: "#f87171", amber: "#fbbf24", accent: "#6c7bff" },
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
      {dark ? "☀️ Light" : "🌙 Dark"}
    </button>
  );
}
