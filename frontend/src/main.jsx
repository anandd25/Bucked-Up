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

createRoot(document.getElementById("root")).render(
  <ThemeProvider>
    <PrivacyProvider>
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    </PrivacyProvider>
  </ThemeProvider>
);
