"""Lightweight in-memory TTL cache for sleep window analyses and day summaries."""

from __future__ import annotations

import copy
import time
from pathlib import Path
from typing import Any

# TTLs in seconds
PAST_WINDOW_TTL_SEC = 600.0   # 10 minutes for historical (immutable) windows
LIVE_WINDOW_TTL_SEC = 10.0    # 10 seconds for current/live windows
DAYS_LIST_TTL_SEC = 15.0      # 15 seconds for /api/days listing

MAX_WINDOW_ENTRIES = 128

# Keyed by resolved db_path string so tests using isolated tmp_path DBs never collide.
_window_cache: dict[str, dict[tuple[Any, ...], tuple[float, dict[str, Any]]]] = {}
_day_summary_cache: dict[str, dict[tuple[Any, ...], tuple[float, dict[str, Any]]]] = {}
_days_list_cache: dict[str, dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]]] = {}


def _db_key(db_path: Path | str) -> str:
    return str(Path(db_path).resolve())


def get_cached_window(
    db_path: Path | str,
    key: tuple[Any, ...],
) -> dict[str, Any] | None:
    """Return a deep copy of a cached window analysis if fresh, else None."""
    bucket = _window_cache.get(_db_key(db_path))
    if not bucket:
        return None
    entry = bucket.get(key)
    if entry is None:
        return None
    expires_at, payload = entry
    if time.monotonic() > expires_at:
        bucket.pop(key, None)
        return None
    return copy.deepcopy(payload)


def set_cached_window(
    db_path: Path | str,
    key: tuple[Any, ...],
    payload: dict[str, Any],
    is_live: bool,
) -> None:
    """Store a window analysis result with an appropriate TTL."""
    dbk = _db_key(db_path)
    bucket = _window_cache.setdefault(dbk, {})
    if len(bucket) >= MAX_WINDOW_ENTRIES:
        # Evict expired first, otherwise oldest inserted key
        now_m = time.monotonic()
        expired = [k for k, (exp, _) in bucket.items() if now_m > exp]
        for k in expired:
            bucket.pop(k, None)
        if len(bucket) >= MAX_WINDOW_ENTRIES:
            oldest_key = next(iter(bucket))
            bucket.pop(oldest_key, None)
    ttl = LIVE_WINDOW_TTL_SEC if is_live else PAST_WINDOW_TTL_SEC
    bucket[key] = (time.monotonic() + ttl, copy.deepcopy(payload))


def get_cached_day_summary(
    db_path: Path | str,
    key: tuple[Any, ...],
) -> dict[str, Any] | None:
    """Return a cached per-day summary dict for /api/days if fresh."""
    bucket = _day_summary_cache.get(_db_key(db_path))
    if not bucket:
        return None
    entry = bucket.get(key)
    if entry is None:
        return None
    expires_at, payload = entry
    if time.monotonic() > expires_at:
        bucket.pop(key, None)
        return None
    return dict(payload)


def set_cached_day_summary(
    db_path: Path | str,
    key: tuple[Any, ...],
    payload: dict[str, Any],
    is_live: bool,
) -> None:
    """Store a per-day summary dict for /api/days."""
    dbk = _db_key(db_path)
    bucket = _day_summary_cache.setdefault(dbk, {})
    ttl = LIVE_WINDOW_TTL_SEC if is_live else PAST_WINDOW_TTL_SEC
    bucket[key] = (time.monotonic() + ttl, dict(payload))


def get_cached_days_list(
    db_path: Path | str,
    key: tuple[Any, ...],
) -> list[dict[str, Any]] | None:
    """Return cached /api/days response if fresh."""
    bucket = _days_list_cache.get(_db_key(db_path))
    if not bucket:
        return None
    entry = bucket.get(key)
    if entry is None:
        return None
    expires_at, payload = entry
    if time.monotonic() > expires_at:
        bucket.pop(key, None)
        return None
    return [dict(item) for item in payload]


def set_cached_days_list(
    db_path: Path | str,
    key: tuple[Any, ...],
    payload: list[dict[str, Any]],
) -> None:
    """Store /api/days response with a short TTL."""
    dbk = _db_key(db_path)
    bucket = _days_list_cache.setdefault(dbk, {})
    bucket[key] = (time.monotonic() + DAYS_LIST_TTL_SEC, [dict(item) for item in payload])


def invalidate_cache(db_path: Path | str) -> None:
    """Clear all cached analyses and day summaries for a database."""
    dbk = _db_key(db_path)
    _window_cache.pop(dbk, None)
    _day_summary_cache.pop(dbk, None)
    _days_list_cache.pop(dbk, None)
