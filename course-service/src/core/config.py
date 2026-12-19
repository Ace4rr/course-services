import functools
from typing import final

from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    title: str = "Course service title"
    description: str = "Course service description"
    summary: str = "Course service summary"


class AuthSettings(BaseSettings):
    jwt_secret: str = "dev-jwt-secret"
    jwt_algorithm: str = "HS256"


class DatabaseSettings(BaseSettings):
    url: str = "sqlite+aiosqlite:///./courses.db"
    echo: bool = False


class IntegrationSettings(BaseSettings):
    base_url: str = "http://127.0.0.1:8090"
    timeout_seconds: float = 2.0
    max_retries: int = 2
    retry_backoff_seconds: float = 0.2
    max_concurrency: int = 5
    circuit_failure_threshold: int = 3
    circuit_recovery_timeout: float = 10.0


class WebhookSettings(BaseSettings):
    secret: str = "dev-webhook-secret"
    max_age_seconds: int = 300

class RedisSettings(BaseSettings):
    url: str = "redis://127.0.0.1:6379/0"
    cache_enabled: bool = True
    idempotency_ttl: int = 86400
    course_cache_ttl: int = 300
    list_cache_ttl: int = 60
    rate_limit_requests: int = 60
    rate_limit_window: int = 60

class CelerySettings(BaseSettings):
    broker_url: str = "redis://127.0.0.1:6379/1"
    result_backend: str = "redis://127.0.0.1:6379/2"
    task_always_eager: bool = False

@final
class Settings(BaseSettings):
    app: AppSettings = AppSettings()
    auth: AuthSettings = AuthSettings()
    db: DatabaseSettings = DatabaseSettings()
    integration: IntegrationSettings = IntegrationSettings()
    webhook: WebhookSettings = WebhookSettings()
    redis: RedisSettings = RedisSettings()
    celery: CelerySettings = CelerySettings()
    model_config = SettingsConfigDict(
        extra="allow",
        env_file=".env",
        env_nested_delimiter="__",
        env_file_encoding="utf-8",
    )


@functools.lru_cache
def get_settings():
    return Settings()
