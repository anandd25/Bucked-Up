"""Generate a deterministic synthetic UPI/bank statement (about 6 months) for demos and tests.

Everything here is made up: merchants are real brand names used only as typical examples; people and VPAs are fictional.
Includes: salary, rent, bills, a duplicate Zomato payment, a recurring Netflix/Spotify/Hotstar, an unusual Croma purchase,
a same-UTR duplicate row, P2P transfers, an unknown merchant and a couple of broken rows (to exercise quarantine).
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "sample_data" / "statement_sample.csv"
END = date(2026, 12, 11)
START = date(2026, 6, 15)
rng = random.Random(7)
rows: list[tuple] = []  # (date, narration, debit, credit)
utr = 412398120000


def u() -> str:
    global utr
    utr += rng.randint(11, 97)
    return str(utr)


def add(d, narr, debit=None, credit=None):
    rows.append((d, narr, debit, credit))


d = START
while d <= END:
    if d.day == 1:
        add(d, f"UPI/{u()}/P2M/ACME CORP SALARY/HDFC", credit=85000)
        add(d + timedelta(days=1), f"UPI/{u()}/P2P/landlord.sharma@okaxis/Rent", debit=22000)
    if d.day == 5:
        add(d, f"UPI/{u()}/P2M/BESCOM ELECTRICITY/ICICI", debit=rng.choice([1650, 1720, 1850, 1790]))
    if d.day == 8:
        add(d, f"UPI/{u()}/P2M/NETFLIX/AXIS", debit=649)
    if d.day == 9:
        add(d, f"UPI/{u()}/P2M/SPOTIFY/AXIS", debit=119)
    if d.day == 12:
        add(d, f"UPI/{u()}/P2M/JIO RECHARGE/SBI", debit=299)
    if d.day == 17 and d.month % 2 == 0:
        add(d, f"UPI/{u()}/P2M/HOTSTAR/AXIS", debit=299)
    if d.day in (3, 18):
        add(d, f"UPI/{u()}/P2M/ZOMATO/AXIS", debit=rng.choice([420, 560, 480, 610]))
    if d.weekday() in (1, 4):
        add(d, f"UPI/{u()}/P2M/SWIGGY/YES", debit=rng.choice([180, 260, 340, 390, 450]))
    if d.weekday() == 5:
        add(d, f"UPI/{u()}/P2M/UBER INDIA/ICICI", debit=rng.choice([140, 210, 320]))
        add(d, f"UPI/{u()}/P2P/98220{rng.randint(10000, 99999)}@ybl", debit=rng.choice([40, 45, 60]))
    if d.day == 21:
        add(d, f"UPI/{u()}/P2M/APOLLO PHARMACY/HDFC", debit=rng.choice([380, 740, 520]))
    if d.day == 24:
        add(d, f"UPI/{u()}/P2M/AMAZON PAY/ICICI", debit=rng.choice([899, 1499, 2299]))
    d += timedelta(days=1)

add(date(2026, 12, 4), f"UPI/{u()}/P2M/CROMA ELECTRONICS/HDFC", debit=38500)       # unusual
add(date(2026, 11, 22), f"UPI/{u()}/P2M/UNKNOWN MERCHANT 8841/YES", debit=2200)     # unrecognised
dup = u()
add(date(2026, 12, 10), f"UPI/{dup}/P2M/ZOMATO/AXIS", debit=560)
add(date(2026, 12, 10), f"UPI/{dup}/P2M/ZOMATO/AXIS", debit=560)                    # same UTR: a true duplicate
add(date(2026, 12, 9), "ZOMATO ORDER", debit=480)
add(date(2026, 12, 9), "ZOMATO ORDER", debit=480)                                   # same day/amount, no UTR: suspect duplicate
add(date(2026, 12, 6), f"UPI/{u()}/P2P/ramesh.kumar@okaxis/lunch", debit=500)

rows.sort(key=lambda r: r[0])
OUT.parent.mkdir(parents=True, exist_ok=True)
bal = 40000.0
with OUT.open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["Date", "Narration", "Debit", "Credit", "Balance"])
    for d, narr, debit, credit in rows:
        bal += (credit or 0) - (debit or 0)
        w.writerow([d.strftime("%d-%m-%Y"), narr, f"{debit:.2f}" if debit else "", f"{credit:.2f}" if credit else "", f"{bal:.2f}"])
    w.writerow(["not-a-date", "BROKEN ROW", "10.00", "", ""])
    w.writerow(["12-12-2026", "NO AMOUNT ROW", "", "", ""])
print(f"wrote {len(rows) + 2} rows to {OUT}")
