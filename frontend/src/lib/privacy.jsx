import React, { createContext, useContext, useEffect, useState } from "react";
import { Eye, EyeOff } from "lucide-react";

const KEY = "bucked-up-privacy";
const Ctx = createContext({ hidden: false, toggle: () => {} });

/** Remembers whether amounts are hidden and flags the page, so one CSS rule can blur every figure. */
export function PrivacyProvider({ children }) {
  const [hidden, setHidden] = useState(() => {
    try {
      return localStorage.getItem(KEY) === "1";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    document.documentElement.dataset.privacy = hidden ? "on" : "off";
    try {
      localStorage.setItem(KEY, hidden ? "1" : "0");
    } catch {
      /* storage unavailable */
    }
  }, [hidden]);
  return <Ctx.Provider value={{ hidden, toggle: () => setHidden((h) => !h) }}>{children}</Ctx.Provider>;
}

export const usePrivacy = () => useContext(Ctx);

/** Frosted-glass eye button. */
export function PrivacyToggle({ className = "" }) {
  const { hidden, toggle } = usePrivacy();
  const label = hidden ? "Show amounts" : "Hide amounts";
  return (
    <button type="button" className={`privacy-btn ${className}`} onClick={toggle} aria-pressed={hidden} aria-label={label} title={label}>
      {hidden ? <EyeOff size={16} strokeWidth={1.9} /> : <Eye size={16} strokeWidth={1.9} />}
    </button>
  );
}
