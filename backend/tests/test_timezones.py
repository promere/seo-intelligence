from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from app.core import config


def test_explicit_operations_timezone_overrides_host(monkeypatch):
    monkeypatch.setattr(config, "get_localzone_name", lambda: "Etc/UTC")
    assert config.Settings(operations_timezone="").local_timezone.key == "Etc/UTC"
    configured = config.Settings(operations_timezone="Europe/Istanbul").local_timezone
    assert isinstance(configured, ZoneInfo)
    assert str(configured) == "Europe/Istanbul"


def test_missing_timezone_data_explains_how_to_repair_installation(monkeypatch):
    def missing_zone(name):
        raise ZoneInfoNotFoundError(name)

    monkeypatch.setattr(config, "ZoneInfo", missing_zone)
    with pytest.raises(ValueError, match=r"Europe/Istanbul.*setup-dev\.ps1.*tzdata"):
        config.Settings(operations_timezone="Europe/Istanbul")
    with pytest.raises(ValueError, match=r"America/Los_Angeles.*setup-dev\.ps1.*tzdata"):
        config.timezone_for("America/Los_Angeles")


def test_unavailable_host_timezone_explains_how_to_configure_override(monkeypatch):
    def missing_host_zone():
        raise LookupError("Windows timezone is unavailable")

    monkeypatch.setattr(config, "get_localzone_name", missing_host_zone)
    with pytest.raises(ValueError, match="Set OPERATIONS_TIMEZONE"):
        config.Settings(operations_timezone="").local_timezone


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        ("2026-03-08T09:59:00", "2026-03-08T01:59:00-08:00"),
        ("2026-03-08T10:00:00", "2026-03-08T03:00:00-07:00"),
        ("2026-03-09T06:59:00", "2026-03-08T23:59:00-07:00"),
        ("2026-03-09T07:00:00", "2026-03-09T00:00:00-07:00"),
        ("2026-11-01T08:59:00", "2026-11-01T01:59:00-07:00"),
        ("2026-11-01T09:00:00", "2026-11-01T01:00:00-08:00"),
        ("2026-11-02T07:59:00", "2026-11-01T23:59:00-08:00"),
        ("2026-11-02T08:00:00", "2026-11-02T00:00:00-08:00"),
    ],
)
def test_pacific_calendar_and_quota_midnight_follow_daylight_saving(instant, expected):
    utc = datetime.fromisoformat(instant).replace(tzinfo=timezone.utc)
    assert utc.astimezone(config.PACIFIC).isoformat() == expected
