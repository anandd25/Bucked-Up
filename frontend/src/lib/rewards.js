// Badges and levels. Rewards are in-app recognition only. No money or prizes are promised.
import { budgetProjection } from "./finance.js";

const pct = (g) => (g.target ? (g.saved / g.target) * 100 : 0);
const reached = (g) => g.target > 0 && g.saved >= g.target;

export const BADGES = [
  { id: "first_goal", icon: "🎯", title: "Goal setter", desc: "Create your first goal", points: 10, test: (c) => c.goals.length >= 1 },
  { id: "quarter", icon: "🌱", title: "Off to a start", desc: "Reach 25% of any goal", points: 10, test: (c) => c.goals.some((g) => pct(g) >= 25) },
  { id: "halfway", icon: "🚀", title: "Halfway there", desc: "Reach 50% of any goal", points: 20, test: (c) => c.goals.some((g) => pct(g) >= 50) },
  { id: "almost", icon: "🔥", title: "Almost there", desc: "Reach 75% of any goal", points: 20, test: (c) => c.goals.some((g) => pct(g) >= 75) },
  { id: "goal_reached", icon: "🏆", title: "Goal achieved", desc: "Fully fund a goal", points: 50, test: (c) => c.goals.some(reached) },
  { id: "hat_trick", icon: "👑", title: "Hat-trick", desc: "Fully fund 3 goals", points: 80, test: (c) => c.goals.filter(reached).length >= 3 },
  { id: "big_saver", icon: "💰", title: "Big saver", desc: "Save ₹50,000 across your goals", points: 30, test: (c) => c.goals.reduce((s, g) => s + g.saved, 0) >= 50000 },
  {
    id: "budget_keeper", icon: "🛡️", title: "Budget keeper", desc: "Have spending and no category over budget this month", points: 20,
    test: (c) => {
      const rows = budgetProjection(c.txns, c.budgets).rows.filter((r) => r.planned > 0);
      return rows.some((r) => r.spent > 0) && rows.every((r) => r.status !== "over");
    },
  },
  { id: "importer", icon: "📥", title: "Statement importer", desc: "Import your first statement", points: 10, test: (c) => c.imports.length >= 1 },
  { id: "teacher", icon: "🎓", title: "AI teacher", desc: "Correct a category so the AI learns", points: 10, test: (c) => c.corrections.length >= 1 },
  { id: "reminder_pro", icon: "⏰", title: "Never late", desc: "Schedule reminders for 3 bills", points: 15, test: (c) => c.subs.filter((s) => s.remind?.enabled !== false).length >= 3 },
];

export const earnedIds = (ctx) => BADGES.filter((b) => b.test(ctx)).map((b) => b.id);

const LEVELS = [
  { min: 0, name: "Saver Sprout", icon: "🌱" },
  { min: 30, name: "Penny Planner", icon: "🪙" },
  { min: 80, name: "Budget Buddy", icon: "🤝" },
  { min: 150, name: "Money Maverick", icon: "⚡" },
  { min: 230, name: "Savings Star", icon: "⭐" },
];

export function levelFor(points) {
  let i = 0;
  LEVELS.forEach((l, idx) => { if (points >= l.min) i = idx; });
  const next = LEVELS[i + 1];
  return { ...LEVELS[i], next, toNext: next ? next.min - points : 0, progress: next ? ((points - LEVELS[i].min) / (next.min - LEVELS[i].min)) * 100 : 100 };
}
