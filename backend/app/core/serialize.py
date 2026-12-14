from datetime import date, datetime
from decimal import Decimal
from typing import Any


def api_safe(v: Any) -> Any:
    """Recursively make a result JSON friendly: Decimal -> number, dates -> ISO strings."""
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: api_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [api_safe(x) for x in v]
    return v
