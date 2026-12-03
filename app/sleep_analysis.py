"""Sleep window analysis, segment grouping, wake-event extraction, and summaries."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from app.database import get_reading_epoch_bounds, get_readings_in_range

WindowMode = Literal["night", "day24"]

GAP_OFFLINE_THRESHOLD_SEC = 300  # > 5 minutes between readings -> offline gap
MIN_BLIP_DURATION_SEC = 120      # < 2 minutes sandwiched blip -> smooth out


def resolve_window(
    mode: WindowMode,
    date_str: str | None = None,
    night_start_hour: int = 18,
    night_end_hour: int = 9,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute window boundaries, metadata, and `now_offset_min` for a mode & date."""
    current = now or datetime.now()

    if date_str:
        target_date = date.fromisoformat(date_str)
    elif mode == "night":
        # Before night_start_hour (e.g. daytime or early morning), show last night's full circle
        if current.hour < night_start_hour:
            target_date = current.date() - timedelta(days=1)
        else:
            target_date = current.date()
    else:
        target_date = current.date()

    if mode == "night":
        window_start = datetime(
            target_date.year, target_date.month, target_date.day, night_start_hour, 0, 0
        )
        if night_end_hour <= night_start_hour:
            end_date = target_date + timedelta(days=1)
        else:
            end_date = target_date
        window_end = datetime(end_date.year, end_date.month, end_date.day, night_end_hour, 0, 0)
        window_end_display = window_end
        window_hours = round((window_end - window_start).total_seconds() / 3600.0, 2)
        label = f"{window_start.strftime('%d.%m.')} – {window_end.strftime('%d.%m.')}"
    else:
        window_start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0)
        window_end = window_start + timedelta(days=1)
        window_end_display = datetime(
            target_date.year, target_date.month, target_date.day, 23, 59, 59
        )
        window_hours = 24.0
        label = target_date.strftime("%d.%m.%Y")

    now_offset_min: float | None = None
    if window_start <= current <= window_end:
        now_offset_min = round((current - window_start).total_seconds() / 60.0, 2)

    return {
        "mode": mode,
        "date": target_date.isoformat(),
        "label": label,
        "window_start_dt": window_start,
        "window_end_dt": window_end,
        "window_start": window_start.strftime("%Y-%m-%dT%H:%M:%S"),
        "window_end": window_end_display.strftime("%Y-%m-%dT%H:%M:%S"),
        "window_hours": window_hours,
        "night_start_hour": night_start_hour,
        "night_end_hour": night_end_hour,
        "now_offset_min": now_offset_min,
    }


def _classify_reading(reading: dict[str, Any], wake_movement_threshold: int) -> str:
    """Normalize a raw DB reading into 'deep', 'light', 'awake', or 'offline'."""
    raw_state = str(reading.get("sleep_state") or "offline").lower()
    if raw_state == "offline" or reading.get("sock_disconnected") == 1:
        return "offline"
    if raw_state == "awake":
        return "awake"
    movement = reading.get("movement")
    if movement is not None and int(movement) >= wake_movement_threshold:
        return "awake"
    if raw_state in {"deep", "light"}:
        return raw_state
    return "light"


def _compute_run_stats(
    seg_id: int,
    state: str,
    start_epoch: int,
    end_epoch: int,
    readings: list[dict[str, Any]],
    window_start_epoch: int,
) -> dict[str, Any]:
    """Compute segment timing and vital aggregates."""
    hrs = [int(r["heart_rate"]) for r in readings if r.get("heart_rate") is not None]
    spo2s = [int(r["oxygen"]) for r in readings if r.get("oxygen") is not None]
    mvs = [int(r["movement"]) for r in readings if r.get("movement") is not None]

    start_dt = datetime.fromtimestamp(start_epoch)
    end_dt = datetime.fromtimestamp(end_epoch)
    start_offset_min = max(0.0, (start_epoch - window_start_epoch) / 60.0)
    end_offset_min = max(start_offset_min, (end_epoch - window_start_epoch) / 60.0)
    duration_min = max(0.0, (end_epoch - start_epoch) / 60.0)

    return {
        "id": seg_id,
        "start": start_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "end": end_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "start_offset_min": round(start_offset_min, 2),
        "end_offset_min": round(end_offset_min, 2),
        "duration_min": round(duration_min, 1),
        "state": state,
        "avg_hr": round(sum(hrs) / len(hrs), 1) if hrs else None,
        "min_hr": min(hrs) if hrs else None,
        "max_hr": max(hrs) if hrs else None,
        "avg_spo2": round(sum(spo2s) / len(spo2s), 1) if spo2s else None,
        "min_spo2": min(spo2s) if spo2s else None,
        "avg_movement": round(sum(mvs) / len(mvs), 1) if mvs else None,
        "max_movement": max(mvs) if mvs else None,
    }


def _build_segments(
    readings: list[dict[str, Any]],
    window_start_epoch: int,
    window_end_epoch: int,
    wake_movement_threshold: int,
    now_epoch: int,
) -> list[dict[str, Any]]:
    """Group readings into contiguous smoothed sleep segments, marking >5 min gaps offline."""
    if not readings:
        return []

    # Step 1: Build raw runs with gap detection (> 5 min -> offline)
    raw_runs: list[dict[str, Any]] = []

    def append_or_extend(state: str, start_ep: int, end_ep: int, items: list[dict[str, Any]]) -> None:
        if end_ep <= start_ep:
            return
        if raw_runs and raw_runs[-1]["state"] == state and raw_runs[-1]["end_epoch"] == start_ep:
            raw_runs[-1]["end_epoch"] = end_ep
            raw_runs[-1]["readings"].extend(items)
        else:
            raw_runs.append(
                {
                    "state": state,
                    "start_epoch": start_ep,
                    "end_epoch": end_ep,
                    "readings": list(items),
                }
            )

    n = len(readings)
    for i, r in enumerate(readings):
        ep = max(window_start_epoch, int(r["epoch"]))
        if ep >= window_end_epoch:
            break
        state = _classify_reading(r, wake_movement_threshold)

        if i + 1 < n:
            next_ep = min(window_end_epoch, int(readings[i + 1]["epoch"]))
            gap = next_ep - ep
            if gap > GAP_OFFLINE_THRESHOLD_SEC:
                point_end = min(ep + 60, next_ep, window_end_epoch)
                append_or_extend(state, ep, point_end, [r])
                append_or_extend("offline", point_end, next_ep, [])
            else:
                point_end = max(ep + 1, next_ep)
                append_or_extend(state, ep, min(point_end, window_end_epoch), [r])
        else:
            # Last reading in window
            if 0 < (now_epoch - ep) <= GAP_OFFLINE_THRESHOLD_SEC:
                point_end = min(now_epoch, window_end_epoch)
            else:
                point_end = min(ep + 60, window_end_epoch)
            append_or_extend(state, ep, max(ep + 1, point_end), [r])

    if not raw_runs:
        return []

    # Step 2: Smooth tiny <2 min sandwiched blips (e.g., 1-min noise between identical states)
    smoothed = list(raw_runs)
    changed = True
    while changed and len(smoothed) >= 3:
        changed = False
        new_runs: list[dict[str, Any]] = []
        i = 0
        while i < len(smoothed):
            if (
                0 < i < len(smoothed) - 1
                and smoothed[i]["state"] != "offline"
                and (smoothed[i]["end_epoch"] - smoothed[i]["start_epoch"]) < MIN_BLIP_DURATION_SEC
                and new_runs
                and new_runs[-1]["state"] == smoothed[i + 1]["state"]
            ):
                # Merge prev + blip + next
                prev = new_runs[-1]
                nxt = smoothed[i + 1]
                prev["end_epoch"] = nxt["end_epoch"]
                prev["readings"].extend(smoothed[i]["readings"])
                prev["readings"].extend(nxt["readings"])
                i += 2
                changed = True
            else:
                if (
                    new_runs
                    and new_runs[-1]["state"] == smoothed[i]["state"]
                    and new_runs[-1]["end_epoch"] == smoothed[i]["start_epoch"]
                ):
                    new_runs[-1]["end_epoch"] = smoothed[i]["end_epoch"]
                    new_runs[-1]["readings"].extend(smoothed[i]["readings"])
                else:
                    new_runs.append(smoothed[i])
                i += 1
        smoothed = new_runs

    # Step 3: Materialize final segment dicts
    segments: list[dict[str, Any]] = []
    for idx, run in enumerate(smoothed, start=1):
        segments.append(
            _compute_run_stats(
                seg_id=idx,
                state=run["state"],
                start_epoch=run["start_epoch"],
                end_epoch=run["end_epoch"],
                readings=run["readings"],
                window_start_epoch=window_start_epoch,
            )
        )
    return segments


def _build_timeseries(
    readings: list[dict[str, Any]],
    window_start_epoch: int,
    bucket_sec: int,
    wake_movement_threshold: int,
) -> list[dict[str, Any]]:
    """Downsample readings into fixed-size time buckets for smooth chart rendering."""
    if not readings:
        return []

    buckets: dict[int, list[dict[str, Any]]] = {}
    for r in readings:
        ep = int(r["epoch"])
        if ep < window_start_epoch:
            continue
        idx = (ep - window_start_epoch) // bucket_sec
        buckets.setdefault(idx, []).append(r)

    timeseries: list[dict[str, Any]] = []
    for idx in sorted(buckets.keys()):
        items = buckets[idx]
        bucket_epoch = window_start_epoch + idx * bucket_sec
        t_iso = datetime.fromtimestamp(bucket_epoch).strftime("%Y-%m-%dT%H:%M:%S")
        offset_min = round((bucket_epoch - window_start_epoch) / 60.0, 2)

        states = [_classify_reading(r, wake_movement_threshold) for r in items]
        # Prefer the most common state; break ties in favor of awake > light > deep > offline
        counts = Counter(states)
        priority = {"awake": 3, "light": 2, "deep": 1, "offline": 0}
        dominant_state = max(counts.keys(), key=lambda s: (counts[s], priority.get(s, 0)))

        hrs = [int(r["heart_rate"]) for r in items if r.get("heart_rate") is not None]
        spo2s = [int(r["oxygen"]) for r in items if r.get("oxygen") is not None]
        mvs = [int(r["movement"]) for r in items if r.get("movement") is not None]

        timeseries.append(
            {
                "t": t_iso,
                "offset_min": offset_min,
                "hr": round(sum(hrs) / len(hrs), 1) if hrs else None,
                "spo2": round(sum(spo2s) / len(spo2s), 1) if spo2s else None,
                "movement": round(sum(mvs) / len(mvs), 1) if mvs else None,
                "state": dominant_state,
            }
        )
    return timeseries


def _compute_summary(
    segments: list[dict[str, Any]],
    wake_events: list[dict[str, Any]],
    readings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute overall sleep statistics for the analyzed window."""
    deep_min = sum(s["duration_min"] for s in segments if s["state"] == "deep")
    light_min = sum(s["duration_min"] for s in segments if s["state"] == "light")
    awake_min = sum(s["duration_min"] for s in segments if s["state"] == "awake")
    offline_min = sum(s["duration_min"] for s in segments if s["state"] == "offline")
    total_sleep_min = deep_min + light_min

    # Longest contiguous sleep stretch (deep + light without awake or offline break)
    longest_stretch = 0.0
    current_stretch = 0.0
    for s in segments:
        if s["state"] in {"deep", "light"}:
            current_stretch += s["duration_min"]
            if current_stretch > longest_stretch:
                longest_stretch = current_stretch
        else:
            current_stretch = 0.0

    valid_hrs = [int(r["heart_rate"]) for r in readings if r.get("heart_rate") is not None]
    valid_spo2s = [int(r["oxygen"]) for r in readings if r.get("oxygen") is not None]

    return {
        "total_sleep_min": round(total_sleep_min, 1),
        "deep_sleep_min": round(deep_min, 1),
        "light_sleep_min": round(light_min, 1),
        "awake_min": round(awake_min, 1),
        "offline_min": round(offline_min, 1),
        "wake_count": len(wake_events),
        "longest_stretch_min": round(longest_stretch, 1),
        "avg_hr": round(sum(valid_hrs) / len(valid_hrs), 1) if valid_hrs else None,
        "avg_spo2": round(sum(valid_spo2s) / len(valid_spo2s), 1) if valid_spo2s else None,
        "min_spo2": min(valid_spo2s) if valid_spo2s else None,
    }


def analyze_readings(
    readings: list[dict[str, Any]],
    mode: WindowMode = "night",
    date_str: str | None = None,
    night_start_hour: int = 18,
    night_end_hour: int = 9,
    wake_movement_threshold: int = 15,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run full sleep-circle analysis on a list of readings for the specified window."""
    current = now or datetime.now()
    win = resolve_window(
        mode=mode,
        date_str=date_str,
        night_start_hour=night_start_hour,
        night_end_hour=night_end_hour,
        now=current,
    )
    start_epoch = int(win["window_start_dt"].timestamp())
    end_epoch = int(win["window_end_dt"].timestamp())
    now_epoch = int(current.timestamp())

    # Filter readings defensively to [start_epoch, end_epoch]
    scoped = [r for r in readings if start_epoch <= int(r["epoch"]) <= end_epoch]

    segments = _build_segments(
        readings=scoped,
        window_start_epoch=start_epoch,
        window_end_epoch=end_epoch,
        wake_movement_threshold=wake_movement_threshold,
        now_epoch=now_epoch,
    )

    wake_events = [
        {
            "id": seg["id"],
            "start": seg["start"],
            "end": seg["end"],
            "duration_min": seg["duration_min"],
            "avg_hr": seg["avg_hr"],
            "min_spo2": seg["min_spo2"],
            "max_movement": seg["max_movement"],
            "start_offset_min": seg["start_offset_min"],
            "end_offset_min": seg["end_offset_min"],
        }
        for seg in segments
        if seg["state"] == "awake" and seg["duration_min"] >= 1.0
    ]

    bucket_sec = 60 if mode == "night" else 120
    timeseries = _build_timeseries(
        readings=scoped,
        window_start_epoch=start_epoch,
        bucket_sec=bucket_sec,
        wake_movement_threshold=wake_movement_threshold,
    )

    summary = _compute_summary(segments=segments, wake_events=wake_events, readings=scoped)

    return {
        "mode": win["mode"],
        "date": win["date"],
        "label": win["label"],
        "window_start": win["window_start"],
        "window_end": win["window_end"],
        "window_hours": win["window_hours"],
        "night_start_hour": win["night_start_hour"],
        "night_end_hour": win["night_end_hour"],
        "now_offset_min": win["now_offset_min"],
        "segments": segments,
        "wake_events": wake_events,
        "timeseries": timeseries,
        "summary": summary,
    }


async def get_window_analysis(
    db_path: Path | str,
    mode: WindowMode = "night",
    date_str: str | None = None,
    night_start_hour: int = 18,
    night_end_hour: int = 9,
    wake_movement_threshold: int = 15,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch readings for the requested window from SQLite and analyze them."""
    current = now or datetime.now()
    win = resolve_window(
        mode=mode,
        date_str=date_str,
        night_start_hour=night_start_hour,
        night_end_hour=night_end_hour,
        now=current,
    )
    start_epoch = int(win["window_start_dt"].timestamp())
    end_epoch = int(win["window_end_dt"].timestamp())

    readings = await get_readings_in_range(db_path, start_epoch, end_epoch)
    return analyze_readings(
        readings=readings,
        mode=mode,
        date_str=win["date"],
        night_start_hour=night_start_hour,
        night_end_hour=night_end_hour,
        wake_movement_threshold=wake_movement_threshold,
        now=current,
    )


async def get_available_days(
    db_path: Path | str,
    mode: WindowMode = "night",
    night_start_hour: int = 18,
    night_end_hour: int = 9,
    wake_movement_threshold: int = 15,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return available dates (newest first) with sleep summary metrics."""
    min_ep, max_ep = await get_reading_epoch_bounds(db_path)
    if min_ep is None or max_ep is None:
        return []

    current = now or datetime.now()
    min_date = datetime.fromtimestamp(min_ep).date() - timedelta(days=1)
    max_date = datetime.fromtimestamp(max_ep).date()

    results: list[dict[str, Any]] = []
    cursor_date = max_date
    while cursor_date >= min_date:
        d_str = cursor_date.isoformat()
        win = resolve_window(
            mode=mode,
            date_str=d_str,
            night_start_hour=night_start_hour,
            night_end_hour=night_end_hour,
            now=current,
        )
        start_epoch = int(win["window_start_dt"].timestamp())
        end_epoch = int(win["window_end_dt"].timestamp())
        readings = await get_readings_in_range(db_path, start_epoch, end_epoch)
        if readings:
            analysis = analyze_readings(
                readings=readings,
                mode=mode,
                date_str=d_str,
                night_start_hour=night_start_hour,
                night_end_hour=night_end_hour,
                wake_movement_threshold=wake_movement_threshold,
                now=current,
            )
            results.append(
                {
                    "date": analysis["date"],
                    "label": analysis["label"],
                    "total_sleep_min": analysis["summary"]["total_sleep_min"],
                    "wake_count": analysis["summary"]["wake_count"],
                }
            )
        cursor_date -= timedelta(days=1)

    return results
