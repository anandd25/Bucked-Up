import React, { useState } from "react";
import { daysUntilISO } from "../lib/finance.js";
import { BADGE_COUPONS } from "../lib/coupons.js";
import { BADGES } from "../lib/rewards.js";

const FILTERS = ["active", "used", "expired", "all"];
const stateOf = (c) => (c.status === "used" ? "used" : daysUntilISO(c.expiresAt) < 0 ? "expired" : "active");

export default function Coupons({ coupons, setCoupons, setPage }) {
  const [filter, setFilter] = useState("active");
  const [copied, setCopied] = useState("");

  const update = (id, patch) => setCoupons((all) => all.map((c) => (c.id === id ? { ...c, ...patch } : c)));
  const copy = async (c) => {
    try { await navigator.clipboard.writeText(c.code); } catch { /* clipboard unavailable */ }
    setCopied(c.id);
    setTimeout(() => setCopied(""), 1500);
  };

  const list = coupons.filter((c) => filter === "all" || stateOf(c) === filter);
  const count = (f) => coupons.filter((c) => f === "all" || stateOf(c) === f).length;
  const unrevealed = coupons.filter((c) => c.status === "new" && stateOf(c) === "active").length;

  return (
    <div className="stack">
      <div className="card">
        <h3>🎟️ Your coupons</h3>
        <p className="muted">
          Earn coupons by reaching goals and unlocking badges. {unrevealed > 0 && <b className="pos">{unrevealed} new coupon(s) waiting to be scratched.</b>}
        </p>
        <p className="muted small">
          These are sample offers for the demo, from fictional brands. Real coupons need partner integrations. Redeeming happens on the partner's site. This app never makes payments or asks for banking details.
        </p>
        <div className="row">
          {FILTERS.map((f) => (
            <button key={f} className={filter === f ? "chip active-chip" : "chip"} onClick={() => setFilter(f)}>{f[0].toUpperCase() + f.slice(1)} ({count(f)})</button>
          ))}
        </div>
      </div>

      <div className="coupon-grid">
        {list.map((c) => {
          const st = stateOf(c);
          const left = daysUntilISO(c.expiresAt);
          return (
            <div key={c.id} className={`coupon ${st}`}>
              <div className="coupon-main">
                <div className="coupon-icon">{c.icon}</div>
                <div>
                  <div className="coupon-offer">{c.offer}</div>
                  <b>{c.title}</b>
                  <div className="muted small">{c.brand}</div>
                  <div className="muted small">{c.reason}</div>
                </div>
              </div>
              <div className="coupon-stub">
                {st === "active" && c.status === "new" && (
                  <button className="scratch" onClick={() => update(c.id, { status: "revealed" })}>
                    <span>Scratch to reveal</span>
                  </button>
                )}
                {c.status !== "new" && (
                  <>
                    <code className="code">{c.code}</code>
                    <div className="row">
                      <button className="btn ghost sm" onClick={() => copy(c)}>{copied === c.id ? "Copied" : "Copy code"}</button>
                      {st === "active" && <button className="btn primary sm" onClick={() => update(c.id, { status: "used" })}>Mark as used</button>}
                    </div>
                  </>
                )}
                <span className="muted small">
                  {st === "used" ? "Used" : st === "expired" ? `Expired ${c.expiresAt}` : `Valid until ${c.expiresAt} (${left} days)`}
                </span>
              </div>
            </div>
          );
        })}
      </div>
      {!list.length && <div className="card muted">No {filter === "all" ? "" : filter} coupons here yet.</div>}

      <div className="card">
        <h3>How to earn more</h3>
        <div className="list-row"><span>🏆 Reach any savings goal</span><span className="muted small">A coupon matched to what you saved for</span></div>
        {Object.entries(BADGE_COUPONS).map(([id, c]) => {
          const b = BADGES.find((x) => x.id === id);
          const got = coupons.some((x) => x.source === `badge:${id}`);
          return (
            <div key={id} className="list-row">
              <span>{b.icon} {b.title}: {b.desc}</span>
              <span className={got ? "pill green" : "muted small"}>{got ? "earned" : c.title}</span>
            </div>
          );
        })}
        <button className="btn ghost" style={{ marginTop: 12 }} onClick={() => setPage("goals")}>Go to Goals</button>
      </div>
    </div>
  );
}
