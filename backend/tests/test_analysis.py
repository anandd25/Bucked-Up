from datetime import date
from decimal import Decimal

from app.domain import analysis
from app.domain.forecast import forecast, health, what_if
from app.domain.goals import plan_goals, typical_month
from app.domain.models import ScenarioIn

TODAY = date(2026, 12, 12)


def t(i, d, merchant, amount, cat="Food", direction="debit"):
    return {"id": f"t{i}", "txn_date": d, "merchant": merchant, "amount": Decimal(str(amount)), "category": cat, "direction": direction, "status": "ok"}


def test_period_ranges():
    assert analysis.period_range("this_month", TODAY) == (date(2026, 12, 1), TODAY)
    assert analysis.period_range("last_month", TODAY) == (date(2026, 11, 1), date(2026, 11, 30))
    assert analysis.period_range("today", TODAY) == (TODAY, TODAY)


def test_totals_and_summary_use_exact_decimals():
    rows = [t(1, date(2026, 12, 2), "A", "10.10"), t(2, date(2026, 12, 3), "B", "20.20", "Travel"), t(3, date(2026, 12, 4), "Pay", 100, "Income", "credit")]
    s = analysis.summary(rows, date(2026, 12, 1), TODAY)
    assert s["debit"] == Decimal("30.30") and s["credit"] == Decimal("100.00") and s["net"] == Decimal("69.70")
    assert s["by_category"] == {"Travel": Decimal("20.20"), "Food": Decimal("10.10")}


def test_suspect_duplicates():
    rows = [t(1, date(2026, 12, 9), "Zomato", 480), t(2, date(2026, 12, 9), "ZOMATO", 480), t(3, date(2026, 12, 10), "Zomato", 480)]
    groups = analysis.suspect_duplicates(rows)
    assert len(groups) == 1 and {x["id"] for x in groups[0]} == {"t1", "t2"}


def test_anomaly_detection_flags_outlier_not_regulars():
    rows = [t(i, date(2026, 10, 1 + i), "Shop", a, "Shopping") for i, a in enumerate([1200, 1500, 1300, 1400, 1250])]
    rows.append(t(99, date(2026, 12, 4), "Croma", 38500, "Shopping"))
    flagged = {a["txn"]["id"] for a in analysis.anomalies(rows) if a["type"] == "unusual"}
    assert flagged == {"t99"}


def test_recurring_monthly_detection_and_next_due():
    rows = [t(i, date(2026, m, 8), "Netflix", 649, "Entertainment") for i, m in enumerate([8, 9, 10, 11, 12])]
    rows += [t(50, date(2026, 12, 1), "Random", 333), t(51, date(2026, 12, 7), "Random", 912)]
    rec = analysis.recurring(rows, TODAY)
    assert len(rec) == 1 and rec[0]["merchant"] == "Netflix" and rec[0]["cycle"] == "Monthly"
    assert rec[0]["next_due"] == date(2027, 1, 8) and rec[0]["confidence"] >= 0.8


def test_budget_status_projection_math():
    rows = [t(1, date(2026, 12, 2), "A", 3000)]
    st = analysis.budget_status(rows, {"Food": Decimal(5000)}, TODAY)["rows"][0]
    # 3000 over 12 days, 31 days in December -> 7750 projected
    assert st["projected"] == Decimal("7750.00") and st["status"] == "will_exceed" and st["projected_overrun"] == Decimal("2750.00")
    over = analysis.budget_status([t(1, date(2026, 12, 2), "A", 6000)], {"Food": Decimal(5000)}, TODAY)["rows"][0]
    assert over["status"] == "over"


def _history():
    rows = []
    n = 0
    for m in (9, 10, 11, 12):
        rows.append(t(n := n + 1, date(2026, m, 1), "Salary", 85000, "Income", "credit"))
        rows.append(t(n := n + 1, date(2026, m, 8), "Netflix", 649, "Entertainment"))
    for d in range(0, 100):
        day = date(2026, 12, 12) - __import__("datetime").timedelta(days=d)
        if d % 2 == 0:
            rows.append(t(n := n + 1, day, "Swiggy", 300 + (d % 5) * 20, "Food"))
    return rows


def test_forecast_needs_balance_and_is_repeatable():
    rows = _history()
    assert forecast(rows, {"monthly_income": 85000}, [], TODAY)["needs_opening_balance"] is True
    a = forecast(rows, {"current_balance": 50000}, [], TODAY)
    b = forecast(rows, {"current_balance": 50000}, [], TODAY)
    assert a["days"] == b["days"]  # seeded: same inputs, same output
    assert len(a["days"]) == 30 and a["days"][0]["low"] <= a["days"][0]["expected"] <= a["days"][0]["high"]
    assert any(i["amount"] == Decimal("85000.00") for i in a["expected_inflows"])  # salary on the 1st detected


def test_what_if_cut_improves_balance_and_extra_expense_lowers_it():
    rows, prof = _history(), {"current_balance": 50000}
    cut = what_if(rows, prof, [], TODAY, ScenarioIn(category_cuts_pct={"Food": 50}))
    assert cut["delta_end_balance"] > 0
    buy = what_if(rows, prof, [], TODAY, ScenarioIn(extra_expenses=[{"date": "2026-12-20", "amount": 30000}]))
    assert round(buy["delta_end_balance"]) == -30000


def test_health_score_in_range_with_transparent_factors():
    h = health(_history(), {"monthly_income": 85000, "current_balance": 90000}, {"Food": Decimal(20000)}, [], TODAY)
    assert 0 <= h["score"] <= 100 and {f["key"] for f in h["factors"]} >= {"savings_rate", "buffer_days", "commitments"}
    assert abs(sum(f["weight"] for f in h["factors"]) - 1.0) < 1e-9


def test_goal_plan_gap_and_cuts():
    base = {"income": Decimal(30000), "by_category": {"Entertainment": Decimal(4000), "Shopping": Decimal(6000), "Food": Decimal(8000)},
            "surplus": Decimal(5000), "spend": Decimal(25000)}
    goals = [{"id": "g", "name": "Bike", "goal_type": "Bike", "target_amount": "120000", "saved_amount": "0", "target_date": "2027-06-12"}]
    p = plan_goals(goals, base, TODAY)
    assert p["required_monthly"] > p["free_surplus"] and not p["on_track"] and p["cuts"]
    assert all(c["cut"] <= c["current"] * Decimal("0.5") for c in p["cuts"])
    easy = plan_goals([{**goals[0], "target_amount": "6000", "target_date": "2027-06-12"}], base, TODAY)
    assert easy["on_track"] and not easy["cuts"]


def test_typical_month_excludes_outliers_and_uses_profile_income():
    rows = [t(i, TODAY - __import__("datetime").timedelta(days=i * 3), "Shop", 1300 + i * 20, "Shopping") for i in range(1, 12)]
    rows.append(t(99, date(2026, 12, 4), "Croma", 90000, "Shopping"))
    base = typical_month(rows, {"monthly_income": 70000}, TODAY)
    assert base["income"] == Decimal("70000.00") and base["income_source"] == "profile" and base["outliers_excluded"] == 1
    assert base["spend"] < Decimal(30000)
