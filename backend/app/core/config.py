from functools import lru_cache
import json
from pathlib import Path
from typing import List
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from tzlocal import get_localzone_name
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[3]


def timezone_for(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(
            f"Cannot load IANA time zone {name!r}. Check the zone name and run "
            "./scripts/setup-dev.ps1 to reinstall the locked dependencies, including tzdata."
        ) from exc


PACIFIC = timezone_for("America/Los_Angeles")


def absolute_database_url(value: str) -> str:
    from sqlalchemy.engine import make_url
    url = make_url(value)
    if url.drivername != "sqlite+aiosqlite" or not url.database or url.query:
        raise ValueError("Use a local sqlite+aiosqlite database file.")
    if url.database == ":memory:":
        return value
    database = (PROJECT_ROOT / url.database).resolve()
    return url.set(database=database.as_posix()).render_as_string(hide_password=False)


class Settings(BaseSettings):
    # Database
    database_url: str = "sqlite+aiosqlite:///data/seo_intelligence.db"

    @field_validator("database_url")
    @classmethod
    def resolve_database(cls, value: str) -> str:
        return absolute_database_url(value)

    # GSC
    gsc_service_account_path: str = ""  # empty = not configured

    # App
    environment: str = "development"  # development/production
    log_level: str = "info"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    allowed_origins: list[str] | str = ["http://localhost:5173"]

    operations_timezone: str = ""

    @field_validator("operations_timezone")
    @classmethod
    def validate_operations_timezone(cls, value: str) -> str:
        if value:
            timezone_for(value)
        return value

    @property
    def local_timezone(self) -> ZoneInfo:
        if self.operations_timezone:
            return timezone_for(self.operations_timezone)
        try:
            name = get_localzone_name()
        except (LookupError, OSError, ValueError) as exc:
            raise ValueError(
                "Cannot detect the system time zone. Set OPERATIONS_TIMEZONE in .env "
                "to an IANA zone such as Europe/Istanbul."
            ) from exc
        return timezone_for(name)

    # GSC sync
    gsc_schedule_hour: int = Field(7, ge=0, le=23)
    gsc_sync_lookback_days: int = Field(7, ge=1, le=31)  # re-fetch recent window
    gsc_max_history_months: int = Field(16, ge=1, le=16)
    gsc_sync_search_types: List[str] = ["web"]  # could add 'image', 'video'
    gsc_daily_quota_limit: int = Field(2000, ge=1)  # max API requests per day

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: str | list[str]) -> List[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",") if i.strip()]
        elif isinstance(v, list):
            return v
        return json.loads(v)

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def gsc_configured(self) -> bool:
        return bool(self.gsc_service_account_path and self.gsc_service_account_path.strip())

    @property
    def sync_database_url(self) -> str:
        return self.database_url.replace("sqlite+aiosqlite:", "sqlite:", 1)

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
