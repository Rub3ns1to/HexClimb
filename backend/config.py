"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = Path(__file__).resolve().parent
DATA_DIR = BACKEND_DIR / "data"
FRONTEND_DIR = BASE_DIR / "frontend"

_PLACEHOLDER_MARKERS = (
    "your_",
    "tu_",
    "placeholder",
    "changeme",
    "rgapi-xxxx",
    "sk-or-xxxx",
)


def _is_valid_secret(value: str | None) -> bool:
    """Return True when an API key is non-empty and not an obvious placeholder."""
    if not value:
        return False
    cleaned = value.strip()
    if len(cleaned) < 8:
        return False
    lowered = cleaned.lower()
    return not any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


class Settings(BaseSettings):
    """Typed runtime settings for HexClimb."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    riot_api_key: str = ""
    coach_mode: Literal["expert", "openrouter"] = "expert"
    openrouter_api_key: str = ""
    openrouter_model: str = "openrouter/free"
    app_host: str = "0.0.0.0"
    app_port: int = 8001
    sqlite_db_path: str = "data/cache/lol_cache.db"
    cache_ttl_minutes: int = 20
    demo_use_live_ai: bool = False

    @property
    def has_riot_api_key(self) -> bool:
        """Whether a usable Riot API key is configured."""
        return _is_valid_secret(self.riot_api_key)

    @property
    def has_openrouter_api_key(self) -> bool:
        """Whether a usable OpenRouter API key is configured."""
        return _is_valid_secret(self.openrouter_api_key)

    @property
    def resolved_db_path(self) -> Path:
        """Resolve SQLite path relative to project root when needed."""
        db_path = Path(self.sqlite_db_path)
        if not db_path.is_absolute():
            return BASE_DIR / db_path
        return db_path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached Settings instance."""
    return Settings()
