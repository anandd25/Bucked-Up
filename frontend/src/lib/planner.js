// Goal planning helpers (stand-in for the Budgeting agent). All figures are estimates from past spending.
import { addDaysISO, daysAgoISO, daysUntilISO, findUnusual, monthKey, todayISO } from "./finance.js";

export const SEG_COLORS = {
  Needs: "#818cf8",
  Entertainment: "#c084fc",
  Shopping: "#fb923c",
  Travel: "#22d3ee",
  Other: "#94a3b8",
  Goals: "#fbbf24",
  Surplus: "#4ade80", // green: money left over
};

// How much of each category is realistically cuttable (share of typical spend). Health is never suggested.
export const CUT_LIMITS = { Entertainment: 0.5, Shopping: 0.4, Other: 0.4, Travel: 0.25, Food: 0.15, Bills: 0.05 };

const round10 = (n) => Math.round(n / 10) * 10;

/** Typical monthly income and spend, ignoring duplicates and one-off outliers. */
export function typicalMonth(txns, profile) {
  const today = todayISO();
  const from = daysAgoISO(89);
  const win = txns.filter((t) => t.status !== "duplicate" && t.date >= from && t.date <= today);
  const outliers = new Set(findUnusual(txns).map((t) => t.id));
  const first = win.length ? win.map((t) => t.date).sort()[0] : today;
  const spanDays = Math.min(90, Math.max(30, -daysUntilISO(first) + 1));
  const months = spanDays / 30.44;

  const byCat = {};
  win
    .filter((t) => t.type === "debit" && !outliers.has(t.id))
    .forEach((t) => (byCat[t.category] = (byCat[t.category] || 0) + t.amount));
  Object.keys(byCat).forEach((k) => (byCat[k] = Math.round(byCat[k] / months)));

  const credits = win.filter((t) => t.type === "credit");
  const creditMonths = new Set(credits.map((t) => monthKey(t.date))).size;
  let income = 0;
  let incomeSource = "none";
  if (profile.monthlyIncome > 0) {
    income = profile.monthlyIncome;
    incomeSource = "profile";
  } else if (credits.length) {
    income = Math.round(credits.reduce((s, t) => s + t.amount, 0) / creditMonths);
    incomeSource = "history";
  }
  const spend = Object.values(byCat).reduce((s, v) => s + v, 0);
  return { income, incomeSource, byCat, spend, surplus: income - spend, outliersExcluded: outliers.size };
}

/** Group category spend into the bar segments and add goals/surplus. */
export function buildSegments(byCat, income, goalAmt = 0) {
  const g = (k) => byCat[k] || 0;
  const spendSegs = [
    { label: "Needs", detail: "Bills, Health, Food", amount: g("Bills") + g("Health") + g("Food") },
    { label: "Entertainment", detail: "Entertainment", amount: g("Entertainment") },
    { label: "Shopping", detail: "Shopping", amount: g("Shopping") },
    { label: "Travel", detail: "Travel", amount: g("Travel") },
    { label: "Other", detail: "Other", amount: g("Other") },
  ];
  const spend = spendSegs.reduce((s, x) => s + x.amount, 0);
  const surplus = Math.max(0, income - spend - goalAmt);
  const segs = [...spendSegs, ...(goalAmt > 0 ? [{ label: "Goals", detail: "Saving for your goals", amount: goalAmt }] : []), { label: "Surplus", detail: "Left over", amount: surplus }]
    .filter((s) => s.amount > 0)
    .map((s) => ({ ...s, color: SEG_COLORS[s.label] }));
  return { segs, total: Math.max(income, spend + goalAmt, 1), over: Math.max(0, spend + goalAmt - income) };
}

export function goalMath(g) {
  const remaining = Math.max(0, g.target - g.saved);
  const days = daysUntilISO(g.targetDate);
  const months = Math.max(1, Math.ceil(days / 30.44));
  return {
    ...g, remaining, days, months, pastDue: days < 0,
    done: remaining === 0,
    required: Math.ceil(remaining / months),
    progress: g.target ? Math.min(100, (g.saved / g.target) * 100) : 0,
  };
}

/** Combined plan for all goals: required saving per month, shortfall and where to cut. */
export function planGoals(goals, base) {
  const items = goals.map(goalMath);
  const open = items.filter((g) => !g.done);
  const required = open.reduce((s, g) => s + g.required, 0);
  const remaining = open.reduce((s, g) => s + g.remaining, 0);
  const free = Math.max(0, base.surplus);
  const gap = Math.max(0, required - free);

  const caps = Object.entries(CUT_LIMITS)
    .map(([category, pct]) => ({ category, pct, current: base.byCat[category] || 0, cap: Math.round((base.byCat[category] || 0) * pct) }))
    .filter((c) => c.cap > 0);
  const totalCap = caps.reduce((s, c) => s + c.cap, 0);
  const share = gap === 0 || totalCap === 0 ? 0 : Math.min(1, gap / totalCap);
  const cuts = gap === 0 ? [] : caps
    .map((c) => {
      const cut = Math.min(c.cap, round10(c.cap * share));
      return { ...c, cut, newAmount: c.current - cut, cutPct: c.current ? Math.round((cut / c.current) * 100) : 0 };
    })
    .filter((c) => c.cut > 0)
    .sort((a, b) => b.cut - a.cut);
  const cutTotal = cuts.reduce((s, c) => s + c.cut, 0);
  const shortfall = Math.max(0, gap - cutTotal - 10); // 10 = rounding tolerance

  const maxMonthly = free + totalCap;
  const earliest = remaining > 0 && maxMonthly > 0 ? addDaysISO(todayISO(), Math.ceil((remaining / maxMonthly) * 30.44)) : null;
  const atCurrent = remaining > 0 && free > 0 ? addDaysISO(todayISO(), Math.ceil((remaining / free) * 30.44)) : null;

  return { items, required, remaining, free, gap, cuts, cutTotal, shortfall, earliest, atCurrent, onTrack: gap === 0 };
}
