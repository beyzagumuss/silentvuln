from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TICKETING_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./ticketing.db"
    log_level: str = "INFO"
    session_ttl_hours: int = 12
    password_hash_iterations: int = 600_000


@lru_cache
def get_settings() -> Settings:
    return Settings()
