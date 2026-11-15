"""Runtime settings, read from ``TICKETING_*`` environment variables or ``.env``."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TICKETING_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./ticketing.db"
    log_level: str = "INFO"
    log_format: str = "json"
    session_ttl_hours: int = 12
    # Existing hashes are upgraded on login when this changes.
    password_hash_iterations: int = 600_000
    notification_poll_seconds: float = 5.0
    notification_batch_size: int = 50
    notification_max_attempts: int = 5
    login_rate_limit: int = 10
    login_rate_window_seconds: int = 300


@lru_cache
def get_settings() -> Settings:
    return Settings()
