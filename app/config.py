from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True, slots=True)
class Settings:
    host: str = os.getenv("APP_HOST", "127.0.0.1")
    port: int = _int("APP_PORT", 8765)
    environment: str = os.getenv("APP_ENV", "production")
    database_path: Path = PROJECT_ROOT / os.getenv(
        "DATABASE_PATH", "data/xianyu_reply.db"
    )
    connector: str = os.getenv("XIANYU_CONNECTOR", "mock").strip().lower()
    xianyu_enabled: bool = _bool("XIANYU_ENABLED", False)
    auto_reply_default: bool = _bool("AUTO_REPLY_DEFAULT", False)
    message_max_age_seconds: int = _int("MESSAGE_MAX_AGE_SECONDS", 300)
    manual_takeover_minutes: int = _int("MANUAL_TAKEOVER_MINUTES", 30)
    max_sends_per_minute: int = _int("MAX_SENDS_PER_MINUTE", 6)
    max_sends_per_hour: int = _int("MAX_SENDS_PER_HOUR", 60)


settings = Settings()
