"""App settings, read from environment variables or the .env file.

Secrets (like the database password) live only in .env, never in code.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every setting the app needs. A missing required one stops startup."""

    # extra="ignore": .env also holds POSTGRES_* values meant for Docker; skip them.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # No default on purpose: if DATABASE_URL is missing, the app must not start.
    database_url: str
    # The admin's secret: needed to register and activate agents and tools.
    # No default: the app refuses to start without one (no "admin" by accident).
    admin_api_key: str
    # Signs JWT access tokens. Anyone who knows it can forge tokens for ANY agent,
    # so it is a secret just like the admin key. No default.
    jwt_secret: str
    # Signs the audit log's hash chain (HMAC). Whoever has it AND database
    # access could rebuild the chain, so it is a secret too. No default.
    audit_key: str

    # Phase 8: Redis holds the rate-limit and budget counters. The URL contains
    # the Redis password, so it lives in .env. No default.
    redis_url: str
    # Limits. Defaults are fine for a demo; override in .env (e.g. RATE_LIMIT_PER_MINUTE=120).
    rate_limit_per_minute: int = 60     # tool calls per agent per minute
    daily_call_budget: int = 1000       # forwarded tool calls per agent per day (UTC)
    failed_auth_per_minute: int = 10    # failed logins per IP address per minute


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them (reading .env on every call is wasteful)."""
    return Settings()
