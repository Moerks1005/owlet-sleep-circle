"""Async SQLite database wrapper and realistic demo data seeder."""

from __future__ import annotations

import json
import random
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, AsyncIterator

import aiosqlite

from app.config import (
    DB_PATH,
    DEFAULT_SETTINGS,
    deserialize_setting,
    serialize_setting,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    epoch INTEGER NOT NULL,
    heart_rate INTEGER,
    oxygen INTEGER,
    movement INTEGER,
    sleep_state TEXT NOT NULL,
    battery INTEGER,
    charging INTEGER,
    signal_strength INTEGER,
    skin_temp REAL,
    base_station_on INTEGER,
    sock_disconnected INTEGER,
    alerts_json TEXT,
    raw_json TEXT,
    is_demo INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_readings_epoch ON readings(epoch);
CREATE INDEX IF NOT EXISTS idx_readings_epoch_id ON readings(epoch, id);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS manual_naps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_iso TEXT NOT NULL,
    end_iso TEXT,
    start_epoch INTEGER NOT NULL,
    end_epoch INTEGER,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_manual_naps_start_epoch ON manual_naps(start_epoch);

CREATE TABLE IF NOT EXISTS wake_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_iso TEXT NOT NULL,
    end_iso TEXT NOT NULL,
    start_epoch INTEGER NOT NULL,
    end_epoch INTEGER NOT NULL,
    target_state TEXT NOT NULL DEFAULT 'light',
    reason TEXT NOT NULL DEFAULT 'false_wake',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wake_overrides_start_epoch ON wake_overrides(start_epoch);

CREATE TABLE IF NOT EXISTS night_boundaries (
    night_date TEXT PRIMARY KEY,
    start_iso TEXT,
    start_epoch INTEGER,
    end_iso TEXT,
    end_epoch INTEGER,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_sleep_profiles (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    imported_at TEXT NOT NULL
);
"""

_WAL_INITIALIZED_PATHS: set[str] = set()


@asynccontextmanager
async def get_connection(db_path: Path | str = DB_PATH) -> AsyncIterator[aiosqlite.Connection]:
    """Open an async SQLite connection configured with WAL mode and Row factory."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    resolved_str = str(path.resolve())
    conn = await aiosqlite.connect(str(path))
    conn.row_factory = aiosqlite.Row
    try:
        if resolved_str not in _WAL_INITIALIZED_PATHS:
            await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute("PRAGMA synchronous=NORMAL;")
            _WAL_INITIALIZED_PATHS.add(resolved_str)
        await conn.execute("PRAGMA busy_timeout=5000;")
        yield conn
    finally:
        await conn.close()


async def init_db(db_path: Path | str = DB_PATH) -> None:
    """Initialize database schema and ensure default settings exist."""
    async with get_connection(db_path) as conn:
        await conn.executescript(SCHEMA_SQL)
        # Idempotent migration for existing DBs created before v0.2.2
        async with conn.execute("PRAGMA table_info(wake_overrides)") as cur:
            wo_cols = {row["name"] for row in await cur.fetchall()}
        if "target_state" not in wo_cols:
            await conn.execute(
                "ALTER TABLE wake_overrides ADD COLUMN target_state TEXT NOT NULL DEFAULT 'light'"
            )
        # Idempotent migration for existing DBs created before v0.2.3
        async with conn.execute("PRAGMA table_info(readings)") as cur:
            rd_cols = {row["name"] for row in await cur.fetchall()}
        if "is_demo" not in rd_cols:
            await conn.execute(
                "ALTER TABLE readings ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0"
            )
            await conn.execute(
                "UPDATE readings SET is_demo = 1 WHERE raw_json IS NULL"
            )
        for key, value in DEFAULT_SETTINGS.items():
            await conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, serialize_setting(value)),
            )
        await conn.commit()


async def get_settings(db_path: Path | str = DB_PATH) -> dict[str, Any]:
    """Return all application settings merged with defaults."""
    result = dict(DEFAULT_SETTINGS)
    async with get_connection(db_path) as conn:
        async with conn.execute("SELECT key, value FROM settings") as cursor:
            rows = await cursor.fetchall()
            for row in rows:
                key = row["key"]
                if key in DEFAULT_SETTINGS:
                    result[key] = deserialize_setting(key, row["value"])
    return result


async def save_settings(db_path: Path | str = DB_PATH, updates: dict[str, Any] | None = None) -> dict[str, Any]:
    """Upsert setting updates and return the full updated settings dict."""
    if updates:
        async with get_connection(db_path) as conn:
            for key, value in updates.items():
                if key in DEFAULT_SETTINGS:
                    await conn.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, serialize_setting(value)),
                    )
            await conn.commit()
    return await get_settings(db_path)


def _reading_to_tuple(r: dict[str, Any]) -> tuple[Any, ...]:
    alerts = r.get("alerts_json")
    if alerts is None and "alerts" in r:
        alerts = json.dumps(r["alerts"])
    elif isinstance(alerts, (list, dict)):
        alerts = json.dumps(alerts)

    raw = r.get("raw_json")
    if isinstance(raw, (list, dict)):
        raw = json.dumps(raw)

    is_demo = r.get("is_demo")
    if is_demo is None:
        is_demo_int = 1 if raw is None else 0
    else:
        is_demo_int = 1 if bool(is_demo) else 0

    return (
        r["timestamp"],
        int(r["epoch"]),
        r.get("heart_rate"),
        r.get("oxygen"),
        r.get("movement"),
        r["sleep_state"],
        r.get("battery"),
        r.get("charging"),
        r.get("signal_strength"),
        r.get("skin_temp"),
        r.get("base_station_on"),
        r.get("sock_disconnected"),
        alerts if alerts is not None else "[]",
        raw,
        is_demo_int,
    )


INSERT_READING_SQL = """
INSERT INTO readings (
    timestamp, epoch, heart_rate, oxygen, movement, sleep_state,
    battery, charging, signal_strength, skin_temp, base_station_on,
    sock_disconnected, alerts_json, raw_json, is_demo
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


async def insert_reading(db_path: Path | str, reading: dict[str, Any]) -> int:
    """Insert a single reading and return its row id."""
    async with get_connection(db_path) as conn:
        cursor = await conn.execute(INSERT_READING_SQL, _reading_to_tuple(reading))
        await conn.commit()
        return int(cursor.lastrowid or 0)


async def insert_readings_bulk(db_path: Path | str, readings: list[dict[str, Any]]) -> int:
    """Bulk-insert multiple readings in a single transaction."""
    if not readings:
        return 0
    tuples = [_reading_to_tuple(r) for r in readings]
    async with get_connection(db_path) as conn:
        await conn.executemany(INSERT_READING_SQL, tuples)
        await conn.commit()
    return len(tuples)


async def count_readings(db_path: Path | str = DB_PATH) -> int:
    """Return total number of rows in readings."""
    async with get_connection(db_path) as conn:
        async with conn.execute("SELECT COUNT(*) AS cnt FROM readings") as cursor:
            row = await cursor.fetchone()
            return int(row["cnt"]) if row else 0


async def clear_readings(db_path: Path | str = DB_PATH) -> None:
    """Delete all rows from readings."""
    async with get_connection(db_path) as conn:
        await conn.execute("DELETE FROM readings")
        await conn.commit()


async def clear_demo_readings(db_path: Path | str = DB_PATH) -> int:
    """Delete ONLY demo readings (is_demo = 1 or legacy raw_json IS NULL), preserving real Owlet data."""
    async with get_connection(db_path) as conn:
        cursor = await conn.execute(
            "DELETE FROM readings WHERE is_demo = 1 OR raw_json IS NULL"
        )
        await conn.commit()
        return int(cursor.rowcount or 0)


async def get_latest_reading(db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    """Return the most recent reading or None if the table is empty."""
    async with get_connection(db_path) as conn:
        async with conn.execute(
            "SELECT * FROM readings ORDER BY epoch DESC, id DESC LIMIT 1"
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None


async def get_state_since(
    db_path: Path | str, current_state: str, latest_epoch: int
) -> tuple[str | None, int]:
    """Find the timestamp when the current contiguous sleep_state began.

    Returns (state_since_iso, state_duration_sec).
    """
    async with get_connection(db_path) as conn:
        # Find the most recent reading with a DIFFERENT state before latest_epoch
        async with conn.execute(
            "SELECT epoch FROM readings WHERE sleep_state != ? AND epoch <= ? "
            "ORDER BY epoch DESC, id DESC LIMIT 1",
            (current_state, latest_epoch),
        ) as cursor:
            prev_diff = await cursor.fetchone()

        if prev_diff is not None:
            diff_epoch = int(prev_diff["epoch"])
            async with conn.execute(
                "SELECT timestamp, epoch FROM readings "
                "WHERE sleep_state = ? AND epoch > ? "
                "ORDER BY epoch ASC, id ASC LIMIT 1",
                (current_state, diff_epoch),
            ) as cursor:
                first_same = await cursor.fetchone()
        else:
            async with conn.execute(
                "SELECT timestamp, epoch FROM readings "
                "WHERE sleep_state = ? "
                "ORDER BY epoch ASC, id ASC LIMIT 1",
                (current_state,),
            ) as cursor:
                first_same = await cursor.fetchone()

    if not first_same:
        return None, 0

    since_ts = str(first_same["timestamp"])
    since_epoch = int(first_same["epoch"])
    duration_sec = max(0, latest_epoch - since_epoch)
    return since_ts, duration_sec


async def get_readings_in_range(
    db_path: Path | str, start_epoch: int, end_epoch: int
) -> list[dict[str, Any]]:
    """Fetch readings within [start_epoch, end_epoch] ordered chronologically."""
    async with get_connection(db_path) as conn:
        async with conn.execute(
            "SELECT * FROM readings WHERE epoch >= ? AND epoch <= ? "
            "ORDER BY epoch ASC, id ASC",
            (int(start_epoch), int(end_epoch)),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def get_readings_for_analysis(
    db_path: Path | str, start_epoch: int, end_epoch: int
) -> list[dict[str, Any]]:
    """Fetch only the columns needed for sleep analysis (skips heavy raw_json/alerts blobs)."""
    async with get_connection(db_path) as conn:
        conn.row_factory = None
        async with conn.execute(
            "SELECT epoch, heart_rate, oxygen, movement, sleep_state, sock_disconnected "
            "FROM readings WHERE epoch >= ? AND epoch <= ? "
            "ORDER BY epoch ASC, id ASC",
            (int(start_epoch), int(end_epoch)),
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "epoch": r[0],
                    "heart_rate": r[1],
                    "oxygen": r[2],
                    "movement": r[3],
                    "sleep_state": r[4],
                    "sock_disconnected": r[5],
                }
                for r in rows
            ]


async def get_reading_epoch_bounds(db_path: Path | str = DB_PATH) -> tuple[int | None, int | None]:
    """Return (min_epoch, max_epoch) across all readings."""
    async with get_connection(db_path) as conn:
        async with conn.execute(
            "SELECT MIN(epoch) AS min_e, MAX(epoch) AS max_e FROM readings"
        ) as cursor:
            row = await cursor.fetchone()
            if not row or row["min_e"] is None:
                return None, None
            return int(row["min_e"]), int(row["max_e"])


def _normalize_iso_and_epoch(iso_str: str) -> tuple[str, int]:
    """Parse an ISO-8601 timestamp into (normalized_local_iso, unix_epoch_sec)."""
    if not iso_str or not isinstance(iso_str, str):
        raise ValueError("Zeitstempel darf nicht leer sein.")
    cleaned = iso_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    epoch = int(dt.timestamp())
    return dt.strftime("%Y-%m-%dT%H:%M:%S"), epoch


async def list_manual_naps(
    db_path: Path | str = DB_PATH,
    start_epoch: int | None = None,
    end_epoch: int | None = None,
) -> list[dict[str, Any]]:
    """List manual naps, optionally filtered to those overlapping [start_epoch, end_epoch]."""
    clauses: list[str] = []
    params: list[Any] = []
    if start_epoch is not None:
        clauses.append("(end_epoch IS NULL OR end_epoch >= ?)")
        params.append(int(start_epoch))
    if end_epoch is not None:
        clauses.append("start_epoch <= ?")
        params.append(int(end_epoch))

    sql = "SELECT * FROM manual_naps"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY start_epoch ASC, id ASC"

    async with get_connection(db_path) as conn:
        async with conn.execute(sql, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def get_active_nap(db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    """Return the latest active manual nap (where end_iso IS NULL), or None."""
    async with get_connection(db_path) as conn:
        async with conn.execute(
            "SELECT * FROM manual_naps WHERE end_iso IS NULL ORDER BY start_epoch DESC, id DESC LIMIT 1"
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None


async def create_manual_nap(
    db_path: Path | str,
    start_iso: str,
    end_iso: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Create a manual nap entry and return the stored row."""
    start_norm, start_ep = _normalize_iso_and_epoch(start_iso)
    end_norm: str | None = None
    end_ep: int | None = None
    if end_iso is not None and str(end_iso).strip() != "":
        end_norm, end_ep = _normalize_iso_and_epoch(end_iso)
        if end_ep < start_ep:
            raise ValueError("Endzeit muss nach der Startzeit liegen.")

    created_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    clean_note = (note or "").strip()

    async with get_connection(db_path) as conn:
        cursor = await conn.execute(
            "INSERT INTO manual_naps (start_iso, end_iso, start_epoch, end_epoch, note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (start_norm, end_norm, start_ep, end_ep, clean_note, created_at),
        )
        nap_id = int(cursor.lastrowid or 0)
        await conn.commit()
        async with conn.execute("SELECT * FROM manual_naps WHERE id = ?", (nap_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else {
                "id": nap_id,
                "start_iso": start_norm,
                "end_iso": end_norm,
                "start_epoch": start_ep,
                "end_epoch": end_ep,
                "note": clean_note,
                "created_at": created_at,
            }


async def update_manual_nap(
    db_path: Path | str,
    nap_id: int,
    start_iso: str | None = None,
    end_iso: str | None = None,
    note: str | None = None,
) -> dict[str, Any] | None:
    """Update an existing manual nap and return the updated row, or None if not found."""
    async with get_connection(db_path) as conn:
        async with conn.execute("SELECT * FROM manual_naps WHERE id = ?", (int(nap_id),)) as cur:
            existing = await cur.fetchone()
        if not existing:
            return None

        start_norm = str(existing["start_iso"])
        start_ep = int(existing["start_epoch"])
        end_norm: str | None = existing["end_iso"]
        end_ep: int | None = existing["end_epoch"]
        clean_note = str(existing["note"] or "")

        if start_iso is not None:
            start_norm, start_ep = _normalize_iso_and_epoch(start_iso)
        if end_iso is not None:
            if str(end_iso).strip() == "":
                end_norm, end_ep = None, None
            else:
                end_norm, end_ep = _normalize_iso_and_epoch(end_iso)
        if note is not None:
            clean_note = note.strip()

        if end_ep is not None and end_ep < start_ep:
            raise ValueError("Endzeit muss nach der Startzeit liegen.")

        await conn.execute(
            "UPDATE manual_naps SET start_iso = ?, end_iso = ?, start_epoch = ?, end_epoch = ?, note = ? "
            "WHERE id = ?",
            (start_norm, end_norm, start_ep, end_ep, clean_note, int(nap_id)),
        )
        await conn.commit()
        async with conn.execute("SELECT * FROM manual_naps WHERE id = ?", (int(nap_id),)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def delete_manual_nap(db_path: Path | str, nap_id: int) -> bool:
    """Delete a manual nap by id. Returns True if a row was deleted."""
    async with get_connection(db_path) as conn:
        cursor = await conn.execute("DELETE FROM manual_naps WHERE id = ?", (int(nap_id),))
        await conn.commit()
        return (cursor.rowcount or 0) > 0


async def list_wake_overrides(
    db_path: Path | str = DB_PATH,
    start_epoch: int | None = None,
    end_epoch: int | None = None,
) -> list[dict[str, Any]]:
    """List wake overrides, optionally filtered to those overlapping [start_epoch, end_epoch]."""
    clauses: list[str] = []
    params: list[Any] = []
    if start_epoch is not None:
        clauses.append("end_epoch >= ?")
        params.append(int(start_epoch))
    if end_epoch is not None:
        clauses.append("start_epoch <= ?")
        params.append(int(end_epoch))

    sql = "SELECT * FROM wake_overrides"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY start_epoch ASC, id ASC"

    async with get_connection(db_path) as conn:
        async with conn.execute(sql, params) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def create_wake_override(
    db_path: Path | str,
    start_iso: str,
    end_iso: str,
    reason: str = "false_wake",
    target_state: str = "light",
) -> dict[str, Any]:
    """Create a phase/wake override entry and return the stored row."""
    start_norm, start_ep = _normalize_iso_and_epoch(start_iso)
    end_norm, end_ep = _normalize_iso_and_epoch(end_iso)
    if end_ep <= start_ep:
        raise ValueError("Endzeit muss nach der Startzeit liegen.")

    clean_target = (target_state or "light").strip().lower()
    if clean_target not in {"light", "awake"}:
        raise ValueError("target_state muss 'light' oder 'awake' sein.")

    default_reason = "missed_wake" if clean_target == "awake" else "false_wake"
    clean_reason = (reason or default_reason).strip() or default_reason
    created_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    async with get_connection(db_path) as conn:
        cursor = await conn.execute(
            "INSERT INTO wake_overrides (start_iso, end_iso, start_epoch, end_epoch, target_state, reason, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (start_norm, end_norm, start_ep, end_ep, clean_target, clean_reason, created_at),
        )
        ov_id = int(cursor.lastrowid or 0)
        await conn.commit()
        async with conn.execute("SELECT * FROM wake_overrides WHERE id = ?", (ov_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else {
                "id": ov_id,
                "start_iso": start_norm,
                "end_iso": end_norm,
                "start_epoch": start_ep,
                "end_epoch": end_ep,
                "target_state": clean_target,
                "reason": clean_reason,
                "created_at": created_at,
            }


async def delete_wake_override(db_path: Path | str, override_id: int) -> bool:
    """Delete a wake override by id. Returns True if a row was deleted."""
    async with get_connection(db_path) as conn:
        cursor = await conn.execute("DELETE FROM wake_overrides WHERE id = ?", (int(override_id),))
        await conn.commit()
        return (cursor.rowcount or 0) > 0


async def get_night_boundary(
    db_path: Path | str, night_date: str
) -> dict[str, Any] | None:
    """Return custom night sleep boundary row for a night_date (YYYY-MM-DD), or None."""
    async with get_connection(db_path) as conn:
        async with conn.execute(
            "SELECT * FROM night_boundaries WHERE night_date = ?", (night_date,)
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None


async def get_night_boundaries_for_dates(
    db_path: Path | str, night_dates: list[str]
) -> dict[str, dict[str, Any]]:
    """Return mapping of night_date -> boundary row for the requested ISO dates."""
    if not night_dates:
        return {}
    placeholders = ",".join("?" for _ in night_dates)
    async with get_connection(db_path) as conn:
        async with conn.execute(
            f"SELECT * FROM night_boundaries WHERE night_date IN ({placeholders})",
            tuple(night_dates),
        ) as cursor:
            rows = await cursor.fetchall()
            return {str(r["night_date"]): dict(r) for r in rows}


async def upsert_night_boundary(
    db_path: Path | str,
    night_date: str,
    start_iso: str | None = None,
    end_iso: str | None = None,
    set_start: bool = False,
    set_end: bool = False,
) -> dict[str, Any]:
    """Create or update custom night sleep start/end boundaries for a night_date.

    Use set_start=True with start_iso=None to clear the custom start back to automatic.
    Use set_end=True with end_iso=None to clear the custom end back to automatic.
    """
    date.fromisoformat(night_date)  # validate ISO YYYY-MM-DD
    existing = await get_night_boundary(db_path, night_date)

    res_start_iso = existing["start_iso"] if existing else None
    res_start_ep = existing["start_epoch"] if existing else None
    res_end_iso = existing["end_iso"] if existing else None
    res_end_ep = existing["end_epoch"] if existing else None

    if set_start:
        if start_iso is None or str(start_iso).strip() == "":
            res_start_iso, res_start_ep = None, None
        else:
            res_start_iso, res_start_ep = _normalize_iso_and_epoch(start_iso)

    if set_end:
        if end_iso is None or str(end_iso).strip() == "":
            res_end_iso, res_end_ep = None, None
        else:
            res_end_iso, res_end_ep = _normalize_iso_and_epoch(end_iso)

    if res_start_ep is not None and res_end_ep is not None and res_end_ep <= res_start_ep:
        raise ValueError("Morgen-Aufwachen muss nach dem Start des Nachtschlafes liegen.")

    updated_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    async with get_connection(db_path) as conn:
        if res_start_iso is None and res_end_iso is None:
            await conn.execute(
                "DELETE FROM night_boundaries WHERE night_date = ?", (night_date,)
            )
            await conn.commit()
            return {
                "night_date": night_date,
                "start_iso": None,
                "start_epoch": None,
                "end_iso": None,
                "end_epoch": None,
                "updated_at": updated_at,
            }
        await conn.execute(
            "INSERT INTO night_boundaries (night_date, start_iso, start_epoch, end_iso, end_epoch, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(night_date) DO UPDATE SET "
            "start_iso = excluded.start_iso, start_epoch = excluded.start_epoch, "
            "end_iso = excluded.end_iso, end_epoch = excluded.end_epoch, "
            "updated_at = excluded.updated_at",
            (night_date, res_start_iso, res_start_ep, res_end_iso, res_end_ep, updated_at),
        )
        await conn.commit()
    return {
        "night_date": night_date,
        "start_iso": res_start_iso,
        "start_epoch": res_start_ep,
        "end_iso": res_end_iso,
        "end_epoch": res_end_ep,
        "updated_at": updated_at,
    }


async def delete_night_boundary(db_path: Path | str, night_date: str) -> bool:
    """Reset custom night boundaries for a night_date back to automatic."""
    async with get_connection(db_path) as conn:
        cursor = await conn.execute(
            "DELETE FROM night_boundaries WHERE night_date = ?", (night_date,)
        )
        await conn.commit()
        return (cursor.rowcount or 0) > 0


async def get_ai_profile(db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    """Return the active imported AI sleep profile dict, or None if not set."""
    async with get_connection(db_path) as conn:
        async with conn.execute(
            "SELECT schema_version, profile_json, imported_at FROM ai_sleep_profiles WHERE id = 1"
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return None
            try:
                profile = json.loads(str(row["profile_json"]))
            except json.JSONDecodeError:
                return None
            if not isinstance(profile, dict):
                return None
            profile["schema"] = str(row["schema_version"])
            profile["imported_at"] = str(row["imported_at"])
            return profile


async def save_ai_profile(
    db_path: Path | str,
    profile: dict[str, Any],
    imported_at: str | None = None,
) -> dict[str, Any]:
    """Persist the active imported AI sleep profile (upsert id=1)."""
    ts = imported_at or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    schema_ver = str(profile.get("schema") or "owlet-schlafkreis-ai-profile-v1")
    payload = dict(profile)
    payload["schema"] = schema_ver
    payload["imported_at"] = ts
    serialized = json.dumps(payload, ensure_ascii=False)
    async with get_connection(db_path) as conn:
        await conn.execute(
            "INSERT INTO ai_sleep_profiles (id, schema_version, profile_json, imported_at) "
            "VALUES (1, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "schema_version = excluded.schema_version, "
            "profile_json = excluded.profile_json, "
            "imported_at = excluded.imported_at",
            (schema_ver, serialized, ts),
        )
        await conn.commit()
    return payload


async def delete_ai_profile(db_path: Path | str = DB_PATH) -> bool:
    """Delete the active imported AI sleep profile. Returns True if deleted."""
    async with get_connection(db_path) as conn:
        cursor = await conn.execute("DELETE FROM ai_sleep_profiles WHERE id = 1")
        await conn.commit()
        return (cursor.rowcount or 0) > 0


def _build_day_schedule(night_date: date) -> list[tuple[datetime, datetime, str]]:
    """Build a realistic 24-hour sleep/wake schedule starting at night_date 18:00.

    Covers:
    - Evening offline/charging until bedtime (~19:15–19:45)
    - Night sleep with 45–90 min deep/light cycles & 2–3 clear wake episodes
    - Morning wake-up (~07:10–07:40)
    - Daytime morning nap (~10:15–11:15) & afternoon nap (~14:00–15:30)
    - Sock off/charging during daytime awake periods
    """
    rng = random.Random(night_date.toordinal() * 97 + 13)
    base = datetime(night_date.year, night_date.month, night_date.day, 18, 0, 0)
    end_of_cycle = base + timedelta(hours=24)  # next day 18:00

    # Bedtime between 19:15 and 19:45
    bedtime_offset = rng.randint(75, 105)  # minutes after 18:00
    settle_start = base + timedelta(minutes=bedtime_offset - rng.randint(8, 14))
    sleep_start = base + timedelta(minutes=bedtime_offset)

    # Morning wake-up between 07:10 and 07:40 next day (790..820 min after 18:00)
    morning_wake = base + timedelta(minutes=rng.randint(790, 820))
    morning_sock_off = morning_wake + timedelta(minutes=rng.randint(16, 24))

    # Plan 2 or 3 night wake episodes
    wake_windows: list[tuple[datetime, datetime]] = []
    # Optional late-evening wake (50% of nights)
    if rng.random() < 0.55:
        w0_start = base + timedelta(minutes=rng.randint(275, 315))  # ~22:35-23:15
        w0_end = w0_start + timedelta(minutes=rng.randint(9, 14))
        wake_windows.append((w0_start, w0_end))

    # Classic middle-of-night wake (~01:25-01:55)
    w1_start = base + timedelta(minutes=rng.randint(445, 470))  # 01:25-01:50
    w1_end = w1_start + timedelta(minutes=rng.randint(14, 20))
    wake_windows.append((w1_start, w1_end))

    # Early-morning wake (~04:30-05:00)
    w2_start = base + timedelta(minutes=rng.randint(630, 655))  # 04:30-04:55
    w2_end = w2_start + timedelta(minutes=rng.randint(14, 20))
    wake_windows.append((w2_start, w2_end))

    schedule: list[tuple[datetime, datetime, str]] = []
    schedule.append((base, settle_start, "offline"))
    schedule.append((settle_start, sleep_start, "awake"))

    # Fill night stretches between wake windows with realistic deep/light cycles
    cursor = sleep_start
    all_stops = wake_windows + [(morning_wake, morning_sock_off)]
    for idx, (w_start, w_end) in enumerate(all_stops):
        # First half of night favors deeper sleep; later stretches have more light sleep
        prefer_deep = idx < len(all_stops) - 1
        while cursor < w_start:
            remaining = int((w_start - cursor).total_seconds() // 60)
            if remaining <= 0:
                break
            # Start each stretch with light sleep (10-18 min), then alternate deep/light
            if cursor == sleep_start or (schedule and schedule[-1][2] == "awake"):
                dur = min(remaining, rng.randint(10, 18))
                state = "light"
            elif schedule[-1][2] == "light":
                cycle_min = 38 if prefer_deep else 25
                cycle_max = 72 if prefer_deep else 48
                dur = min(remaining, rng.randint(cycle_min, cycle_max))
                state = "deep"
            else:
                dur = min(remaining, rng.randint(18, 36))
                state = "light"
            nxt = cursor + timedelta(minutes=dur)
            schedule.append((cursor, nxt, state))
            cursor = nxt

        # Add the wake episode
        schedule.append((w_start, w_end, "awake"))
        cursor = w_end

    # Daytime: morning nap (~10:15-11:15) and afternoon nap (~14:00-15:30)
    nap1_start = base + timedelta(minutes=rng.randint(965, 985))  # 10:05-10:25
    nap1_dur = rng.randint(52, 70)
    nap1_end = nap1_start + timedelta(minutes=nap1_dur)

    nap2_start = base + timedelta(minutes=rng.randint(1190, 1215))  # 13:50-14:15
    nap2_dur = rng.randint(75, 98)
    nap2_end = nap2_start + timedelta(minutes=nap2_dur)

    # Morning awake (sock charging) -> Nap 1
    schedule.append((morning_sock_off, nap1_start - timedelta(minutes=5), "offline"))
    schedule.append((nap1_start - timedelta(minutes=5), nap1_start, "awake"))
    nap1_mid1 = nap1_start + timedelta(minutes=12)
    nap1_mid2 = nap1_end - timedelta(minutes=14)
    schedule.append((nap1_start, nap1_mid1, "light"))
    schedule.append((nap1_mid1, nap1_mid2, "deep"))
    schedule.append((nap1_mid2, nap1_end, "light"))
    schedule.append((nap1_end, nap1_end + timedelta(minutes=5), "awake"))

    # Midday awake (sock charging) -> Nap 2
    schedule.append((nap1_end + timedelta(minutes=5), nap2_start - timedelta(minutes=5), "offline"))
    schedule.append((nap2_start - timedelta(minutes=5), nap2_start, "awake"))
    nap2_mid1 = nap2_start + timedelta(minutes=14)
    nap2_mid2 = nap2_end - timedelta(minutes=18)
    schedule.append((nap2_start, nap2_mid1, "light"))
    schedule.append((nap2_mid1, nap2_mid2, "deep"))
    schedule.append((nap2_mid2, nap2_end, "light"))
    schedule.append((nap2_end, nap2_end + timedelta(minutes=6), "awake"))

    # Late afternoon offline until 18:00 next evening
    schedule.append((nap2_end + timedelta(minutes=6), end_of_cycle, "offline"))
    return schedule


def generate_vital_sample(
    state: str,
    rng: random.Random,
    prev_hr: float | None = None,
    prev_spo2: float | None = None,
    prev_temp: float | None = None,
    battery: float = 95.0,
) -> dict[str, Any]:
    """Generate a single realistic vital-sign sample for the given sleep_state."""
    if state == "offline":
        new_batt = min(100.0, battery + 0.45)
        return {
            "heart_rate": None,
            "oxygen": None,
            "movement": 0,
            "sleep_state": "offline",
            "battery": int(round(new_batt)),
            "charging": 1,
            "signal_strength": rng.randint(88, 96),
            "skin_temp": None,
            "base_station_on": 1,
            "sock_disconnected": 1,
            "alerts_json": "[]",
            "raw_json": None,
            "is_demo": 1,
            "_battery_f": new_batt,
        }

    if state == "deep":
        hr_lo, hr_hi = 112, 126
        sp_lo, sp_hi = 97, 100
        mv_lo, mv_hi = 0, 4
        t_lo, t_hi = 36.4, 36.8
    elif state == "light":
        hr_lo, hr_hi = 122, 135
        sp_lo, sp_hi = 96, 99
        mv_lo, mv_hi = 3, 12
        t_lo, t_hi = 36.5, 36.9
    else:  # awake
        hr_lo, hr_hi = 138, 158
        sp_lo, sp_hi = 96, 100
        mv_lo, mv_hi = 18, 45
        t_lo, t_hi = 36.6, 37.1

    hr_target = (hr_lo + hr_hi) / 2.0
    if prev_hr is None:
        hr_val = rng.uniform(hr_lo, hr_hi)
    else:
        # Smooth drift toward state's range
        hr_val = prev_hr + (hr_target - prev_hr) * 0.35 + rng.uniform(-2.5, 2.5)
        hr_val = max(hr_lo, min(hr_hi, hr_val))

    sp_target = (sp_lo + sp_hi) / 2.0
    if prev_spo2 is None:
        sp_val = rng.uniform(sp_lo, sp_hi)
    else:
        sp_val = prev_spo2 + (sp_target - prev_spo2) * 0.4 + rng.uniform(-0.8, 0.8)
        sp_val = max(sp_lo, min(sp_hi, sp_val))

    t_target = (t_lo + t_hi) / 2.0
    if prev_temp is None:
        t_val = rng.uniform(t_lo, t_hi)
    else:
        t_val = prev_temp + (t_target - prev_temp) * 0.25 + rng.uniform(-0.05, 0.05)
        t_val = max(t_lo, min(t_hi, t_val))

    movement = rng.randint(mv_lo, mv_hi)
    new_batt = max(20.0, battery - 0.045)

    return {
        "heart_rate": int(round(hr_val)),
        "oxygen": int(round(sp_val)),
        "movement": movement,
        "sleep_state": state,
        "battery": int(round(new_batt)),
        "charging": 0,
        "signal_strength": rng.randint(84, 96),
        "skin_temp": round(t_val, 1),
        "base_station_on": 1,
        "sock_disconnected": 0,
        "alerts_json": "[]",
        "raw_json": None,
        "is_demo": 1,
        "_battery_f": new_batt,
    }


async def seed_demo_data(
    db_path: Path | str = DB_PATH,
    force: bool = False,
    now: datetime | None = None,
) -> int:
    """Seed 3 realistic nights + days of baby sleep data up to the current local time.

    Skips seeding if readings already exist unless `force=True`.
    When `force=True`, only existing demo readings are cleared (real Owlet readings are preserved).
    Returns the number of inserted readings.
    """
    existing = await count_readings(db_path)
    if existing > 0 and not force:
        return 0
    if force and existing > 0:
        await clear_demo_readings(db_path)

    current = (now or datetime.now()).replace(second=0, microsecond=0)
    # Build 4 consecutive 24h night+day cycles starting 3 days ago at 18:00
    # so we always have 3 full prior nights plus today's activity right up to `current`.
    start_night_date = current.date() - timedelta(days=3)
    schedules: list[tuple[datetime, datetime, str]] = []
    for day_offset in range(5):
        night_d = start_night_date + timedelta(days=day_offset)
        schedules.extend(_build_day_schedule(night_d))

    rng = random.Random(4207)
    readings: list[dict[str, Any]] = []
    prev_hr: float | None = None
    prev_spo2: float | None = None
    prev_temp: float | None = None
    battery = 98.0

    for seg_start, seg_end, state in schedules:
        if seg_start > current:
            break
        effective_end = min(seg_end, current + timedelta(minutes=1))
        t = seg_start
        while t < effective_end:
            sample = generate_vital_sample(
                state=state,
                rng=rng,
                prev_hr=prev_hr,
                prev_spo2=prev_spo2,
                prev_temp=prev_temp,
                battery=battery,
            )
            battery = sample.pop("_battery_f")
            if sample["heart_rate"] is not None:
                prev_hr = float(sample["heart_rate"])
            if sample["oxygen"] is not None:
                prev_spo2 = float(sample["oxygen"])
            if sample["skin_temp"] is not None:
                prev_temp = float(sample["skin_temp"])

            sample["timestamp"] = t.strftime("%Y-%m-%dT%H:%M:%S")
            sample["epoch"] = int(t.timestamp())
            readings.append(sample)
            t += timedelta(minutes=1)

    return await insert_readings_bulk(db_path, readings)
