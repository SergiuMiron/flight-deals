"""Configuration: non-secret defaults from config.toml, secrets from .env."""

from __future__ import annotations

import tomllib
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_CONFIG_PATH = Path("config.toml")


class OriginsConfig(BaseModel):
    primary: list[str] = ["IAS"]
    secondary: list[str] = ["OTP"]
    extra: list[str] = []
    otp_min_saving_eur: Decimal = Decimal("40")
    ground_cost_ias_otp_eur: Decimal = Decimal("25")


class HttpConfig(BaseModel):
    timeout_s: float = 20.0
    retries: int = 3
    backoff_base_s: float = 0.5
    cache_ttl_live_s: int = 3600
    cache_ttl_cached_s: int = 43200


class AppConfig(BaseModel):
    db_path: str = "deals.db"
    display_tz: str = "Europe/Bucharest"
    origins: OriginsConfig = OriginsConfig()
    http: HttpConfig = HttpConfig()


class Secrets(BaseSettings):
    """API keys. SecretStr keeps them out of reprs and logs."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    travelpayouts_token: SecretStr | None = None
    travelpayouts_marker: str | None = None
    serpapi_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> AppConfig:
    if not path.exists():
        return AppConfig()
    with path.open("rb") as f:
        return AppConfig.model_validate(tomllib.load(f))


@lru_cache
def get_config() -> AppConfig:
    return load_config()


@lru_cache
def get_secrets() -> Secrets:
    return Secrets()
