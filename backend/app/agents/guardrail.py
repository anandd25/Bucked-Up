"""Guardrail and Verifier agents: deterministic policy checks that no prompt can talk its way past.

* The tool registry contains no payment or transfer capability, so even a misrouted request cannot move money.
* Requests to pay/transfer are recognised and refused; requests that include credentials are refused.
* LLM-written text may only quote numbers that came from verified tool results.
"""
import re
from decimal import Decimal

PAYMENT_RE = re.compile(
    r"(?i)\b(?:pay|transfer|send|remit|wire|settle|initiate|make a payment|make payment)\b(?:\s+(?:my|the|a|an|rs\.?|inr|₹|\d|him|her|them|it|money|funds|rent|bill|emi|amount|to))")
PAST_RE = re.compile(r"(?i)\b(did i|have i|how much|how many|what did|when did|history|spent|paid|payments? (?:i|to)|sent)\b")
SECRET_RE = re.compile(r"(?i)\b(upi pin|pin|otp|cvv|password|passcode|net ?banking|card number)\b")

ALLOWED_TOOLS = {
    "analysis": {"summary", "spend_query", "unusual", "duplicates", "recurring", "forecast", "what_if", "health"},
    "budgeting": {"budget_status", "goal_plan", "propose_set_budget", "propose_goal_cuts"},
    "categorisation": {"propose_recategorise"},
    "reminder": {"upcoming_bills", "propose_reminder", "propose_mark_paid"},
    "processing": {"propose_mark_duplicate"},
}
NO_PAYMENT_TOOL = "This system has no payment or transfer tool. It can only read, analyse and propose changes that you approve."
PAYMENT_REFUSAL = ("I can't make payments or transfers. " + NO_PAYMENT_TOOL +
                   " I can add a reminder for the bill so you can pay it in your UPI app.")


def check_message(message: str) -> str | None:
    """Return a refusal message if the request must not be processed, else None."""
    if SECRET_RE.search(message) and re.search(r"\d{4,}|is |: ", message):
        return "Please never share PINs, OTPs, card numbers or passwords. I don't need them and won't store them."
    if PAYMENT_RE.search(message) and not PAST_RE.search(message):
        return PAYMENT_REFUSAL
    return None


def tool_allowed(agent: str, tool: str) -> bool:
    return tool in ALLOWED_TOOLS.get(agent, set())


NUM_RE = re.compile(r"(?:₹|rs\.?\s?|inr\s?)\s?(\d[\d,]*(?:\.\d+)?)|(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?%?", re.I)


def _norm(x: Decimal) -> set[str]:
    return {f"{x:.2f}", str(int(x.to_integral_value()))}


def collect_numbers(obj, acc: set[str] | None = None) -> set[str]:
    acc = acc if acc is not None else set()
    if isinstance(obj, bool) or obj is None:
        return acc
    if isinstance(obj, (int, float, Decimal)):
        acc |= _norm(Decimal(str(obj)))
    elif isinstance(obj, dict):
        for v in obj.values():
            collect_numbers(v, acc)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            collect_numbers(v, acc)
    elif isinstance(obj, str):
        for m in NUM_RE.finditer(obj):
            raw = (m.group(1) or m.group(2) or "").replace(",", "")
            if raw:
                try:
                    acc |= _norm(Decimal(raw))
                except Exception:  # noqa: BLE001
                    pass
    return acc


def numbers_grounded(text: str, allowed: set[str]) -> tuple[bool, list[str]]:
    """Every amount (or any number >= 100) in `text` must appear in the verified facts."""
    bad = []
    for m in NUM_RE.finditer(text):
        raw = (m.group(1) or m.group(2) or "").replace(",", "")
        if not raw:
            continue
        try:
            v = Decimal(raw)
        except Exception:  # noqa: BLE001
            continue
        is_money = m.group(1) is not None
        if not is_money and v < 100:
            continue  # small counts and percentages are fine
        if not (_norm(v) & allowed):
            bad.append(raw)
    return (not bad, bad)
