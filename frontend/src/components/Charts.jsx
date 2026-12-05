import React, { useMemo } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { inr, monthKey } from "../lib/finance.js";

const COLORS = ["#6c7bff", "#34d399", "#fbbf24", "#f87171", "#a78bfa", "#22d3ee", "#fb923c", "#94a3b8"];
const tip = {
  contentStyle: { background: "#1f2440", border: "1px solid #2b3157", borderRadius: 8, color: "#e8eaf6" },
  itemStyle: { color: "#e8eaf6" },
  formatter: (v) => inr(v),
};
const axis = { stroke: "#9aa0c3", fontSize: 12 };

/** `txns` must already be filtered to the selected date range. */
export default function Charts({ txns }) {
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

  const empty = <p className="muted">No spending in this date range.</p>;

  return (
    <div className="chart-grid">
      <div className="card">
        <h3>Spend by category (pie)</h3>
        {data.byCat.length ? (
          <ResponsiveContainer width="100%" height={260}>
            <PieChart>
              <Pie data={data.byCat} dataKey="value" nameKey="name" innerRadius={55} outerRadius={95} paddingAngle={2}>
                {data.byCat.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
              </Pie>
              <Tooltip {...tip} />
              <Legend />
            </PieChart>
          </ResponsiveContainer>
        ) : empty}
      </div>

      <div className="card">
        <h3>Spend by category (bar)</h3>
        {data.byCat.length ? (
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={data.byCat}>
              <CartesianGrid stroke="#2b3157" strokeDasharray="3 3" />
              <XAxis dataKey="name" {...axis} />
              <YAxis {...axis} />
              <Tooltip {...tip} cursor={{ fill: "#ffffff10" }} />
              <Bar dataKey="value" name="Spent" radius={[4, 4, 0, 0]}>
                {data.byCat.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        ) : empty}
      </div>

      <div className="card">
        <h3>Debit vs credit by month</h3>
        {data.monthly.length ? (
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={data.monthly}>
              <CartesianGrid stroke="#2b3157" strokeDasharray="3 3" />
              <XAxis dataKey="month" {...axis} />
              <YAxis {...axis} />
              <Tooltip {...tip} cursor={{ fill: "#ffffff10" }} />
              <Legend />
              <Bar dataKey="Debit" fill="#f87171" radius={[4, 4, 0, 0]} />
              <Bar dataKey="Credit" fill="#34d399" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        ) : empty}
      </div>

      <div className="card">
        <h3>Daily spend</h3>
        {data.daily.length ? (
          <ResponsiveContainer width="100%" height={260}>
            <LineChart data={data.daily}>
              <CartesianGrid stroke="#2b3157" strokeDasharray="3 3" />
              <XAxis dataKey="date" {...axis} />
              <YAxis {...axis} />
              <Tooltip {...tip} />
              <Line type="monotone" dataKey="Spend" stroke="#6c7bff" strokeWidth={2} dot={{ r: 3 }} />
            </LineChart>
          </ResponsiveContainer>
        ) : empty}
      </div>
    </div>
  );
}
