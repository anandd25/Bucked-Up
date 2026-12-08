import React from "react";
import { BADGES, levelFor } from "../lib/rewards.js";
import { Icon } from "../lib/icons.jsx";

export default function Rewards({ badges, goals }) {
  const earned = BADGES.filter((b) => badges[b.id]);
  const points = earned.reduce((s, b) => s + b.points, 0);
  const lv = levelFor(points);
  const won = goals.filter((g) => g.target > 0 && g.saved >= g.target);

  return (
    <div className="card">
      <div className="row between">
        <h3 style={{ margin: 0 }}>Rewards</h3>
        <span className="muted small">{earned.length} of {BADGES.length} badges</span>
      </div>
      <div className="level">
        <span className="level-icon"><Icon name={lv.icon} size={38} strokeWidth={1.5} /></span>
        <div style={{ flex: 1 }}>
          <div className="row between"><b>{lv.name}</b><span className="muted small">{points} points</span></div>
          <div className="bar" style={{ margin: "6px 0" }}><div className="fill warn" style={{ width: `${lv.progress}%` }} /></div>
          <span className="muted small">{lv.next ? `${lv.toNext} more points to reach ${lv.next.name}` : "Top level reached"}</span>
        </div>
      </div>

      <div className="badge-grid">
        {BADGES.map((b) => {
          const on = badges[b.id];
          return (
            <div key={b.id} className={on ? "badge-card on" : "badge-card"} title={b.desc}>
              <span className="badge-emoji"><Icon name={on ? b.icon : "lock"} size={28} /></span>
              <b>{b.title}</b>
              <span className="muted small">{b.desc}</span>
              <span className="small">{on ? `+${b.points} pts · ${on}` : `${b.points} pts`}</span>
            </div>
          );
        })}
      </div>

      {won.length > 0 && (
        <>
          <h4 className="sub">Goals you achieved</h4>
          {won.map((g) => (
            <div key={g.id} className="list-row"><span className="row"><Icon name="trophy" size={16} /> <b>{g.name}</b></span><span className="muted small">{g.reachedAt ? `reached ${g.reachedAt}` : "reached"}</span></div>
          ))}
        </>
      )}

    </div>
  );
}
