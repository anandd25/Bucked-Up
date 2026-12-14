"""Tamper-evident audit trail: each entry hashes the previous one, per user. Append-only (also enforced in SQL)."""
import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from app.container import Container
from app.core.logging import trace_id_var
from app.infra.db import _jsonable


class Audit:
    def __init__(self, c: Container) -> None:
        self.c = c

    def log(self, user_id: str, actor: str, action: str, entity_type: str = "", entity_id: str = "", payload: dict[str, Any] | None = None) -> dict:
        with self.c.cache.lock(f"audit:{user_id}"):
            last = self.c.repo.select("audit_logs", user_id, order="seq", desc=True, limit=1)
            prev, seq = (last[0]["hash"], int(last[0]["seq"]) + 1) if last else ("0" * 64, 1)
            body = {"seq": seq, "ts": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action,
                    "entity_type": entity_type, "entity_id": entity_id, "payload": _jsonable(payload or {}),
                    "trace_id": trace_id_var.get()}
            h = hashlib.sha256((prev + json.dumps(body, sort_keys=True, default=str)).encode()).hexdigest()
            row = {"user_id": user_id, "prev_hash": prev, "hash": h,
                   **{k: body[k] for k in ("seq", "ts", "actor", "action", "entity_type", "entity_id", "payload", "trace_id")}}
            return self.c.repo.insert("audit_logs", [row])[0]

    def verify(self, user_id: str) -> dict:
        rows = sorted(self.c.repo.select("audit_logs", user_id), key=lambda r: int(r["seq"]))
        prev = "0" * 64
        for r in rows:
            body = {"seq": int(r["seq"]), "ts": r["ts"],
                    "actor": r["actor"], "action": r["action"], "entity_type": r["entity_type"], "entity_id": r["entity_id"],
                    "payload": r["payload"], "trace_id": r["trace_id"]}
            expect = hashlib.sha256((prev + json.dumps(body, sort_keys=True, default=str)).encode()).hexdigest()
            if r["prev_hash"] != prev or r["hash"] != expect:
                return {"ok": False, "broken_at_seq": int(r["seq"]), "entries": len(rows)}
            prev = r["hash"]
        return {"ok": True, "entries": len(rows)}
