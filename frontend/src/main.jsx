import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import { ThemeProvider } from "./lib/theme.jsx";
import { PrivacyProvider } from "./lib/privacy.jsx";
import "@fontsource-variable/inter";
import "@fontsource-variable/plus-jakarta-sans";
import "@fontsource-variable/jetbrains-mono";
import "@fontsource/bungee";
import "@fontsource/instrument-serif";
import "@fontsource/instrument-serif/400-italic.css";
import "./styles.css";

// Spotlight effect: cards glow under the cursor (position passed to CSS as --mx / --my).
document.addEventListener("pointermove", (e) => {
  const card = e.target instanceof Element ? e.target.closest(".card, .coupon, .alert-row, .badge-card") : null;
  if (!card) return;
  const r = card.getBoundingClientRect();
  card.style.setProperty("--mx", `${e.clientX - r.left}px`);
  card.style.setProperty("--my", `${e.clientY - r.top}px`);
});

createRoot(document.getElementById("root")).render(
  <ThemeProvider>
    <PrivacyProvider>
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    </PrivacyProvider>
  </ThemeProvider>
);
