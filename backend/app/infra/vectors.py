"""Vector memory for RAG: Pinecone with Pinecone-hosted pre-trained embeddings (no training needed).

Namespaces: one per user (their corrections) plus "_global" (seed merchants per category).
The in-memory fallback uses hashed character n-grams so local runs and tests work offline.
"""
import hashlib
import logging
import math
import re
from typing import Any, Protocol

from app.core.resilience import CircuitBreaker, retry

log = logging.getLogger("vectors")
GLOBAL_NS = "_global"
Item = tuple[str, str, dict]  # (id, text, metadata)


class Vectors(Protocol):
    kind: str

    def upsert(self, namespace: str, items: list[Item]) -> None: ...
    def query(self, namespace: str, text: str, top_k: int = 3) -> list[tuple[float, dict]]: ...
    def delete_namespace(self, namespace: str) -> None: ...
    def ping(self) -> bool: ...


def _cosine(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def hash_embed(text: str, dim: int = 256) -> list[float]:
    t = f" {re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()} "
    vec = [0.0] * dim
    for n in (3, 4):
        for i in range(len(t) - n + 1):
            h = int(hashlib.md5(t[i : i + n].encode()).hexdigest()[:8], 16)
            vec[h % dim] += 1.0
    return vec


class MemoryVectors:
    kind = "memory"

    def __init__(self) -> None:
        self.ns: dict[str, dict[str, tuple[list[float], dict]]] = {}

    def upsert(self, namespace, items):
        bucket = self.ns.setdefault(namespace, {})
        for _id, text, meta in items:
            bucket[_id] = (hash_embed(text), {**meta, "text": text})

    def query(self, namespace, text, top_k=3):
        q = hash_embed(text)
        scored = [(_cosine(q, v), dict(m)) for v, m in self.ns.get(namespace, {}).values()]
        return sorted(scored, key=lambda x: -x[0])[:top_k]

    def delete_namespace(self, namespace):
        self.ns.pop(namespace, None)

    def ping(self):
        return True


class PineconeVectors:
    kind = "pinecone"

    def __init__(self, api_key: str, index: str, cloud: str, region: str, model: str, dim: int) -> None:
        from pinecone import Pinecone

        self.pc = Pinecone(api_key=api_key)
        self.index_name, self.cloud, self.region, self.model, self.dim = index, cloud, region, model, dim
        self._index: Any = None
        self.breaker = CircuitBreaker("pinecone", threshold=4, reset_s=30)

    def _idx(self):
        if self._index is None:
            from pinecone import ServerlessSpec

            if not self.pc.has_index(self.index_name):
                self.pc.create_index(name=self.index_name, dimension=self.dim, metric="cosine",
                                     spec=ServerlessSpec(cloud=self.cloud, region=self.region))
            self._index = self.pc.Index(self.index_name)
        return self._index

    def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 90):  # service batch limit
            res = self.pc.inference.embed(model=self.model, inputs=texts[i : i + 90],
                                          parameters={"input_type": input_type, "truncate": "END"})
            for d in res.data:
                try:  # dict-like first: a dict's `.values` is a method, not the vector
                    vec = d["values"]
                except (TypeError, KeyError):
                    vec = d.values
                out.append(list(vec))
        return out

    def _run(self, fn):
        return retry(lambda: self.breaker.call(fn), attempts=2, base_s=0.3)

    def upsert(self, namespace, items):
        if not items:
            return
        vecs = self._run(lambda: self._embed([t for _, t, _ in items], "passage"))
        payload = [{"id": i, "values": v, "metadata": {**m, "text": t}} for (i, t, m), v in zip(items, vecs)]
        self._run(lambda: self._idx().upsert(vectors=payload, namespace=namespace, show_progress=False))

    def query(self, namespace, text, top_k=3):
        qv = self._run(lambda: self._embed([text], "query"))[0]
        res = self._run(lambda: self._idx().query(vector=qv, top_k=top_k, namespace=namespace, include_metadata=True))
        return [(float(m["score"]), dict(m.get("metadata") or {})) if isinstance(m, dict)
                else (float(m.score), dict(m.metadata or {})) for m in res.matches]

    def delete_namespace(self, namespace):
        self._run(lambda: self._idx().delete(delete_all=True, namespace=namespace))

    def ping(self):
        try:
            self.pc.list_indexes()
            return True
        except Exception:
            return False
