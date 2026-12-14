"""Dependency container: picks real services or in-memory fallbacks from settings, once at startup."""
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from app.config import Settings
from app.domain.categorise import Categoriser, seed_global
from app.infra.cache import Cache, MemoryCache, RedisCache
from app.infra.db import MemoryRepo, Repo, SupabaseRepo
from app.infra.llm import LLM, GroqLLM, NullLLM
from app.infra.vectors import MemoryVectors, PineconeVectors, Vectors

log = logging.getLogger("container")


@dataclass
class Container:
    settings: Settings
    repo: Repo
    cache: Cache
    vectors: Vectors
    llm: LLM
    categoriser: Categoriser
    today: Callable[[], date] = date.today  # injectable clock (tests pin it)

    def backends(self) -> dict[str, str]:
        return {"storage": "supabase" if isinstance(self.repo, SupabaseRepo) else "memory", "cache": self.cache.kind,
                "vectors": self.vectors.kind, "llm": "groq" if self.llm.available else "none"}


def build_container(s: Settings, *, seed_vectors: bool = False) -> Container:
    repo: Repo = SupabaseRepo(s.supabase_url, s.supabase_service_role_key) if s.use_supabase else MemoryRepo()
    cache = Cache(RedisCache(s.redis_url) if s.use_redis else MemoryCache())
    vectors: Vectors = (PineconeVectors(s.pinecone_api_key, s.pinecone_index, s.pinecone_cloud, s.pinecone_region,
                                        s.pinecone_embed_model, s.pinecone_embed_dim) if s.use_pinecone else MemoryVectors())
    llm: LLM = GroqLLM(s.groq_api_key, s.groq_model, s.groq_fallback_model, s.llm_timeout_s) if s.use_groq else NullLLM()
    if isinstance(vectors, MemoryVectors) or seed_vectors:
        seed_global(vectors)
    c = Container(s, repo, cache, vectors, llm, Categoriser(repo, vectors, llm, cache, s))
    log.info("container ready: %s", c.backends())
    return c
