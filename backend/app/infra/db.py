"""Data access. One small interface, two implementations (Supabase and in-memory).

Tenancy is enforced here: every call takes a user_id and the repository always scopes by it,
so a service can never read or write another user's rows by forgetting a filter.
Supabase RLS policies (see supabase/migrations) are a second layer of defence.
"""
import copy
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Protocol

from app.core.resilience import CircuitBreaker, retry

Row = dict[str, Any]
Where = dict[str, Any]  # {"col": v} or {"col__gte": v} (ops: gte, lte, gt, lt, neq, in)
_OPS = {"gte", "lte", "gt", "lt", "neq", "in"}


class Repo(Protocol):
    def insert(self, table: str, rows: list[Row], ignore_conflicts: tuple[str, ...] | None = None) -> list[Row]: ...
    def select(self, table: str, user_id: str, where: Where | None = None, order: str | None = None,
               desc: bool = False, limit: int | None = None) -> list[Row]: ...
    def get(self, table: str, user_id: str, row_id: str) -> Row | None: ...
    def update(self, table: str, user_id: str, where: Where, patch: Row) -> list[Row]: ...
    def delete(self, table: str, user_id: str, where: Where) -> int: ...
    def ping(self) -> bool: ...


def _split(key: str) -> tuple[str, str]:
    col, _, op = key.partition("__")
    return col, (op if op in _OPS else "eq")


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def _cmp_value(stored: Any, probe: Any) -> tuple[Any, Any]:
    """Normalise so dates/decimals compare against their ISO/str probes."""
    if isinstance(stored, (date, datetime)):
        return stored.isoformat(), str(probe)
    if isinstance(stored, Decimal):
        return stored, Decimal(str(probe))
    return stored, probe


class UniqueViolation(Exception):
    pass


class MemoryRepo:
    """Thread-unsafe-by-design simple store for tests and key-less local development."""

    UNIQUE = {"transactions": ("user_id", "dedupe_hash"), "merchant_rules": ("user_id", "pattern"),
              "budgets": ("user_id", "category"), "alert_dismissals": ("user_id", "alert_id")}

    def __init__(self) -> None:
        self.tables: dict[str, list[Row]] = {}

    def insert(self, table, rows, ignore_conflicts=None):
        out: list[Row] = []
        bucket = self.tables.setdefault(table, [])
        keys = ignore_conflicts or self.UNIQUE.get(table)
        for r in rows:
            r = copy.deepcopy(r)
            r.setdefault("id", str(uuid.uuid4()))
            r.setdefault("created_at", datetime.now(timezone.utc).isoformat())
            if keys:
                clash = any(all(x.get(k) == r.get(k) for k in keys) for x in bucket)
                if clash:
                    if ignore_conflicts:
                        continue
                    raise UniqueViolation(f"{table}: {keys}")
            bucket.append(r)
            out.append(copy.deepcopy(r))
        return out

    def _match(self, row: Row, where: Where) -> bool:
        for key, probe in (where or {}).items():
            col, op = _split(key)
            a, b = _cmp_value(row.get(col), probe)
            if op == "eq" and a != b: return False
            if op == "neq" and a == b: return False
            if op == "gte" and not (a is not None and a >= b): return False
            if op == "lte" and not (a is not None and a <= b): return False
            if op == "gt" and not (a is not None and a > b): return False
            if op == "lt" and not (a is not None and a < b): return False
            if op == "in" and row.get(col) not in probe: return False
        return True

    def select(self, table, user_id, where=None, order=None, desc=False, limit=None):
        rows = [r for r in self.tables.get(table, []) if r.get("user_id") == user_id and self._match(r, where or {})]
        if order:
            rows.sort(key=lambda r: (r.get(order) is None, str(r.get(order))), reverse=desc)
        if limit is not None:
            rows = rows[:limit]
        return copy.deepcopy(rows)

    def get(self, table, user_id, row_id):
        rows = self.select(table, user_id, {"id": row_id}, limit=1)
        return rows[0] if rows else None

    def update(self, table, user_id, where, patch):
        out = []
        for r in self.tables.get(table, []):
            if r.get("user_id") == user_id and self._match(r, where):
                r.update(copy.deepcopy(patch))
                out.append(copy.deepcopy(r))
        return out

    def delete(self, table, user_id, where):
        bucket = self.tables.get(table, [])
        keep = [r for r in bucket if not (r.get("user_id") == user_id and self._match(r, where))]
        n = len(bucket) - len(keep)
        self.tables[table] = keep
        return n

    def ping(self) -> bool:
        return True


class SupabaseRepo:
    PAGE = 1000

    def __init__(self, url: str, service_key: str) -> None:
        from supabase import create_client

        self.client = create_client(url, service_key)
        self.breaker = CircuitBreaker("supabase", threshold=5, reset_s=20)

    def _run(self, fn):
        return retry(lambda: self.breaker.call(fn), attempts=3, base_s=0.15)

    @staticmethod
    def _apply(q, where: Where):
        for key, probe in (where or {}).items():
            col, op = _split(key)
            probe = _jsonable(probe)
            q = {"eq": q.eq, "neq": q.neq, "gte": q.gte, "lte": q.lte, "gt": q.gt, "lt": q.lt}[op](col, probe) \
                if op != "in" else q.in_(col, probe)
        return q

    def insert(self, table, rows, ignore_conflicts=None):
        if not rows:
            return []
        data = [_jsonable(r) for r in rows]
        if ignore_conflicts:
            q = self.client.table(table).upsert(data, on_conflict=",".join(ignore_conflicts), ignore_duplicates=True)
        else:
            q = self.client.table(table).insert(data)
        return self._run(lambda: q.execute().data) or []

    def select(self, table, user_id, where=None, order=None, desc=False, limit=None):
        out: list[Row] = []
        start = 0
        while True:
            end = start + self.PAGE - 1
            if limit is not None:
                end = min(end, limit - 1)
            q = self._apply(self.client.table(table).select("*").eq("user_id", user_id), where or {})
            if order:
                q = q.order(order, desc=desc)
            page = self._run(lambda q=q, s=start, e=end: q.range(s, e).execute().data) or []
            out.extend(page)
            if len(page) < (end - start + 1) or (limit is not None and len(out) >= limit):
                return out
            start += self.PAGE

    def get(self, table, user_id, row_id):
        rows = self.select(table, user_id, {"id": row_id}, limit=1)
        return rows[0] if rows else None

    def update(self, table, user_id, where, patch):
        q = self._apply(self.client.table(table).update(_jsonable(patch)).eq("user_id", user_id), where)
        return self._run(lambda: q.execute().data) or []

    def delete(self, table, user_id, where):
        q = self._apply(self.client.table(table).delete().eq("user_id", user_id), where)
        return len(self._run(lambda: q.execute().data) or [])

    def ping(self) -> bool:
        try:
            self.client.table("profiles").select("user_id").limit(1).execute()
            return True
        except Exception:
            return False


def D(v: Any) -> Decimal:
    """Row value -> Decimal without float artefacts."""
    return v if isinstance(v, Decimal) else Decimal(str(v if v is not None else 0))
