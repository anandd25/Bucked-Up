import React from "react";

const split = (value, fixed) => {
  const n = Number(value) || 0;
  const abs = Math.abs(n);
  const hasPaise = Math.round(abs * 100) % 100 !== 0;
  const showDec = fixed || hasPaise;
  const parts = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: showDec ? 2 : 0,
    maximumFractionDigits: showDec ? 2 : 0,
  }).format(abs).split(".");
  return { whole: parts[0], dec: parts[1], neg: n < 0 };
};

/**
 * A rupee amount where the symbol and the paise are smaller and muted, so the whole-rupee figure reads first.
 *   <Money value={1234.5} />            ₹1,234.50
 *   <Money value={t.amount} sign="-" /> -₹1,234  (sign is shown as given)
 * `fixed` always shows two decimals (use it in table columns so they line up). Privacy mode blurs it through CSS.
 */
export default function Money({ value, sign, fixed = false, tone, size, className = "" }) {
  const { whole, dec, neg } = split(value, fixed);
  const prefix = sign ?? (neg ? "-" : "");
  const cls = ["money", size && `money-${size}`, tone && `tone-${tone}`, className].filter(Boolean).join(" ");
  return (
    <span className={cls}>
      {prefix && <span className="sgn">{prefix}</span>}
      <span className="cur">₹</span>
      <span className="whole">{whole}</span>
      {dec !== undefined && <span className="dec">.{dec}</span>}
    </span>
  );
}
