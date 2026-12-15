// Thin client for the BUCKED UP backend (FastAPI). Every call sends the signed-in user's token.
const BASE = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/$/, "");

let tokenProvider = async () => null;
export const setTokenProvider = (fn) => {
  tokenProvider = fn;
};

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request(method, path, { body, form, headers } = {}) {
  const token = await tokenProvider();
  let res;
  try {
    res = await fetch(`${BASE}/api/v1${path}`, {
      method,
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...headers },
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    });
  } catch {
    throw new ApiError(0, "network", `Can't reach the server at ${BASE}. Is the backend running?`);
  }
  if (res.status === 204) return null;
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* empty or non-JSON body */
  }
  if (!res.ok) {
    const d = data?.detail;
    throw new ApiError(res.status, d?.code || "error", (typeof d === "string" ? d : d?.message) || `Request failed (${res.status})`);
  }
  return data;
}

const get = (p) => request("GET", p);
const post = (p, body, headers) => request("POST", p, { body: body ?? {}, headers });
const put = (p, body) => request("PUT", p, { body });
const patch = (p, body) => request("PATCH", p, { body });
const del = (p) => request("DELETE", p);

const day = (v) => (v ? String(v).slice(0, 10) : "");

// ---- server rows -> the shapes the UI components already use ----
export const toTxn = (r) => ({
  id: r.id,
  date: day(r.txn_date),
  merchant: r.merchant,
  description: r.raw_description || "",
  amount: Number(r.amount),
  type: r.direction,
  category: r.category,
  categorySource: r.category_source,
  status: r.status,
  flags: r.flags || [],
});

export const toGoal = (g) => ({
  id: g.id,
  name: g.name,
  type: g.goal_type,
  target: Number(g.target_amount),
  saved: Number(g.saved_amount),
  targetDate: day(g.target_date),
  createdAt: day(g.created_at),
  reachedAt: g.reached_at ? day(g.reached_at) : undefined,
});

export const toSub = (r) => ({
  id: r.id,
  name: r.name,
  group: r.group_name,
  kind: r.kind,
  amount: Number(r.amount),
  cycle: r.cycle,
  nextDue: day(r.next_due),
  autoDetected: !!r.auto_detected,
  remind: { enabled: r.remind_enabled !== false, daysBefore: r.remind_days_before ?? 3, channel: r.remind_channel || "in_app" },
});

export const toProfile = (p) => ({
  name: p?.name || "",
  monthlyIncome: Number(p?.monthly_income || 0),
  savingsGoal: Number(p?.savings_goal || 0),
  alertThreshold: Number(p?.alert_threshold || 80),
});

export const toImport = (i) => ({ id: i.id, fileName: i.file_name, at: i.created_at, added: i.added ?? 0, skipped: i.skipped ?? 0 });

export const toStagedRow = (r) => ({
  id: r.id,
  date: day(r.txn_date),
  merchant: r.merchant,
  amount: Number(r.amount),
  type: r.direction,
  category: r.category,
  autoCategory: r.category,
  status: r.status,
  flags: r.flags || [],
});

export const api = {
  me: () => get("/me"),
  saveProfile: (p) => put("/me", p),

  async transactions() {
    const out = [];
    for (let offset = 0, n = 0; n < 100; n++) {
      const page = await get(`/transactions?offset=${offset}&limit=200`);
      out.push(...page.items);
      offset += page.items.length;
      if (!page.items.length || offset >= page.total) break;
    }
    return out;
  },
  correctCategory: (id, category, applyToMerchant) => patch(`/transactions/${id}/category`, { category, apply_to_merchant: applyToMerchant }),
  markDuplicates: (ids) => post("/transactions/mark-duplicates", { txn_ids: ids }),
  aiCategorise: () => post("/transactions/ai-categorise"),
  copilotStatus: () => get("/copilot/status"),

  budgets: () => get("/budgets"),
  setBudget: (category, limit) => put(`/budgets/${encodeURIComponent(category)}`, { limit_amount: limit }),

  goals: () => get("/goals"),
  addGoal: (g) => post("/goals", { name: g.name, goal_type: g.type, target_amount: g.target, saved_amount: g.saved || 0, target_date: g.targetDate }),
  contribute: (id, amount) => post(`/goals/${id}/contributions`, { amount }),
  deleteGoal: (id) => del(`/goals/${id}`),

  recurring: () => get("/recurring"),
  addRecurring: (s) =>
    post("/recurring", {
      name: s.name,
      group: s.group || "Other",
      kind: s.kind || "bill",
      amount: s.amount,
      cycle: s.cycle || "Monthly",
      next_due: s.nextDue,
      remind_days_before: s.remind?.daysBefore ?? 3,
      remind_channel: s.remind?.channel ?? "in_app",
      remind_enabled: s.remind?.enabled ?? true,
    }),
  markPaid: (id) => post(`/recurring/${id}/paid`),
  setReminder: (id, r) => patch(`/recurring/${id}`, { remind_enabled: r.enabled, remind_days_before: r.daysBefore, remind_channel: r.channel }),
  deleteRecurring: (id) => del(`/recurring/${id}`),

  imports: () => get("/imports"),
  stageImport(file) {
    const form = new FormData();
    form.append("file", file, file.name);
    return request("POST", "/imports", { form });
  },
  approveImport: (id, body) => post(`/imports/${id}/approve`, body, { "Idempotency-Key": `approve-${id}` }),
  discardImport: (id) => post(`/imports/${id}/discard`),

  chat: (message, history = []) => post("/copilot/chat", { message, history }),
  approveProposal: (id) => post(`/proposals/${id}/approve`),
  rejectProposal: (id) => post(`/proposals/${id}/reject`),
};
