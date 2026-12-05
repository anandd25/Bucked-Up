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

export const seedSubscriptions = [
  { id: "s1", name: "Netflix", amount: 649, cycle: "Monthly", nextDue: iso(-3), kind: "subscription", autoDetected: true },
  { id: "s2", name: "Spotify", amount: 119, cycle: "Monthly", nextDue: iso(-5), kind: "subscription", autoDetected: true },
  { id: "s3", name: "BESCOM Electricity", amount: 1850, cycle: "Monthly", nextDue: iso(-9), kind: "bill", autoDetected: false },
  { id: "s4", name: "Credit card payment", amount: 12000, cycle: "Monthly", nextDue: iso(-2), kind: "bill", autoDetected: false },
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
