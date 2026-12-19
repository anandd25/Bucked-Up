import React, { useMemo } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import Money from "./Money.jsx";
import { monthKey } from "../lib/finance.js";
import { useTheme } from "../lib/theme.jsx";

/** Floating tooltip: tabular amounts with a coloured swatch per series. */
function ChartTip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  const title = label ?? payload[0]?.payload?.name;
  return (
    <div className="chart-tip">
      {title ? <div className="chart-tip-title">{title}</div> : null}
      {payload.map((p, i) => (
        <div key={i} className="chart-tip-row">
          <i style={{ background: p.color || p.payload?.fill || p.fill }} />
          <span>{p.name}</span>
          <Money value={p.value} />
        </div>
      ))}
    </div>
  );
}

const ANIM = { animationDuration: 700, animationEasing: "ease-out" };

/** `txns` must already be filtered to the selected date range. The two main charts show first; the rest are tucked away. */
export default function Charts({ txns }) {
  const { chart: c } = useTheme();
  const axis = { stroke: c.axis, fontSize: 12, tickLine: false, axisLine: { stroke: c.grid } };
  const legend = { wrapperStyle: { color: c.text, fontSize: 12 } };
  const tip = <ChartTip />;

  const data = useMemo(() => {
    const active = txns.filter((t) => t.status !== "duplicate");
    const debits = active.filter((t) => t.type === "debit");

    const cat = {};
    debits.forEach((t) => (cat[t.category] = (cat[t.category] || 0) + t.amount));
    const byCat = Object.entries(cat).map(([name, value]) => ({ name, value })).sort((a, b) => b.value - a.value);

    const months = {};
    active.forEach((t) => {
      const m = (months[monthKey(t.date)] ||= { month: monthKey(t.date), Debit: 0, Credit: 0 });
      if (t.type === "debit") m.Debit += t.amount;
      else m.Credit += t.amount;
    });
    const monthly = Object.values(months).sort((a, b) => a.month.localeCompare(b.month));

    const days = {};
    debits.forEach((t) => (days[t.date] = (days[t.date] || 0) + t.amount));
    const daily = Object.entries(days).sort().map(([date, Spend]) => ({ date: date.slice(5), Spend }));
    return { byCat, monthly, daily };
  }, [txns]);

  const cats = data.byCat.map((d, i) => ({ ...d, fill: c.cats[i % c.cats.length] }));
  const empty = <p className="muted">No spending in this date range.</p>;

  const donut = (
    <div className="card">
      <h3>Spend by category</h3>
      {cats.length ? (
        <ResponsiveContainer width="100%" height={260}>
          <PieChart>
            <Pie data={cats} dataKey="value" nameKey="name" innerRadius={62} outerRadius={98} paddingAngle={2} stroke={c.tipBg} {...ANIM}>
              {cats.map((d) => <Cell key={d.name} fill={d.fill} />)}
            </Pie>
            <Tooltip content={tip} />
            <Legend {...legend} />
          </PieChart>
        </ResponsiveContainer>
      ) : empty}
    </div>
  );

  const inOut = (
    <div className="card">
      <h3>Money in vs out</h3>
      {data.monthly.length ? (
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={data.monthly} barGap={4}>
            <CartesianGrid stroke={c.grid} vertical={false} />
            <XAxis dataKey="month" {...axis} />
            <YAxis {...axis} width={48} />
            <Tooltip content={tip} cursor={{ fill: c.cursor }} />
            <Legend {...legend} />
            <Bar dataKey="Debit" fill={c.red} radius={[6, 6, 0, 0]} {...ANIM} />
            <Bar dataKey="Credit" fill={c.green} radius={[6, 6, 0, 0]} {...ANIM} />
          </BarChart>
        </ResponsiveContainer>
      ) : empty}
    </div>
  );

  return (
    <>
      <div className="chart-grid">
        {donut}
        {inOut}
      </div>
      <details className="card disclose">
        <summary>More charts <span className="muted small">Category bars and daily spend</span></summary>
        <div className="disclose-body">
          <div className="chart-grid">
            <div>
              <h3>Category bars</h3>
              {cats.length ? (
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={cats}>
                    <CartesianGrid stroke={c.grid} vertical={false} />
                    <XAxis dataKey="name" {...axis} />
                    <YAxis {...axis} width={48} />
                    <Tooltip content={tip} cursor={{ fill: c.cursor }} />
                    <Bar dataKey="value" name="Spent" radius={[6, 6, 0, 0]} {...ANIM}>
                      {cats.map((d) => <Cell key={d.name} fill={d.fill} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              ) : empty}
            </div>
            <div>
              <h3>Daily spend</h3>
              {data.daily.length ? (
                <ResponsiveContainer width="100%" height={240}>
                  <LineChart data={data.daily}>
                    <CartesianGrid stroke={c.grid} vertical={false} />
                    <XAxis dataKey="date" {...axis} />
                    <YAxis {...axis} width={48} />
                    <Tooltip content={tip} cursor={{ stroke: c.axis, strokeWidth: 1, strokeDasharray: "4 4" }} />
                    <Line type="monotone" dataKey="Spend" stroke={c.red} strokeWidth={2} dot={false} activeDot={{ r: 5, stroke: c.tipBg, strokeWidth: 2 }} {...ANIM} />
                  </LineChart>
                </ResponsiveContainer>
              ) : empty}
            </div>
          </div>
        </div>
      </details>
    </>
  );
}
