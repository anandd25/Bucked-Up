import React, { useMemo } from "react";
import { inr, todayISO } from "../lib/finance.js";
import { Icon } from "../lib/icons.jsx";

const COLORS = ["#6c7bff", "#34d399", "#fbbf24", "#f87171", "#a78bfa", "#22d3ee", "#fb923c"];

export function Confetti() {
  const pieces = useMemo(
    () => Array.from({ length: 90 }, (_, i) => ({
      id: i, left: Math.random() * 100, delay: Math.random() * 1.5, dur: 2.8 + Math.random() * 2.2,
      size: 6 + Math.random() * 8, color: COLORS[i % COLORS.length], rot: Math.random() * 360, round: i % 3 === 0,
    })),
    []
  );
  return (
    <div className="confetti" aria-hidden="true">
      {pieces.map((p) => (
        <i key={p.id} style={{ left: `${p.left}%`, width: p.size, height: p.size * (p.round ? 1 : 0.5), background: p.color, borderRadius: p.round ? "50%" : 2, animationDelay: `${p.delay}s`, animationDuration: `${p.dur}s`, transform: `rotate(${p.rot}deg)` }} />
      ))}
    </div>
  );
}

export function Celebration({ goal, onClose, onViewCoupons }) {
  const days = Math.max(0, Math.round((new Date(todayISO()) - new Date(goal.createdAt || todayISO())) / 86400000));
  return (
    <div className="overlay" role="dialog" aria-modal="true" aria-label="Goal reached">
      <Confetti />
      <div className="celebrate-card">
        <div className="trophy"><Icon name="trophy" size={72} strokeWidth={1.5} /></div>
        <h2>Goal reached!</h2>
        <p className="big-msg">You saved <b>{inr(goal.target)}</b> for <b>{goal.name}</b>.</p>
        <p className="muted">{days > 0 ? `${days} days. ` : ""}+50 points</p>
        {goal.coupon && (
          <div className="coupon-win">
            <div className="row" style={{ justifyContent: "center" }}><Icon name="ticket" size={16} /> You won a coupon!</div>
            <b className="row" style={{ justifyContent: "center" }}><Icon name={goal.coupon.icon} size={18} /> {goal.coupon.offer}</b> <span className="muted small">{goal.coupon.title}</span>
          </div>
        )}

        <div className="row">
          <button className="btn primary" autoFocus onClick={onClose}>Awesome!</button>
          {goal.coupon && <button className="btn ghost" onClick={onViewCoupons}>View my coupons</button>}
        </div>
      </div>
    </div>
  );
}

export function Toasts({ items, onDismiss }) {
  return (
    <div className="toasts" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className="toast" onClick={() => onDismiss(t.id)}>
          <span className="toast-icon"><Icon name={t.icon} size={26} /></span>
          <span><b>{t.title}</b>{t.body && <span className="muted small"><br />{t.body}</span>}</span>
        </div>
      ))}
    </div>
  );
}
