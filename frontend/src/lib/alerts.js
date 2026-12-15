// Stand-in for the Analysis + Reminders agents. Each alert has a stable id so dismissals persist.
import {
  budgetProjection, dupKey, daysUntilISO, findUnusual, getRemind, inr, monthKey, remindDate, thisMonth, todayISO,
} from "./finance.js";

export const ALERT_TYPES = {
  budget: "Budget",
  reminder: "Reminder",
  unusual: "Unusual spend",
  duplicate: "Duplicate",
  recurring: "Recurring",
  unexpected: "Unexpected",
};
const SEV = { high: 0, medium: 1, low: 2 };
const sum = (a) => a.reduce((s, v) => s + v, 0);

export const groupForCategory = (c) => (c === "Entertainment" ? "Entertainment" : c === "Bills" ? "Needs" : "Other");

export function buildAlerts({ txns, budgets, subs, profile }) {
  const out = [];
  const today = todayISO();
  const active = txns.filter((t) => t.status !== "duplicate");
  const debits = active.filter((t) => t.type === "debit");

  // 1. Unusual spending
  const unusual = findUnusual(txns);
  const unusualIds = new Set(unusual.map((t) => t.id));
  unusual.forEach((t) => {
    const peers = debits.filter((p) => p.category === t.category && p.id !== t.id).map((p) => p.amount);
    const avg = peers.length ? Math.round(sum(peers) / peers.length) : 0;
    out.push({
      id: `unusual:${t.id}`, type: "unusual", severity: t.amount >= 10000 ? "high" : "medium", date: t.date,
      title: `Unusually large ${t.category} expense: ${t.merchant}`,
      summary: `${inr(t.amount)} on ${t.date}${avg ? `, ${(t.amount / avg).toFixed(1)}x your usual ${t.category} spend` : ""}`,
      explain: [
        avg ? `Usual ${t.category} payment: ${inr(avg)}. This one: ${inr(t.amount)}.` : `Large amount with no ${t.category} history.`,
        "Don't recognise it? Check your UPI app or bank.",
      ],
      stats: [{ label: "Amount", value: inr(t.amount) }, { label: "Category average", value: avg ? inr(avg) : "n/a" }, { label: "Date", value: t.date }],
      evidence: [t], actions: ["viewTxns"],
    });
  });

  // 2. Duplicates (same date, amount, direction and merchant, both still counted)
  const groups = {};
  active.forEach((t) => (groups[dupKey(t)] ||= []).push(t));
  Object.values(groups).filter((g) => g.length > 1).forEach((g) => {
    const t = g[0];
    out.push({
      id: `duplicate:${g.map((x) => x.id).sort().join("+")}`, type: "duplicate", severity: "medium", date: t.date,
      title: `Possible duplicate: ${t.merchant} ${inr(t.amount)}`,
      summary: `${g.length} identical payments on ${t.date}`,
      explain: [
        `${g.length} payments with the same date, amount and merchant.`,
        "Marked copies stay listed but leave totals.",
      ],
      stats: [{ label: "Copies", value: g.length }, { label: "Amount each", value: inr(t.amount) }, { label: "Possible overcount", value: inr(t.amount * (g.length - 1)) }],
      evidence: g, actions: ["markDup", "viewTxns"],
    });
  });

  // 3. Recurring payments not yet tracked
  const rec = {};
  debits.forEach((t) => (rec[`${t.merchant.toLowerCase()}|${t.amount}`] ||= []).push(t));
  Object.values(rec)
    .filter((g) => new Set(g.map((t) => monthKey(t.date))).size >= 2)
    .filter((g) => !subs.some((s) => s.name.toLowerCase().includes(g[0].merchant.toLowerCase())))
    .forEach((g) => {
      const t = g[0];
      out.push({
        id: `recurring:${t.merchant.toLowerCase()}|${t.amount}`, type: "recurring", severity: "low", date: g.map((x) => x.date).sort().pop(),
        title: `Recurring payment detected: ${t.merchant}`,
        summary: `${inr(t.amount)} paid in ${g.length} different months, not tracked yet`,
        explain: [
          `Same amount to ${t.merchant} in ${new Set(g.map((x) => monthKey(x.date))).size} months.`,
          "Track it to get a reminder before the next charge.",
        ],
        stats: [{ label: "Amount", value: inr(t.amount) }, { label: "Times seen", value: g.length }, { label: "Yearly cost", value: inr(t.amount * 12) }],
        evidence: g, data: { merchant: t.merchant, amount: t.amount, category: t.category }, actions: ["track"],
      });
    });

  // 4. Unexpected expenses: uncategorised/unknown merchants, or large one-off payments to a new merchant
  const merchantCount = {};
  debits.forEach((t) => (merchantCount[t.merchant] = (merchantCount[t.merchant] || 0) + 1));
  // Uncategorised rows become ONE alert (a real statement can have hundreds; one alert each would bury the useful ones).
  const uncategorised = debits.filter((t) => !unusualIds.has(t.id) && t.category === "Other");
  if (uncategorised.length) {
    const total = uncategorised.reduce((s, t) => s + t.amount, 0);
    const latest = uncategorised.reduce((m, t) => (t.date > m ? t.date : m), uncategorised[0].date);
    out.push({
      id: `uncategorised:${uncategorised.length}:${latest}`, type: "unexpected", severity: uncategorised.length >= 10 ? "medium" : "low", date: latest,
      title: `${uncategorised.length} payment${uncategorised.length > 1 ? "s" : ""} not categorised`,
      summary: `${inr(total)} filed under Other`,
      explain: ["Use AI categorise on the Transactions page to sort them; you approve before anything changes.",
        "Transfers to people stay in Other unless the UPI note says what they were for."],
      stats: [{ label: "Payments", value: String(uncategorised.length) }, { label: "Amount", value: inr(total) }],
      evidence: uncategorised.slice(0, 50), actions: ["viewTxns"],
    });
  }
  debits
    .filter((t) => !unusualIds.has(t.id) && t.category !== "Other" && merchantCount[t.merchant] === 1 && t.amount >= 3000)
    .forEach((t) => {
      out.push({
        id: `unexpected:${t.id}`, type: "unexpected", severity: "low", date: t.date,
        title: `Large one-off payment: ${t.merchant}`,
        summary: `${inr(t.amount)} on ${t.date}, first payment to this merchant`,
        explain: [`Only payment to ${t.merchant}, and a large one.`,
          "Valid? Dismiss it. Not yours? Contact your bank. Never share your PIN or OTP."],
        stats: [{ label: "Amount", value: inr(t.amount) }, { label: "Category", value: t.category }, { label: "Date", value: t.date }],
        evidence: [t], actions: ["viewTxns"],
      });
    });

  // 5. Budget limits
  const threshold = profile.alertThreshold || 80;
  const { rows, elapsed, dim } = budgetProjection(txns, budgets);
  rows.filter((r) => r.planned > 0).forEach((r) => {
    let kind = null;
    if (r.pct >= 100) kind = "over";
    else if (r.pct >= threshold) kind = "near";
    else if (r.projected > r.planned && elapsed >= 5) kind = "pace";
    if (!kind) return;
    const evidence = debits.filter((t) => t.category === r.category && monthKey(t.date) === thisMonth());
    out.push({
      id: `budget:${r.category}:${thisMonth()}:${kind}`, type: "budget", severity: kind === "over" ? "high" : "medium", date: today,
      title: kind === "over" ? `${r.category} budget exceeded` : kind === "near" ? `${r.category} spending is near its limit` : `${r.category} is on pace to exceed its budget`,
      summary:
        kind === "pace"
          ? `${inr(r.spent)} spent of ${inr(r.planned)}, projected ${inr(r.projected)} by month end`
          : `${inr(r.spent)} of ${inr(r.planned)} used (${Math.round(r.pct)}%)`,
      explain: [
        kind === "over"
          ? `${inr(r.spent - r.planned)} over the ${inr(r.planned)} limit.`
          : kind === "near"
          ? `${Math.round(r.pct)}% used. Alert at ${threshold}%.`
          : `At ${inr(r.dailyRate)}/day, month end ≈ ${inr(r.projected)} (${inr(r.exceedBy)} over).`,
        r.safeDaily > 0 && r.pct < 100 ? `Stay under ${inr(r.safeDaily)}/day to be safe.` : "Raise the limit if this is your new normal.",
        `Estimate: spent ÷ ${elapsed} days × ${dim}.`,
      ],
      stats: [
        { label: "Planned", value: inr(r.planned) }, { label: "Spent", value: inr(r.spent) },
        { label: "Projected", value: inr(r.projected) }, { label: "Per day so far", value: inr(r.dailyRate) },
      ],
      evidence, actions: ["viewBudgets", "editBudget"],
    });
  });

  // 6. Reminders that have come due
  subs.forEach((s) => {
    const r = getRemind(s);
    if (!r.enabled || remindDate(s) > today) return;
    const d = daysUntilISO(s.nextDue);
    out.push({
      id: `reminder:${s.id}:${s.nextDue}`, type: "reminder", severity: d < 0 ? "high" : d <= 1 ? "medium" : "low", date: remindDate(s),
      title: d < 0 ? `${s.name} is overdue` : d === 0 ? `${s.name} is due today` : `${s.name} is due in ${d} day${d > 1 ? "s" : ""}`,
      summary: `${inr(s.amount)} ${s.cycle.toLowerCase()} ${s.kind}, due ${s.nextDue}`,
      explain: [
        `Reminder set ${r.daysBefore} day(s) before ${s.nextDue}.`,
        "Pay in your UPI app, then mark as paid. No payment is made here.",
      ],
      stats: [{ label: "Amount", value: inr(s.amount) }, { label: "Due", value: s.nextDue }, { label: "Cycle", value: s.cycle }, { label: "Group", value: s.group || "Other" }],
      evidence: [], data: { subId: s.id }, actions: ["paid", "openSubs"],
    });
  });

  return out.sort((a, b) => SEV[a.severity] - SEV[b.severity] || b.date.localeCompare(a.date));
}
