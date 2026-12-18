import functools
from typing import final

from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    title: str = "Course service title"
    description: str = "Course service description"
    summary: str = "Course service summary"


class AuthSettings(BaseSettings):
    jwt_secret: str 
    jwt_algorithm: str="HS256"


class DatabaseSettings(BaseSettings):
    url: str = "sqlite+aiosqlite:///./courses.db"
    echo: bool = False


@final
class Settings(BaseSettings):
    app: AppSettings = AppSettings()
    db: DatabaseSettings = DatabaseSettings()
    model_config = SettingsConfigDict(
        extra="allow",
        env_file=".env",
        env_nested_delimiter="__",
        env_file_encoding="utf-8",
    )


@functools.lru_cache
def get_settings():
    return Settings()
