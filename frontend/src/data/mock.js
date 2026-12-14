// Static UI options only. All user data (transactions, budgets, goals, bills) now comes from the backend.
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

export const SUB_GROUPS = ["Needs", "Entertainment", "Finance", "Other"];
export const SUB_SUGGESTIONS = {
  Needs: ["LPG", "Water", "Electricity", "Rent", "Internet", "Mobile"],
  Entertainment: ["Netflix", "Spotify", "Prime Video", "Hotstar", "YouTube Premium"],
  Finance: ["Credit card", "Loan EMI", "Insurance"],
  Other: [],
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
