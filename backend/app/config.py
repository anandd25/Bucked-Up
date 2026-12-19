"""Typed settings loaded from environment variables (see .env.example)."""
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CATEGORIES = ["Food", "Travel", "Shopping", "Entertainment", "Bills", "Health", "Income", "Other"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173"

    # Backends. "auto" picks the real service when its keys are set, else the in-memory fallback.
    storage_backend: Literal["auto", "supabase", "memory"] = "auto"
    cache_backend: Literal["auto", "redis", "memory"] = "auto"
    vector_backend: Literal["auto", "pinecone", "memory"] = "auto"
    llm_backend: Literal["auto", "groq", "gemini", "none"] = "auto"  # auto = Groq first, Gemini as fallback, for whichever keys are set
    auth_mode: Literal["supabase", "dev"] = "supabase"

    # Supabase (service-role key stays on the server only)
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""

    # Redis
    redis_url: str = ""

    # Groq
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_fallback_model: str = "llama-3.3-70b-versatile"
    llm_timeout_s: float = 20.0

    # Gemini (Interactions API), used as the fallback when Groq fails or is not configured
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_fallback_model: str = "gemini-3.1-flash-lite"
    gemini_api_revision: str = "2026-05-20"  # pins the response format; set empty to use Google's latest

    # Pinecone (RAG over merchant memory)
    pinecone_api_key: str = ""
    pinecone_index: str = "bucked-up-memory"
    pinecone_cloud: str = "aws"
    pinecone_region: str = "us-east-1"
    pinecone_embed_model: str = "multilingual-e5-large"
    pinecone_embed_dim: int = 1024

    # Limits
    max_upload_mb: int = 5
    max_import_rows: int = 20000
    rate_limit_per_min: int = 120
    confidence_threshold: float = Field(0.85, ge=0.0, le=1.0)
    cache_ttl_s: int = 120

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def use_supabase(self) -> bool:
        if self.storage_backend == "auto":
            return bool(self.supabase_url and self.supabase_service_role_key)
        return self.storage_backend == "supabase"

    @property
    def use_redis(self) -> bool:
        if self.cache_backend == "auto":
            return bool(self.redis_url)
        return self.cache_backend == "redis"

    @property
    def use_pinecone(self) -> bool:
        if self.vector_backend == "auto":
            return bool(self.pinecone_api_key)
        return self.vector_backend == "pinecone"

    @property
    def use_groq(self) -> bool:
        if self.llm_backend == "auto":
            return bool(self.groq_api_key)
        return self.llm_backend == "groq"

    @property
    def use_gemini(self) -> bool:
        if self.llm_backend == "auto":
            return bool(self.gemini_api_key)
        return self.llm_backend == "gemini"

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.app_env == "production":
            problems = []
            if self.auth_mode == "dev":
                problems.append("AUTH_MODE=dev is not allowed in production")
            if not self.use_supabase:
                problems.append("Supabase must be configured (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)")
            if not self.supabase_anon_key:
                problems.append("SUPABASE_ANON_KEY is required to verify user tokens")
            if "*" in self.cors_list:
                problems.append("CORS_ORIGINS must not contain '*'")
            if problems:
                raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
