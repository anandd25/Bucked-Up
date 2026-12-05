// Client-side stand-ins for the backend agents. Replace with API calls later.
import { CATEGORIES } from "../data/mock.js";

export const inr = (n) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(n || 0);

const RULES = {
  Food: ["swiggy", "zomato", "starbucks", "restaurant", "cafe", "dominos", "mcdonald", "bigbasket", "blinkit"],
  Travel: ["uber", "ola", "irctc", "redbus", "indigo", "metro", "fuel", "petrol", "makemytrip"],
  Shopping: ["amazon", "flipkart", "myntra", "croma", "ajio", "meesho"],
  Entertainment: ["netflix", "spotify", "bookmyshow", "hotstar", "prime video", "youtube"],
  Bills: ["electricity", "bescom", "recharge", "jio", "airtel", "gas", "lpg", "cylinder", "indane", "water", "broadband", "insurance", "rent"],
  Health: ["pharmacy", "apollo", "hospital", "clinic", "medplus"],
  Income: ["salary", "interest", "refund", "cashback"],
};

/** rules = learned user corrections: [{ pattern, category }]. They win over built-in keywords. */
export function categorize(text, rules = []) {
  const t = (text || "").toLowerCase();
  const learned = rules.find((r) => t.includes(r.pattern));
  if (learned) return learned.category;
  for (const [cat, words] of Object.entries(RULES)) {
    if (words.some((w) => t.includes(w))) return cat;
  }
  return "Other";
}

const norm = (s) => (s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
export const dupKey = (t) => `${t.date}|${t.amount}|${t.type}|${norm(t.merchant)}`;

function splitCsvLine(line) {
  const out = [];
  let cur = "";
  let q = false;
  for (const ch of line) {
    if (ch === '"') q = !q;
    else if (ch === "," && !q) {
      out.push(cur.trim());
      cur = "";
    } else cur += ch;
  }
  out.push(cur.trim());
  return out;
}

function parseDate(v) {
  if (!v) return null;
  const s = v.trim();
  let m = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (m) return `${m[1]}-${m[2]}-${m[3]}`;
  m = s.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})/);
  if (m) {
    const y = m[3].length === 2 ? `20${m[3]}` : m[3];
    return `${y}-${m[2].padStart(2, "0")}-${m[1].padStart(2, "0")}`;
  }
  return null;
}

/** Parse CSV text into normalised transactions, flagging missing data. */
export function parseStatement(text, fileName = "statement.csv", rules = []) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (lines.length < 2) return { rows: [], errors: ["File has no data rows."] };
  const head = splitCsvLine(lines[0]).map((h) => h.toLowerCase());
  const idx = (...names) => head.findIndex((h) => names.some((n) => h.includes(n)));
  const iDate = idx("date");
  const iDesc = idx("description", "narration", "details", "merchant", "particulars");
  const iDebit = idx("debit", "withdrawal");
  const iCredit = idx("credit", "deposit");
  const iAmt = idx("amount");
  const iType = idx("type", "dr/cr");
  const errors = [];
  if (iDate < 0 || iDesc < 0 || (iAmt < 0 && iDebit < 0 && iCredit < 0))
    errors.push("Could not find date, description and amount columns.");
  if (errors.length) return { rows: [], errors };

  const rows = lines.slice(1).map((line, n) => {
    const c = splitCsvLine(line);
    const flags = [];
    const date = parseDate(c[iDate]);
    if (!date) flags.push("missing_date");
    let amount = 0;
    let type = "debit";
    if (iDebit >= 0 || iCredit >= 0) {
      const d = parseFloat((c[iDebit] || "").replace(/,/g, "")) || 0;
      const cr = parseFloat((c[iCredit] || "").replace(/,/g, "")) || 0;
      if (cr > 0) {
        amount = cr;
        type = "credit";
      } else amount = d;
    } else {
      const a = parseFloat((c[iAmt] || "").replace(/,/g, "")) || 0;
      amount = Math.abs(a);
      const t = (c[iType] || "").toLowerCase();
      if (t) type = t.startsWith("cr") ? "credit" : "debit";
      else type = a > 0 ? "credit" : "debit";
    }
    if (!amount) flags.push("missing_amount");
    const desc = c[iDesc] || "";
    if (!desc) flags.push("missing_merchant");
    const merchant = desc.replace(/^UPI[/-]/i, "").split("/")[0].trim() || "Unknown";
    const raw = categorize(desc, rules);
    const category = type === "credit" && raw === "Other" ? "Income" : raw;
    return {
      id: `imp-${Date.now()}-${n}`,
      date: date || new Date().toISOString().slice(0, 10),
      merchant,
      description: desc,
      amount,
      type,
      category,
      autoCategory: category,
      source: fileName,
      status: flags.length || category === "Other" ? "needs_review" : "ok",
      flags,
    };
  });
  return { rows, errors };
}

/** Mark duplicates against existing + earlier rows. Returns rows with status/flags. */
export function markDuplicates(newRows, existing) {
  const seen = new Set(existing.map(dupKey));
  return newRows.map((r) => {
    const k = dupKey(r);
    if (seen.has(k)) return { ...r, status: "duplicate", flags: [...r.flags, "duplicate"] };
    seen.add(k);
    return r;
  });
}

export const monthKey = (d) => d.slice(0, 7);
export const todayISO = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
export const thisMonth = () => todayISO().slice(0, 7);
export const monthStartISO = () => `${thisMonth()}-01`;
export const daysAgoISO = (n) => {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** Transactions with from <= date <= to (either bound may be empty). */
export const inRange = (txns, from, to) => txns.filter((t) => (!from || t.date >= from) && (!to || t.date <= to));

export function spendInRange(txns, from, to) {
  const out = {};
  inRange(txns, from, to)
    .filter((t) => t.type === "debit" && t.status !== "duplicate")
    .forEach((t) => (out[t.category] = (out[t.category] || 0) + t.amount));
  return out;
}

/**
 * Month-end projection per budget category, assuming the pace so far continues.
 * This is an estimate from past spending, not a guarantee.
 */
export function budgetProjection(txns, budgets, now = new Date()) {
  const dim = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
  const elapsed = Math.max(1, now.getDate());
  const left = dim - elapsed;
  const spentBy = spendByCategory(txns, thisMonth());
  const rows = Object.entries(budgets).map(([category, planned]) => {
    const spent = spentBy[category] || 0;
    const projected = Math.round((spent / elapsed) * dim);
    const pct = planned ? (spent / planned) * 100 : spent ? 100 : 0;
    let status = "on_track";
    if (planned && spent >= planned) status = "over";
    else if (planned && projected > planned) status = "will_exceed";
    else if (planned && pct >= 80) status = "near";
    return {
      category, planned, spent, pct, projected, status,
      exceedBy: Math.max(0, projected - planned),
      safeDaily: left > 0 ? Math.max(0, Math.floor((planned - spent) / left)) : 0,
      dailyRate: Math.round(spent / elapsed),
    };
  });
  return { rows, dim, elapsed, left };
}

export function totals(txns) {
  const active = txns.filter((t) => t.status !== "duplicate");
  const debit = active.filter((t) => t.type === "debit").reduce((s, t) => s + t.amount, 0);
  const credit = active.filter((t) => t.type === "credit").reduce((s, t) => s + t.amount, 0);
  return { debit, credit, net: credit - debit, count: active.length };
}

export function spendByCategory(txns, month = thisMonth()) {
  const out = {};
  txns
    .filter((t) => t.type === "debit" && t.status !== "duplicate" && monthKey(t.date) === month)
    .forEach((t) => (out[t.category] = (out[t.category] || 0) + t.amount));
  return out;
}

/** Flag debits far above the category's typical amount. */
export function findUnusual(txns) {
  const debits = txns.filter((t) => t.type === "debit" && t.status !== "duplicate");
  return debits.filter((t) => {
    const peers = debits.filter((p) => p.category === t.category && p.id !== t.id).map((p) => p.amount);
    if (peers.length < 2) return t.amount >= 10000;
    const avg = peers.reduce((s, v) => s + v, 0) / peers.length;
    return t.amount > avg * 3 && t.amount >= 1000;
  });
}

export function findDuplicates(txns) {
  return txns.filter((t) => t.status === "duplicate" || t.flags?.includes("duplicate"));
}

export function detectRecurring(txns) {
  const groups = {};
  txns
    .filter((t) => t.type === "debit" && t.status !== "duplicate")
    .forEach((t) => {
      const k = `${norm(t.merchant)}|${t.amount}`;
      (groups[k] = groups[k] || []).push(t);
    });
  return Object.values(groups)
    .filter((g) => new Set(g.map((t) => monthKey(t.date))).size >= 2)
    .map((g) => ({ merchant: g[0].merchant, amount: g[0].amount, occurrences: g.length }));
}

// ---- Reminders ----
const isoLocal = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const addDaysISO = (iso, n) => {
  const d = new Date(`${iso}T00:00:00`);
  d.setDate(d.getDate() + n);
  return isoLocal(d);
};
export const daysUntilISO = (iso) => Math.round((new Date(`${iso}T00:00:00`) - new Date(`${todayISO()}T00:00:00`)) / 86400000);
export const CHANNELS = { in_app: "In-app", email: "Email", sms: "SMS", push: "Push" };
export const getRemind = (s) => ({ enabled: true, daysBefore: 3, channel: "in_app", ...(s.remind || {}) });
export const remindDate = (s) => addDaysISO(s.nextDue, -getRemind(s).daysBefore);
/** Next due date after the user records that they paid it themselves. */
export function advanceDue(s) {
  const d = new Date(`${s.nextDue}T00:00:00`);
  if (s.cycle === "Weekly") d.setDate(d.getDate() + 7);
  else if (s.cycle === "Yearly") d.setFullYear(d.getFullYear() + 1);
  else d.setMonth(d.getMonth() + 1);
  return isoLocal(d);
}

export { CATEGORIES };
