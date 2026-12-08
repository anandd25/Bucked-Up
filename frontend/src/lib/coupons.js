// SAMPLE coupon catalogue for the demo. Brands are fictional. Real coupons need partner agreements and a backend.
const GOAL_OFFERS = {
  Bike: { brand: "RideGear (sample)", title: "10% off helmets and riding gear", offer: "10% OFF", icon: "bike" },
  Mobile: { brand: "CaseHub (sample)", title: "15% off cases and screen guards", offer: "15% OFF", icon: "phone" },
  Laptop: { brand: "BagWorks (sample)", title: "10% off laptop bags and accessories", offer: "10% OFF", icon: "laptop" },
  Trip: { brand: "StayEasy (sample)", title: "₹500 off your next stay", offer: "₹500 OFF", icon: "luggage" },
  "Emergency fund": { brand: "Spend Copilot", title: "1 month of premium insights free", offer: "FREE MONTH", icon: "shield" },
  Other: { brand: "Partner Store (sample)", title: "₹200 off your next order", offer: "₹200 OFF", icon: "gift" },
};

export const goalCoupon = (type, goalName) => ({
  ...(GOAL_OFFERS[type] || GOAL_OFFERS.Other),
  reason: `Reached your goal: ${goalName}`,
});

export const BADGE_COUPONS = {
  halfway: { brand: "Cafe Corner (sample)", title: "Free coffee with any snack", offer: "FREE COFFEE", icon: "coffee", reason: "Badge: Halfway there" },
  budget_keeper: { brand: "Movie Time (sample)", title: "Buy 1 get 1 on movie tickets", offer: "BUY 1 GET 1", icon: "film", reason: "Badge: Budget keeper" },
  big_saver: { brand: "BookNook (sample)", title: "₹300 off books", offer: "₹300 OFF", icon: "book", reason: "Badge: Big saver" },
  hat_trick: { brand: "Spend Copilot", title: "3 months of premium insights free", offer: "3 MONTHS FREE", icon: "crown", reason: "Badge: Hat-trick" },
};

export const makeCode = () => `BUCK-${Math.random().toString(36).slice(2, 8).toUpperCase()}`;
export const COUPON_VALID_DAYS = 60;
