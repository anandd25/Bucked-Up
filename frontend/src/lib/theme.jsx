import React, { createContext, useContext, useEffect, useState } from "react";
import { Icon } from "./icons.jsx";

const KEY = "upi-copilot-theme";
const Ctx = createContext({ theme: "light", toggle: () => {}, chart: {} });

// Recharts needs real colour values (CSS variables do not work in SVG attributes).
const CHART = {
  light: { grid: "#d5dbe8", axis: "#475069", tipBg: "#ffffff", tipBorder: "#d5dbe8", text: "#0a0d1a", cursor: "#00000008", green: "#15803d", red: "#dc2626", amber: "#b45309", accent: "#4338ca" },
  dark: { grid: "#262626", axis: "#a3a3a3", tipBg: "#0a0a0a", tipBorder: "#262626", text: "#f5f5f5", cursor: "#ffffff12", green: "#4ade80", red: "#f87171", amber: "#fbbf24", accent: "#818cf8" },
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
      <Icon name={dark ? "sun" : "moon"} size={16} /> {dark ? "Light" : "Dark"}
    </button>
  );
}
