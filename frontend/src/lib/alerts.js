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
        avg
          ? `Your other ${t.category} payments average ${inr(avg)} (${peers.length} payments). This one is ${inr(t.amount)}.`
          : `There is little ${t.category} history to compare with, and this amount is large on its own.`,
        "Payments more than 3 times the category average, or 10,000 and above with no history, are flagged.",
        "If you made this purchase on purpose, mark it as expected. If you don't recognise it, check it in your UPI app and contact your bank.",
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
        `${g.length} transactions share the same date, amount and merchant, so they may be one payment recorded twice.`,
        "Genuine repeat purchases can look the same. Check your statement before removing one.",
        `Marking the extra ${g.length - 1} as duplicate keeps them in your records but leaves them out of totals, charts and budgets.`,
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
          `The same amount went to ${t.merchant} in ${new Set(g.map((x) => monthKey(x.date))).size} separate months, which looks like a subscription.`,
          "It is not in your Subscriptions & Bills list, so you will not get a reminder before the next charge.",
          `Tracking it adds ${inr(t.amount)} a month to your commitments and schedules a reminder. If you no longer use it, cancel it with the provider.`,
        ],
        stats: [{ label: "Amount", value: inr(t.amount) }, { label: "Times seen", value: g.length }, { label: "Yearly cost", value: inr(t.amount * 12) }],
        evidence: g, data: { merchant: t.merchant, amount: t.amount, category: t.category }, actions: ["track"],
      });
    });

  // 4. Unexpected expenses: uncategorised/unknown merchants, or large one-off payments to a new merchant
  const merchantCount = {};
  debits.forEach((t) => (merchantCount[t.merchant] = (merchantCount[t.merchant] || 0) + 1));
  debits
    .filter((t) => !unusualIds.has(t.id) && (t.category === "Other" || (merchantCount[t.merchant] === 1 && t.amount >= 3000)))
    .forEach((t) => {
      const unknown = t.category === "Other";
      out.push({
        id: `unexpected:${t.id}`, type: "unexpected", severity: unknown ? "medium" : "low", date: t.date,
        title: unknown ? `Unrecognised payment: ${t.merchant}` : `Large one-off payment: ${t.merchant}`,
        summary: `${inr(t.amount)} on ${t.date}${unknown ? ", could not be categorised" : ", first payment to this merchant"}`,
        explain: [
          unknown
            ? "The merchant did not match any known category or any correction you made, so it sits in Other."
            : `This is your only payment to ${t.merchant} and the amount is ${inr(t.amount)} or more.`,
          "Confirm that you recognise it. If it is valid, set the right category in the Transaction Table so the copilot remembers it next time.",
          "If you do not recognise it, check your UPI app and contact your bank. Never share your UPI PIN or OTP.",
        ],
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
          ? `You have spent ${inr(r.spent - r.planned)} more than the ${inr(r.planned)} planned for ${r.category} this month.`
          : kind === "near"
          ? `You have used ${Math.round(r.pct)}% of the ${r.category} budget. Your alert threshold is ${threshold}%.`
          : `At ${inr(r.dailyRate)} per day so far, ${r.category} would reach about ${inr(r.projected)} by the end of the month, ${inr(r.exceedBy)} over plan.`,
        r.safeDaily > 0 && r.pct < 100 ? `To stay within budget, keep ${r.category} spending to about ${inr(r.safeDaily)} per day for the rest of the month.` : "Consider raising the limit if this level of spending is now normal.",
        `The projection is spent so far divided by ${elapsed} days elapsed, times ${dim} days in the month. It is an estimate, not a guarantee.`,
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
        `You asked to be reminded ${r.daysBefore} day(s) before the due date of ${s.nextDue}.`,
        "This app does not make payments. Pay it yourself in your UPI or bank app, then mark it as paid here to schedule the next reminder.",
      ],
      stats: [{ label: "Amount", value: inr(s.amount) }, { label: "Due", value: s.nextDue }, { label: "Cycle", value: s.cycle }, { label: "Group", value: s.group || "Other" }],
      evidence: [], data: { subId: s.id }, actions: ["paid", "openSubs"],
    });
  });

  return out.sort((a, b) => SEV[a.severity] - SEV[b.severity] || b.date.localeCompare(a.date));
}
