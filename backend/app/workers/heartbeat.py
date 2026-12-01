"""Small local process heartbeats stored alongside the configured database."""

from pathlib import Path
from time import time

from sqlalchemy.engine import make_url

from app.core.config import settings

STALE_SECONDS = 150


def heartbeat_path(name, database_url=None):
    database = make_url(database_url or settings.database_url).database
    if database == ":memory:":
        return None
    return Path(database).with_suffix(f".{name}.heartbeat")


def heartbeat(name):
    path = heartbeat_path(name)
    if path is None:
        return
    try:
        if not path.exists() or time() - path.stat().st_mtime >= 20:
            path.touch()
    except OSError:
        pass


def heartbeat_state(path, now=None):
    try:
        age = max(0, (time() if now is None else now) - path.stat().st_mtime)
    except (AttributeError, OSError):
        return {"status": "Unknown", "seconds_since_beat": None}
    return {"status": "Stalled" if age > STALE_SECONDS else "Running", "seconds_since_beat": round(age)}
