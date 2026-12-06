export const CATEGORIES = [
  "Food",
  "Travel",
  "Shopping",
  "Entertainment",
  "Bills",
  "Health",
  "Income",
  "Other",
];

const iso = (daysAgo) => {
  const d = new Date();
  d.setDate(d.getDate() - daysAgo);
  return d.toISOString().slice(0, 10);
};

// [daysAgo, merchant, amount, type, category]
const seed = [
  [1, "Swiggy", 420, "debit", "Food"],
  [2, "Zomato", 560, "debit", "Food"],
  [2, "Zomato", 560, "debit", "Food"], // likely duplicate
  [3, "Uber", 310, "debit", "Travel"],
  [4, "Netflix", 649, "debit", "Entertainment"],
  [5, "Amazon", 2899, "debit", "Shopping"],
  [6, "Starbucks", 380, "debit", "Food"],
  [7, "Salary - Acme Corp", 85000, "credit", "Income"],
  [8, "BESCOM Electricity", 1850, "debit", "Bills"],
  [9, "Spotify", 119, "debit", "Entertainment"],
  [10, "IRCTC", 1450, "debit", "Travel"],
  [11, "Apollo Pharmacy", 740, "debit", "Health"],
  [12, "Swiggy", 390, "debit", "Food"],
  [13, "Jio Recharge", 299, "debit", "Bills"],
  [14, "Croma Electronics", 38500, "debit", "Shopping"], // unusual
  [16, "Uber", 280, "debit", "Travel"],
  [18, "BookMyShow", 700, "debit", "Entertainment"],
  [20, "Unknown Merchant 8841", 2200, "debit", "Other"],
  [24, "Zomato", 480, "debit", "Food"],
  [15, "LPG Cylinder - Indane", 920, "debit", "Bills"],
  [17, "Water Bill - BWSSB", 350, "debit", "Bills"],
  [21, "Hotstar", 299, "debit", "Entertainment"],
  [51, "Hotstar", 299, "debit", "Entertainment"],
  [29, "Netflix", 649, "debit", "Entertainment"],
  [30, "Spotify", 119, "debit", "Entertainment"],
  [36, "Netflix", 649, "debit", "Entertainment"],
  [37, "Spotify", 119, "debit", "Entertainment"],
];

export const seedTransactions = seed.map(([d, merchant, amount, type, category], i) => ({
  id: `t${i + 1}`,
  date: iso(d),
  merchant,
  description: `UPI/${merchant}`,
  amount,
  type,
  category,
  source: "seed",
  status: "ok",
  flags: [],
}));

export const SUB_GROUPS = ["Needs", "Entertainment", "Finance", "Other"];
export const SUB_SUGGESTIONS = {
  Needs: ["LPG", "Water", "Electricity", "Rent", "Internet", "Mobile"],
  Entertainment: ["Netflix", "Spotify", "Prime Video", "Hotstar", "YouTube Premium"],
  Finance: ["Credit card", "Loan EMI", "Insurance"],
  Other: [],
};

export const seedSubscriptions = [
  { id: "s1", name: "Electricity - BESCOM", group: "Needs", amount: 1850, cycle: "Monthly", nextDue: iso(-9), kind: "bill", autoDetected: false },
  { id: "s2", name: "LPG Cylinder", group: "Needs", amount: 920, cycle: "Monthly", nextDue: iso(-12), kind: "bill", autoDetected: false },
  { id: "s3", name: "Water - BWSSB", group: "Needs", amount: 350, cycle: "Monthly", nextDue: iso(-6), kind: "bill", autoDetected: false },
  { id: "s4", name: "Netflix", group: "Entertainment", amount: 649, cycle: "Monthly", nextDue: iso(-3), kind: "subscription", autoDetected: true },
  { id: "s5", name: "Spotify", group: "Entertainment", amount: 119, cycle: "Monthly", nextDue: iso(-5), kind: "subscription", autoDetected: true },
  { id: "s6", name: "Credit card payment", group: "Finance", amount: 12000, cycle: "Monthly", nextDue: iso(-2), kind: "bill", autoDetected: false },
];

export const seedGoals = [
  { id: "g1", name: "New mobile", type: "Mobile", target: 60000, saved: 8000, targetDate: iso(-150), createdAt: iso(0) },
];

export const seedBudgets = {
  Food: 6000,
  Travel: 3000,
  Shopping: 8000,
  Entertainment: 2000,
  Bills: 4000,
  Health: 1500,
  Other: 2000,
};

export const emptyProfile = {
  name: "",
  email: "",
  phone: "",
  address: "",
  city: "",
  pincode: "",
  monthlyIncome: 0,
  savingsGoal: 0,
  alertThreshold: 80,
};
