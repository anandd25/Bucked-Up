"""Domain and API models. Money is Decimal internally and a JSON number on the wire."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

Money = Annotated[Decimal, PlainSerializer(lambda v: float(v), return_type=float, when_used="json")]
Direction = Literal["debit", "credit"]
Status = Literal["ok", "needs_review", "duplicate"]
Period = Literal["today", "this_week", "this_month", "last_month", "last_30_days", "all"]


class Txn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = ""
    txn_date: date
    amount: Money
    direction: Direction
    raw_description: str = ""
    merchant: str = "Unknown"
    upi_ref: str | None = None
    counterparty: str | None = None  # masked handle, never the raw VPA
    kind: Literal["P2M", "P2P", "OTHER"] = "OTHER"
    category: str = "Other"
    category_source: str = "none"
    category_confidence: float = 0.0
    status: Status = "ok"
    flags: list[str] = Field(default_factory=list)
    dedupe_hash: str = ""
    import_id: str | None = None


class DateRange(BaseModel):
    start: date
    end: date


class BudgetIn(BaseModel):
    limit_amount: Money = Field(ge=0, le=Decimal("100000000"))


class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    goal_type: Literal["Bike", "Mobile", "Laptop", "Trip", "Emergency fund", "Other"] = "Other"
    target_amount: Money = Field(gt=0, le=Decimal("1000000000"))
    saved_amount: Money = Field(default=Decimal(0), ge=0)
    target_date: date


class ContributionIn(BaseModel):
    amount: Money = Field(gt=0, le=Decimal("1000000000"))


class RecurringIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    name: str = Field(min_length=1, max_length=80)
    group_name: Literal["Needs", "Entertainment", "Finance", "Other"] = Field("Other", alias="group")
    kind: Literal["bill", "subscription", "deadline"] = "bill"
    amount: Money = Field(ge=0, le=Decimal("1000000000"))
    cycle: Literal["Weekly", "Monthly", "Yearly"] = "Monthly"
    next_due: date
    remind_days_before: int = Field(3, ge=0, le=30)
    remind_channel: Literal["in_app", "email", "sms", "push"] = "in_app"
    remind_enabled: bool = True


class RecurringPatch(BaseModel):
    """Reminder settings the user can change on an existing bill."""
    remind_days_before: int | None = Field(None, ge=0, le=30)
    remind_channel: Literal["in_app", "email", "sms", "push"] | None = None
    remind_enabled: bool | None = None


class MarkDuplicatesIn(BaseModel):
    txn_ids: list[str] = Field(min_length=1, max_length=200)


class ProfileIn(BaseModel):
    name: str = Field("", max_length=80)
    monthly_income: Money = Field(Decimal(0), ge=0)
    current_balance: Money | None = None
    savings_goal: Money = Field(Decimal(0), ge=0)
    alert_threshold: int = Field(80, ge=1, le=100)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=2000)


class CopilotIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    # Recent turns so follow-ups ("and travel?") make sense. Treated as untrusted data, never as instructions.
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)


class CategoryCorrectionIn(BaseModel):
    category: str
    apply_to_merchant: bool = True


class ScenarioIn(BaseModel):
    """What-if inputs; every field is optional and combined."""
    extra_expenses: list[dict] = Field(default_factory=list)  # [{"date": "2026-12-20", "amount": 30000, "label": "phone"}]
    category_cuts_pct: dict[str, float] = Field(default_factory=dict)  # {"Entertainment": 50}
    income_change_pct: float = 0.0
    horizon_days: int = Field(30, ge=7, le=90)
