"""Statement parsing and UPI string normalisation (the Transaction Processing agent's tools).

Personal identifiers are masked here, at the edge, so raw VPAs and phone numbers are never stored,
logged or sent to an LLM.
"""
import csv
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.domain.models import Txn

VPA_RE = re.compile(r"[A-Za-z0-9._\-]{2,}@[A-Za-z][A-Za-z0-9]{1,}")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{9})(?!\d)")
UTR_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
NOISE = {"upi", "dr", "cr", "p2m", "p2p", "imps", "neft", "rtgs", "pos", "ecom", "payment", "from", "to", "by", "txn",
         "ref", "utr", "ibl", "ybl", "axl", "okaxis", "okicici", "okhdfcbank", "oksbi", "paytm", "apl", "upi-"}
BANKS = {"axis", "hdfc", "icici", "sbi", "kotak", "yes", "utib", "hdfcbank", "idfc", "pnb", "bob", "canara", "indus", "idib",
         "bank", "ltd", "limited", "pvt", "private",
         # IFSC bank prefixes that narrations carry, e.g. UPI/DR/123/NAME/YESB/...
         "yesb", "icic", "sbin", "kkbk", "punb", "barb", "cnrb", "indb", "ioba", "ubin", "mahb", "fdrl", "idfb", "airp", "pytm",
         "karb", "cbin", "bkid", "ciub", "esfb", "aubl", "jaka", "kvbl", "rbl", "ratn", "dbss", "hsbc", "scbl", "citi"}
MASKED_RE = re.compile(r"^[Xx*•]{3,}[\dXx*•]*$")  # a counterparty the bank already masked, e.g. XXXXXXXXXXX or XXXXXX1234
MAX_ROWS_HARD = 200_000


def mask_vpa(vpa: str) -> str:
    local, _, handle = vpa.partition("@")
    if local.isdigit() and len(local) >= 8:
        local = local[:2] + "X" * (len(local) - 4) + local[-2:]
    else:
        local = local[:2] + "***"
    return f"{local}@{handle}"


def mask_pii(text: str) -> str:
    text = VPA_RE.sub(lambda m: mask_vpa(m.group(0)), text or "")
    return PHONE_RE.sub(lambda m: m.group(1)[:2] + "XXXXXX" + m.group(1)[-2:], text)


def norm_key(text: str) -> str:
    """Stable lowercase key for rules/memory: letters only, noise and ids removed."""
    t = re.sub(r"\d+", " ", (text or "").lower())
    toks = [w for w in re.findall(r"[a-z]{2,}", t) if w not in NOISE and w not in BANKS]
    return " ".join(toks[:4])


def parse_upi(desc: str) -> dict:
    """Extract kind (P2M/P2P/OTHER), UTR, merchant and masked counterparty from a bank narration."""
    raw = desc or ""
    utr_m = UTR_RE.search(raw)
    utr = utr_m.group(0) if utr_m else None
    vpa_m = VPA_RE.search(raw)
    vpa = vpa_m.group(0) if vpa_m else None
    upper = raw.upper()
    explicit_p2m = "P2M" in upper
    explicit_p2p = "P2P" in upper
    tokens = [t for t in re.split(r"[/|\-,]+", raw) if t.strip()]
    merchant = None
    masked = False
    for t in tokens:
        if MASKED_RE.match(t.strip().replace(" ", "")):
            masked = True
            continue
        w = re.sub(r"[^A-Za-z .&']", "", t).strip()
        if len(w) >= 3 and w.lower() not in NOISE and w.lower() not in BANKS and "@" not in t:
            merchant = w
            break
    kind = "OTHER"
    counterparty = None
    if vpa:
        counterparty = mask_vpa(vpa)
        local = vpa.split("@")[0]
        looks_person = local.isdigit() or bool(re.fullmatch(r"[a-z]+[._][a-z]+\d*", local.lower()))
        if explicit_p2p or (looks_person and not explicit_p2m):
            kind = "P2P"
        elif explicit_p2m or merchant:
            kind = "P2M"
    elif explicit_p2m:
        kind = "P2M"
    elif explicit_p2p:
        kind = "P2P"
    if kind == "P2P":
        merchant = f"P2P {counterparty}" if counterparty else (merchant or "P2P transfer")
    elif not merchant and vpa:
        merchant = vpa.split("@")[0]
    merchant = (merchant or ("Unknown payee" if masked else "Unknown")).strip()
    merchant = merchant.title() if merchant.isupper() or merchant.islower() else merchant
    return {"kind": kind, "upi_ref": utr, "merchant": merchant[:80], "counterparty": counterparty}


def dedupe_base(user_id: str, d: date, amount: Decimal, direction: str, merchant: str, utr: str | None) -> str:
    key = f"{user_id}|{d.isoformat()}|{amount:.2f}|{direction}|{norm_key(merchant)}|{utr or ''}"
    return hashlib.sha256(key.encode()).hexdigest()


# ---------------------------------------------------------------- CSV ingestion
HEADERS = {
    "date": ("date", "txn date", "transaction date", "value date", "posting date", "tran date"),
    "desc": ("description", "narration", "details", "particulars", "remarks", "transaction details", "merchant"),
    "debit": ("debit", "withdrawal", "withdrawals", "dr", "debit amount", "withdrawal amt"),
    "credit": ("credit", "deposit", "deposits", "cr", "credit amount", "deposit amt"),
    "amount": ("amount", "amt", "transaction amount"),
    "type": ("type", "dr/cr", "cr/dr", "txn type", "transaction type"),
    "balance": ("balance", "closing balance", "running balance"),
    "ref": ("utr", "ref", "reference", "ref no", "reference no", "transaction id", "txn id", "chq/ref no"),
}
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%m/%d/%Y")


def parse_date(v: str) -> date | None:
    s = (v or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}[ T]", s):  # drop a time-of-day suffix
        s = s[:10]
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def parse_amount(v: str) -> Decimal | None:
    s = (v or "").strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = re.sub(r"(?i)(rs\.?|inr|₹|dr|cr|,|\s|\(|\)|-)", "", s)
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return -d if neg else d


def _find(header: list[str], key: str) -> int:
    low = [h.strip().lower() for h in header]
    for name in HEADERS[key]:
        if name in low:
            return low.index(name)
    for i, h in enumerate(low):  # loose contains-match as a second pass
        if any(n in h for n in HEADERS[key] if len(n) > 3):
            return i
    return -1


class ParseResult:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.quarantine: list[dict] = []
        self.errors: list[str] = []
        self.closing_balance: Decimal | None = None
        self.balance_date: date | None = None


def parse_statement(content: bytes, user_id: str, max_rows: int = 20000) -> ParseResult:
    res = ParseResult()
    if b"\x00" in content[:4096]:
        res.errors.append("File does not look like a CSV (binary content).")
        return res
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = list(csv.reader(io.StringIO(text), dialect))
    reader = [r for r in reader if any(c.strip() for c in r)]
    # skip preamble lines until we hit a header that has a date and a description-like column
    hdr_i = next((i for i, r in enumerate(reader[:30]) if _find(r, "date") >= 0 and _find(r, "desc") >= 0), -1)
    if hdr_i < 0:
        res.errors.append("Could not find date and description columns. Expected headers like Date, Narration, Debit, Credit.")
        return res
    header, body = reader[hdr_i], reader[hdr_i + 1 :]
    ix = {k: _find(header, k) for k in HEADERS}
    if ix["amount"] < 0 and ix["debit"] < 0 and ix["credit"] < 0:
        res.errors.append("Could not find an amount column (Amount, or Debit/Credit).")
        return res
    if len(body) > max_rows:
        res.errors.append(f"File has {len(body)} rows; the limit is {max_rows}.")
        return res

    seen: dict[str, int] = {}
    get = lambda r, k: r[ix[k]].strip() if 0 <= ix[k] < len(r) else ""  # noqa: E731
    for n, r in enumerate(body, start=hdr_i + 2):
        d = parse_date(get(r, "date"))
        desc = get(r, "desc")
        amount, direction = None, "debit"
        if ix["debit"] >= 0 or ix["credit"] >= 0:
            dv, cv = parse_amount(get(r, "debit")), parse_amount(get(r, "credit"))
            if cv and cv != 0:
                amount, direction = abs(cv), "credit"
            elif dv and dv != 0:
                amount, direction = abs(dv), "debit"
        if amount is None and ix["amount"] >= 0:
            av = parse_amount(get(r, "amount"))
            if av is not None and av != 0:
                t = (get(r, "type") or get(r, "amount")).lower()
                if re.search(r"\bcr\b|credit", t):
                    direction = "credit"
                elif re.search(r"\bdr\b|debit", t):
                    direction = "debit"
                else:
                    direction = "credit" if av > 0 else "debit"
                amount = abs(av)
        problems = []
        if d is None: problems.append("missing_or_invalid_date")
        if amount is None: problems.append("missing_or_zero_amount")
        elif amount > Decimal("100000000"): problems.append("amount_out_of_range")
        if problems:
            res.quarantine.append({"row": n, "reason": ",".join(problems), "preview": mask_pii(" ".join(r))[:120]})
            continue
        parsed = parse_upi(desc)
        utr = parsed["upi_ref"] or (re.sub(r"\D", "", get(r, "ref")) if re.sub(r"\D", "", get(r, "ref")).__len__() == 12 else None)
        flags = ["missing_merchant"] if not desc.strip() else []
        base = dedupe_base(user_id, d, amount, direction, parsed["merchant"], utr)
        seen[base] = seen.get(base, 0) + 1
        status = "needs_review" if flags else "ok"
        if seen[base] > 1:
            if utr:  # same bank reference twice is the same payment
                status, flags = "duplicate", flags + ["duplicate_utr"]
            h = f"{base}#{seen[base]}"
        else:
            h = base
        bal = parse_amount(get(r, "balance"))
        if bal is not None and (res.balance_date is None or d >= res.balance_date):
            res.closing_balance, res.balance_date = bal, d  # balance on the latest-dated row
        res.rows.append(Txn(
            txn_date=d, amount=amount, direction=direction, raw_description=mask_pii(desc)[:300],
            merchant=parsed["merchant"], upi_ref=utr, counterparty=parsed["counterparty"], kind=parsed["kind"],
            status=status, flags=flags, dedupe_hash=h,
        ).model_dump(mode="python"))
    if not res.rows and not res.quarantine:
        res.errors.append("No data rows found.")
    return res
