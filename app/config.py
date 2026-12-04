"""Configuration and default settings for Owlet Schlafkreis."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

BASE_DIR: Path = Path(__file__).resolve().parent.parent
STATIC_DIR: Path = BASE_DIR / "static"


def _resolve_data_dir() -> Path:
    raw = os.getenv("OWLET_DATA_DIR") or os.getenv("DATA_DIR")
    if raw:
        p = Path(raw)
        return p if p.is_absolute() else (BASE_DIR / p).resolve()
    return BASE_DIR / "data"


DATA_DIR: Path = _resolve_data_dir()


def _resolve_db_path() -> Path:
    raw = os.getenv("OWLET_DB_PATH")
    if raw:
        p = Path(raw)
        return p if p.is_absolute() else (BASE_DIR / p).resolve()
    return DATA_DIR / "owlet.db"


DB_PATH: Path = _resolve_db_path()


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None:
        return default
    try:
        return int(val.strip())
    except ValueError:
        return default


DEFAULT_SETTINGS: dict[str, Any] = {
    "owlet_email": os.getenv("OWLET_EMAIL", ""),
    "owlet_password": os.getenv("OWLET_PASSWORD", ""),
    "owlet_region": os.getenv("OWLET_REGION", "europe"),
    "poll_interval_sec": _env_int("OWLET_POLL_INTERVAL_SEC", 5),
    "demo_mode": _env_bool("OWLET_DEMO_MODE", True),
    "night_start_hour": _env_int("OWLET_NIGHT_START_HOUR", 18),
    "night_end_hour": _env_int("OWLET_NIGHT_END_HOUR", 9),
    "wake_movement_threshold": _env_int("OWLET_WAKE_MOVEMENT_THRESHOLD", 15),
    "baby_birthdate": os.getenv("OWLET_BABY_BIRTHDATE", ""),
    "wake_min_duration_min": _env_int("OWLET_WAKE_MIN_DURATION_MIN", 5),
    "wake_sensitivity": os.getenv("OWLET_WAKE_SENSITIVITY", "balanced"),
    "demo_cleared": False,
}

SETTING_TYPES: dict[str, type] = {
    "owlet_email": str,
    "owlet_password": str,
    "owlet_region": str,
    "poll_interval_sec": int,
    "demo_mode": bool,
    "night_start_hour": int,
    "night_end_hour": int,
    "wake_movement_threshold": int,
    "baby_birthdate": str,
    "wake_min_duration_min": int,
    "wake_sensitivity": str,
    "demo_cleared": bool,
}

VALID_REGIONS: set[str] = {"europe", "world"}
VALID_WAKE_SENSITIVITIES: set[str] = {"sensitive", "balanced", "strict"}


def serialize_setting(value: Any) -> str:
    """Convert a Python setting value into a string for SQLite storage."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def deserialize_setting(key: str, raw: str) -> Any:
    """Parse a stored string setting back into its typed Python representation."""
    target_type = SETTING_TYPES.get(key, str)
    if target_type is bool:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if target_type is int:
        try:
            return int(raw.strip())
        except ValueError:
            return DEFAULT_SETTINGS.get(key, 0)
    return raw
