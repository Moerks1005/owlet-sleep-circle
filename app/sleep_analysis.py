"""Sleep window analysis, segment grouping, wake-event extraction, and summaries."""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
import statistics
from typing import Any, Literal

from app.cache import (
    get_cached_day_summary,
    get_cached_days_list,
    get_cached_window,
    set_cached_day_summary,
    set_cached_days_list,
    set_cached_window,
)
from app.database import (
    get_night_boundaries_for_dates,
    get_reading_epoch_bounds,
    get_readings_for_analysis,
    list_manual_naps,
    list_wake_overrides,
)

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


NO_SOCK_WAKE_NOTE = "Socke nicht angelegt – keine weiteren Daten verfügbar"
NIGHT_WAKE_START_HOUR = 18
NIGHT_WAKE_END_HOUR = 8
MORNING_WAKE_EARLIEST_HOUR = 4


def _wake_period_for_epoch(epoch: int) -> Literal["night", "day"]:
    """Fallback classifier for an epoch as 'night' (18:00–08:00) or 'day' (08:00–18:00)."""
    dt = datetime.fromtimestamp(epoch)
    if dt.hour >= NIGHT_WAKE_START_HOUR or dt.hour < NIGHT_WAKE_END_HOUR:
        return "night"
    return "day"


def _compute_run_stats(
    seg_id: int,
    state: str,
    start_epoch: int,
    end_epoch: int,
    readings: list[dict[str, Any]],
    window_start_epoch: int,
    is_manual: bool = False,
    manual_nap_id: int | None = None,
    note: str = "",
    sock_worn: bool = True,
    wake_period: Literal["night", "day"] | None = None,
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
    resolved_period = (
        (wake_period or _wake_period_for_epoch(start_epoch))
        if state == "awake"
        else None
    )
    resolved_note = note
    if state == "awake" and not sock_worn and not resolved_note:
        resolved_note = NO_SOCK_WAKE_NOTE

    return {
        "id": seg_id,
        "start": start_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "end": end_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "start_offset_min": round(start_offset_min, 2),
        "end_offset_min": round(end_offset_min, 2),
        "duration_min": round(duration_min, 1),
        "state": state,
        "sock_worn": sock_worn,
        "wake_period": resolved_period,
        "avg_hr": round(sum(hrs) / len(hrs), 1) if hrs else None,
        "min_hr": min(hrs) if hrs else None,
        "max_hr": max(hrs) if hrs else None,
        "avg_spo2": round(sum(spo2s) / len(spo2s), 1) if spo2s else None,
        "min_spo2": min(spo2s) if spo2s else None,
        "avg_movement": round(sum(mvs) / len(mvs), 1) if mvs else None,
        "max_movement": max(mvs) if mvs else None,
        "is_manual": is_manual,
        "manual_nap_id": manual_nap_id,
        "note": resolved_note,
    }


def _sensitivity_thresholds(
    wake_min_duration_min: int, wake_sensitivity: str
) -> tuple[float, float]:
    """Return (min_dur_min, hr_delta) for the selected wake sensitivity profile."""
    sens = (wake_sensitivity or "balanced").strip().lower()
    base_dur = max(1, int(wake_min_duration_min))
    if sens == "sensitive":
        return float(max(2, base_dur - 2)), 4.0
    if sens == "strict":
        return float(max(8, base_dur + 3)), 12.0
    return float(base_dur), 8.0


def _merge_adjacent_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge contiguous non-manual runs that share the same sleep state and sock_worn status."""
    merged: list[dict[str, Any]] = []
    for run in runs:
        if (
            merged
            and not merged[-1].get("is_manual")
            and not run.get("is_manual")
            and merged[-1]["state"] == run["state"]
            and bool(merged[-1].get("sock_worn", True)) == bool(run.get("sock_worn", True))
            and merged[-1]["end_epoch"] == run["start_epoch"]
        ):
            merged[-1]["end_epoch"] = run["end_epoch"]
            merged[-1]["readings"].extend(run["readings"])
        else:
            merged.append(run)
    return merged


def _convert_offline_to_no_sock_awake(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert offline (sock not worn) runs into awake runs with sock_worn=False."""
    converted: list[dict[str, Any]] = []
    for run in runs:
        item = dict(run)
        item["readings"] = list(run.get("readings", []))
        if item["state"] == "offline":
            item["state"] = "awake"
            item["sock_worn"] = False
            item["note"] = NO_SOCK_WAKE_NOTE
        converted.append(item)
    return _merge_adjacent_runs(converted)


def _merge_sleep_episodes_from_runs(runs: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """Merge contiguous deep/light runs into (start_epoch, end_epoch) sleep episodes."""
    episodes: list[tuple[int, int]] = []
    for run in runs:
        if run.get("state") not in {"deep", "light"}:
            continue
        s_ep = int(run["start_epoch"])
        e_ep = int(run["end_epoch"])
        if e_ep <= s_ep:
            continue
        if episodes and (s_ep - episodes[-1][1]) <= 60:
            episodes[-1] = (episodes[-1][0], max(episodes[-1][1], e_ep))
        else:
            episodes.append((s_ep, e_ep))
    return episodes


def _detect_night_sleep_boundaries(
    runs: list[dict[str, Any]],
    night_date: date,
    now_epoch: int,
    custom_boundary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve night sleep start & morning wake-up end for a given night_date.

    Automatic rules:
    - Start: beginning of the first sleep episode starting at or after night_date 18:00.
    - End (morning wake-up): end of the last sleep episode starting before (night_date+1) 08:00
      and ending at or after (night_date+1) 04:00 (so waking only counts as morning wake-up
      if the baby does not fall back asleep before 08:00).
    User custom overrides (custom_boundary) take precedence for start and/or end.
    """
    next_day = night_date + timedelta(days=1)
    evening_1800 = int(datetime(night_date.year, night_date.month, night_date.day, NIGHT_WAKE_START_HOUR, 0, 0).timestamp())
    morning_0400 = int(datetime(next_day.year, next_day.month, next_day.day, MORNING_WAKE_EARLIEST_HOUR, 0, 0).timestamp())
    morning_0600 = int(datetime(next_day.year, next_day.month, next_day.day, 6, 0, 0).timestamp())
    morning_0800 = int(datetime(next_day.year, next_day.month, next_day.day, NIGHT_WAKE_END_HOUR, 0, 0).timestamp())

    episodes = _merge_sleep_episodes_from_runs(runs)

    # 1. Auto start: first sleep episode starting >= 18:00 (and before 06:00 next morning)
    evening_candidates = [
        (s, e) for (s, e) in episodes if evening_1800 <= s < morning_0600
    ]
    meaningful_evening = [(s, e) for (s, e) in evening_candidates if (e - s) >= 300]
    auto_start_ep: int | None = None
    if meaningful_evening:
        auto_start_ep = meaningful_evening[0][0]
    elif evening_candidates:
        auto_start_ep = evening_candidates[0][0]

    custom_start_ep = (
        int(custom_boundary["start_epoch"])
        if custom_boundary and custom_boundary.get("start_epoch") is not None
        else None
    )
    start_is_manual = custom_start_ep is not None
    resolved_start_ep = custom_start_ep if start_is_manual else auto_start_ep

    # 2. Auto end: end of the last sleep episode starting < 08:00 next morning (and ending >= 04:00)
    #    Only if baby is not still actively sleeping in that episode right now.
    search_floor = resolved_start_ep if resolved_start_ep is not None else (morning_0400 - 12 * 3600)
    morning_candidates = [
        (s, e)
        for (s, e) in episodes
        if s >= search_floor - 60 and s < morning_0800 and e >= morning_0400
    ]
    auto_end_ep: int | None = None
    if morning_candidates:
        last_s, last_e = morning_candidates[-1]
        has_awake_after = any(
            r.get("state") == "awake" and int(r["start_epoch"]) >= last_e - 60
            for r in runs
        )
        still_sleeping_now = (not has_awake_after) and (abs(now_epoch - last_e) <= 300)
        if not still_sleeping_now:
            auto_end_ep = last_e

    custom_end_ep = (
        int(custom_boundary["end_epoch"])
        if custom_boundary and custom_boundary.get("end_epoch") is not None
        else None
    )
    end_is_manual = custom_end_ep is not None
    resolved_end_ep = custom_end_ep if end_is_manual else auto_end_ep

    # Guard against inverted manual/auto combination
    if resolved_start_ep is not None and resolved_end_ep is not None and resolved_end_ep <= resolved_start_ep:
        if start_is_manual and not end_is_manual:
            resolved_end_ep = None
        elif end_is_manual and not start_is_manual:
            resolved_start_ep = None

    return {
        "night_date": night_date.isoformat(),
        "start_epoch": resolved_start_ep,
        "end_epoch": resolved_end_ep,
        "start": datetime.fromtimestamp(resolved_start_ep).strftime("%Y-%m-%dT%H:%M:%S")
        if resolved_start_ep is not None
        else None,
        "end": datetime.fromtimestamp(resolved_end_ep).strftime("%Y-%m-%dT%H:%M:%S")
        if resolved_end_ep is not None
        else None,
        "start_is_manual": start_is_manual,
        "end_is_manual": end_is_manual,
        "auto_start": datetime.fromtimestamp(auto_start_ep).strftime("%Y-%m-%dT%H:%M:%S")
        if auto_start_ep is not None
        else None,
        "auto_end": datetime.fromtimestamp(auto_end_ep).strftime("%Y-%m-%dT%H:%M:%S")
        if auto_end_ep is not None
        else None,
    }


def _split_and_classify_awake_runs(
    runs: list[dict[str, Any]],
    night_intervals: list[tuple[int, int]],
    fallback_fixed: bool = False,
) -> list[dict[str, Any]]:
    """Split awake runs at night-boundary timestamps and tag wake_period ('night' vs 'day')."""
    split_points: set[int] = set()
    for n_start, n_end in night_intervals:
        split_points.add(n_start)
        split_points.add(n_end)

    result: list[dict[str, Any]] = []
    for run in runs:
        if run.get("state") != "awake":
            result.append(run)
            continue

        cur_start = int(run["start_epoch"])
        run_end = int(run["end_epoch"])
        run_readings = run.get("readings", [])
        if run_end <= cur_start:
            continue

        boundaries: list[int] = [p for p in split_points if cur_start < p < run_end]
        if fallback_fixed and not night_intervals:
            start_dt = datetime.fromtimestamp(cur_start)
            end_dt = datetime.fromtimestamp(run_end)
            d = start_dt.date()
            end_d = end_dt.date()
            while d <= end_d:
                for hour in (NIGHT_WAKE_END_HOUR, NIGHT_WAKE_START_HOUR):
                    b_ep = int(datetime(d.year, d.month, d.day, hour, 0, 0).timestamp())
                    if cur_start < b_ep < run_end:
                        boundaries.append(b_ep)
                d += timedelta(days=1)

        boundaries = sorted(set(boundaries))
        points = [cur_start, *boundaries, run_end]
        for p_start, p_end in zip(points, points[1:]):
            if p_end <= p_start:
                continue
            mid_ep = (p_start + p_end) // 2
            if night_intervals:
                is_night = any(n_s <= mid_ep < n_e for (n_s, n_e) in night_intervals)
                period: Literal["night", "day"] = "night" if is_night else "day"
            elif fallback_fixed:
                period = _wake_period_for_epoch(mid_ep)
            else:
                period = "day"

            piece = dict(run)
            piece["start_epoch"] = p_start
            piece["end_epoch"] = p_end
            piece["wake_period"] = period
            piece["readings"] = [
                r for r in run_readings if p_start <= int(r["epoch"]) < p_end
            ]
            result.append(piece)

    return result


def _apply_smart_wake_filter(
    runs: list[dict[str, Any]],
    hr_baseline: float | None,
    wake_movement_threshold: int,
    wake_min_duration_min: int,
    wake_sensitivity: str,
) -> list[dict[str, Any]]:
    """Reclassify brief or low-arousal false-wake segments (with sock worn) as light sleep and merge."""
    if not runs:
        return []
    min_dur, hr_delta = _sensitivity_thresholds(wake_min_duration_min, wake_sensitivity)
    mv_limit = wake_movement_threshold * 1.3

    filtered: list[dict[str, Any]] = []
    for run in runs:
        item = dict(run)
        item["readings"] = list(run.get("readings", []))
        if item["state"] == "awake" and item.get("sock_worn", True):
            dur_min = (item["end_epoch"] - item["start_epoch"]) / 60.0
            hrs = [
                int(r["heart_rate"])
                for r in item["readings"]
                if r.get("heart_rate") is not None
            ]
            mvs = [
                int(r["movement"])
                for r in item["readings"]
                if r.get("movement") is not None
            ]
            avg_hr = (sum(hrs) / len(hrs)) if hrs else None
            max_mv = max(mvs) if mvs else 0

            is_short = dur_min < min_dur
            is_low_arousal = (
                dur_min < (min_dur * 2.0)
                and hr_baseline is not None
                and avg_hr is not None
                and avg_hr < (hr_baseline + hr_delta)
                and max_mv < mv_limit
            )
            if is_short or is_low_arousal:
                item["state"] = "light"
        filtered.append(item)

    return _merge_adjacent_runs(filtered)


def _apply_wake_overrides(
    runs: list[dict[str, Any]],
    wake_overrides: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Apply user phase overrides (wake->sleep and sleep->wake), splitting runs for partial edits."""
    if not runs or not wake_overrides:
        return runs

    # Apply overrides in creation order (by id) so newer refinements win predictably
    ordered = sorted(wake_overrides, key=lambda o: (int(o.get("id", 0)), int(o["start_epoch"])))
    current_runs = [
        {**run, "readings": list(run.get("readings", []))}
        for run in runs
    ]

    for ov in ordered:
        ov_start = int(ov["start_epoch"])
        ov_end = int(ov["end_epoch"])
        if ov_end <= ov_start:
            continue
        target = str(ov.get("target_state") or ov.get("override_state") or "light").strip().lower()
        if target not in {"light", "awake"}:
            target = "light"

        next_runs: list[dict[str, Any]] = []
        for run in current_runs:
            r_start = int(run["start_epoch"])
            r_end = int(run["end_epoch"])
            state = run["state"]

            # No overlap -> keep unchanged
            if r_end <= ov_start or r_start >= ov_end:
                next_runs.append(run)
                continue

            # Only convert matching source states (never overwrite offline gaps)
            can_convert = (
                (target == "light" and state == "awake")
                or (target == "awake" and state in {"deep", "light"})
            )
            if not can_convert:
                next_runs.append(run)
                continue

            clip_start = max(r_start, ov_start)
            clip_end = min(r_end, ov_end)
            if clip_end <= clip_start:
                next_runs.append(run)
                continue

            run_readings = run.get("readings", [])
            if r_start < clip_start:
                left = dict(run)
                left["end_epoch"] = clip_start
                left["readings"] = [r for r in run_readings if int(r["epoch"]) < clip_start]
                next_runs.append(left)

            mid = dict(run)
            mid["start_epoch"] = clip_start
            mid["end_epoch"] = clip_end
            mid["state"] = target
            if target == "light":
                mid["note"] = ""
            mid["readings"] = [
                r for r in run_readings if clip_start <= int(r["epoch"]) < clip_end
            ]
            next_runs.append(mid)

            if r_end > clip_end:
                right = dict(run)
                right["start_epoch"] = clip_end
                right["readings"] = [r for r in run_readings if int(r["epoch"]) >= clip_end]
                next_runs.append(right)

        current_runs = _merge_adjacent_runs(next_runs)

    return current_runs


def _overlay_manual_naps(
    runs: list[dict[str, Any]],
    manual_naps: list[dict[str, Any]],
    window_start_epoch: int,
    window_end_epoch: int,
    now_epoch: int,
) -> list[dict[str, Any]]:
    """Overlay manual naps into the segment timeline, splitting overlapping runs."""
    if not manual_naps:
        return runs

    current_runs = list(runs)
    for nap in manual_naps:
        nap_start = int(nap["start_epoch"])
        raw_end = nap.get("end_epoch")
        nap_end = int(raw_end) if raw_end is not None else min(now_epoch, window_end_epoch)

        clipped_start = max(nap_start, window_start_epoch)
        clipped_end = min(nap_end, window_end_epoch)
        if clipped_end <= clipped_start:
            continue

        next_runs: list[dict[str, Any]] = []
        collected_readings: list[dict[str, Any]] = []
        for run in current_runs:
            r_start = int(run["start_epoch"])
            r_end = int(run["end_epoch"])
            if r_end <= clipped_start or r_start >= clipped_end:
                next_runs.append(run)
                continue

            # Split/trim overlapping run around [clipped_start, clipped_end]
            run_readings = run.get("readings", [])
            if r_start < clipped_start:
                left_readings = [r for r in run_readings if int(r["epoch"]) < clipped_start]
                left_run = dict(run)
                left_run["end_epoch"] = clipped_start
                left_run["readings"] = left_readings
                next_runs.append(left_run)

            mid_readings = [
                r
                for r in run_readings
                if clipped_start <= int(r["epoch"]) < clipped_end
                and r.get("heart_rate") is not None
            ]
            collected_readings.extend(mid_readings)

            if r_end > clipped_end:
                right_readings = [r for r in run_readings if int(r["epoch"]) >= clipped_end]
                right_run = dict(run)
                right_run["start_epoch"] = clipped_end
                right_run["readings"] = right_readings
                next_runs.append(right_run)

        next_runs.append(
            {
                "state": "light",
                "start_epoch": clipped_start,
                "end_epoch": clipped_end,
                "readings": collected_readings,
                "is_manual": True,
                "manual_nap_id": int(nap["id"]),
                "note": str(nap.get("note") or ""),
            }
        )
        next_runs.sort(key=lambda r: (int(r["start_epoch"]), int(r["end_epoch"])))
        current_runs = next_runs

    return current_runs


def _build_segments_with_boundaries(
    readings: list[dict[str, Any]],
    window_start_epoch: int,
    window_end_epoch: int,
    wake_movement_threshold: int,
    now_epoch: int,
    mode: WindowMode = "night",
    target_date: date | None = None,
    wake_min_duration_min: int = 5,
    wake_sensitivity: str = "balanced",
    wake_overrides: list[dict[str, Any]] | None = None,
    manual_naps: list[dict[str, Any]] | None = None,
    custom_boundaries: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Group readings into smoothed segments and resolve dynamic night sleep boundaries."""
    # Step 1: Build raw runs with gap detection (> 5 min -> offline)
    raw_runs: list[dict[str, Any]] = []

    def append_or_extend(state: str, start_ep: int, end_ep: int, items: list[dict[str, Any]]) -> None:
        if end_ep <= start_ep:
            return
        sock_worn = state != "offline"
        if (
            raw_runs
            and raw_runs[-1]["state"] == state
            and bool(raw_runs[-1].get("sock_worn", True)) == sock_worn
            and raw_runs[-1]["end_epoch"] == start_ep
        ):
            raw_runs[-1]["end_epoch"] = end_ep
            raw_runs[-1]["readings"].extend(items)
        else:
            raw_runs.append(
                {
                    "state": state,
                    "start_epoch": start_ep,
                    "end_epoch": end_ep,
                    "readings": list(items),
                    "is_manual": False,
                    "manual_nap_id": None,
                    "note": "",
                    "sock_worn": sock_worn,
                }
            )

    sleep_hrs: list[int] = []
    n = len(readings)
    for i, r in enumerate(readings):
        ep = max(window_start_epoch, int(r["epoch"]))
        if ep >= window_end_epoch:
            break
        state = _classify_reading(r, wake_movement_threshold)
        if state in {"deep", "light"} and r.get("heart_rate") is not None:
            sleep_hrs.append(int(r["heart_rate"]))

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
                and bool(new_runs[-1].get("sock_worn", True))
                == bool(smoothed[i + 1].get("sock_worn", True))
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
                    and bool(new_runs[-1].get("sock_worn", True))
                    == bool(smoothed[i].get("sock_worn", True))
                    and new_runs[-1]["end_epoch"] == smoothed[i]["start_epoch"]
                ):
                    new_runs[-1]["end_epoch"] = smoothed[i]["end_epoch"]
                    new_runs[-1]["readings"].extend(smoothed[i]["readings"])
                else:
                    new_runs.append(smoothed[i])
                i += 1
        smoothed = new_runs

    # Step 3: Smart Wake Filter (HR baseline + duration + movement) on sock-worn awake runs
    hr_baseline = float(statistics.median(sleep_hrs)) if sleep_hrs else None
    smoothed = _apply_smart_wake_filter(
        runs=smoothed,
        hr_baseline=hr_baseline,
        wake_movement_threshold=wake_movement_threshold,
        wake_min_duration_min=wake_min_duration_min,
        wake_sensitivity=wake_sensitivity,
    )

    # Step 4: Convert remaining offline (sock not worn) runs into awake runs with sock_worn=False
    smoothed = _convert_offline_to_no_sock_awake(smoothed)

    # Step 5: User Wake Overrides
    if wake_overrides:
        smoothed = _apply_wake_overrides(smoothed, wake_overrides)

    # Step 6: Manual Naps overlay
    if manual_naps:
        smoothed = _overlay_manual_naps(
            runs=smoothed,
            manual_naps=manual_naps,
            window_start_epoch=window_start_epoch,
            window_end_epoch=window_end_epoch,
            now_epoch=now_epoch,
        )

    ref_date = target_date or datetime.fromtimestamp(window_start_epoch).date()
    cb_map = custom_boundaries or {}

    if not smoothed:
        empty_boundary: dict[str, Any] = {
            "night_date": ref_date.isoformat(),
            "start": None,
            "end": None,
            "start_is_manual": False,
            "end_is_manual": False,
            "auto_start": None,
            "auto_end": None,
            "start_offset_min": None,
            "end_offset_min": None,
            "start_candidates": [],
            "end_candidates": [],
        }
        return [], empty_boundary

    # Step 7: Detect / apply dynamic night sleep boundaries & classify awake runs
    episodes = _merge_sleep_episodes_from_runs(smoothed)
    has_any_sleep = len(episodes) > 0
    night_intervals: list[tuple[int, int]] = []

    if mode == "night":
        nb = _detect_night_sleep_boundaries(
            runs=smoothed,
            night_date=ref_date,
            now_epoch=now_epoch,
            custom_boundary=cb_map.get(ref_date.isoformat()),
        )
        if nb["start_epoch"] is not None:
            n_end = nb["end_epoch"] if nb["end_epoch"] is not None else window_end_epoch
            if n_end > nb["start_epoch"]:
                night_intervals.append((int(nb["start_epoch"]), int(n_end)))

        start_candidates = [
            {
                "iso": datetime.fromtimestamp(s).strftime("%Y-%m-%dT%H:%M:%S"),
                "label": datetime.fromtimestamp(s).strftime("%H:%M"),
                "duration_min": round((e - s) / 60.0, 1),
            }
            for (s, e) in episodes
            if (e - s) >= 60
        ]
        # Candidate morning wake-ups: start of awake runs after night start (or >= 04:00)
        end_candidates: list[dict[str, Any]] = []
        seen_end_iso: set[str] = set()
        for r in smoothed:
            if r.get("state") != "awake":
                continue
            r_s = int(r["start_epoch"])
            r_e = int(r["end_epoch"])
            if (r_e - r_s) < 60:
                continue
            if nb["start_epoch"] is not None and r_s <= int(nb["start_epoch"]):
                continue
            iso = datetime.fromtimestamp(r_s).strftime("%Y-%m-%dT%H:%M:%S")
            if iso not in seen_end_iso:
                seen_end_iso.add(iso)
                end_candidates.append(
                    {
                        "iso": iso,
                        "label": datetime.fromtimestamp(r_s).strftime("%H:%M"),
                        "duration_min": round((r_e - r_s) / 60.0, 1),
                    }
                )

        night_boundary_info: dict[str, Any] = {
            "night_date": nb["night_date"],
            "start": nb["start"],
            "end": nb["end"],
            "start_is_manual": nb["start_is_manual"],
            "end_is_manual": nb["end_is_manual"],
            "auto_start": nb["auto_start"],
            "auto_end": nb["auto_end"],
            "start_offset_min": round((nb["start_epoch"] - window_start_epoch) / 60.0, 2)
            if nb["start_epoch"] is not None
            else None,
            "end_offset_min": round((nb["end_epoch"] - window_start_epoch) / 60.0, 2)
            if nb["end_epoch"] is not None
            else None,
            "start_candidates": start_candidates,
            "end_candidates": end_candidates,
        }
    else:
        prev_date = ref_date - timedelta(days=1)
        prev_nb = _detect_night_sleep_boundaries(
            runs=smoothed,
            night_date=prev_date,
            now_epoch=now_epoch,
            custom_boundary=cb_map.get(prev_date.isoformat()),
        )
        tonight_nb = _detect_night_sleep_boundaries(
            runs=smoothed,
            night_date=ref_date,
            now_epoch=now_epoch,
            custom_boundary=cb_map.get(ref_date.isoformat()),
        )
        if prev_nb["end_epoch"] is not None and int(prev_nb["end_epoch"]) > window_start_epoch:
            night_intervals.append((window_start_epoch, min(window_end_epoch, int(prev_nb["end_epoch"]))))
        if tonight_nb["start_epoch"] is not None and int(tonight_nb["start_epoch"]) < window_end_epoch:
            night_intervals.append((max(window_start_epoch, int(tonight_nb["start_epoch"])), window_end_epoch))

        day_1600 = int(datetime(ref_date.year, ref_date.month, ref_date.day, 16, 0, 0).timestamp())
        day_0400 = int(datetime(ref_date.year, ref_date.month, ref_date.day, 4, 0, 0).timestamp())
        day_1200 = int(datetime(ref_date.year, ref_date.month, ref_date.day, 12, 0, 0).timestamp())

        start_candidates = [
            {
                "iso": datetime.fromtimestamp(s).strftime("%Y-%m-%dT%H:%M:%S"),
                "label": datetime.fromtimestamp(s).strftime("%H:%M"),
                "duration_min": round((e - s) / 60.0, 1),
            }
            for (s, e) in episodes
            if s >= day_1600 and (e - s) >= 60
        ]
        end_candidates = []
        seen_end_iso = set()
        for r in smoothed:
            if r.get("state") != "awake":
                continue
            r_s = int(r["start_epoch"])
            r_e = int(r["end_epoch"])
            if day_0400 <= r_s <= day_1200 and (r_e - r_s) >= 60:
                iso = datetime.fromtimestamp(r_s).strftime("%Y-%m-%dT%H:%M:%S")
                if iso not in seen_end_iso:
                    seen_end_iso.add(iso)
                    end_candidates.append(
                        {
                            "iso": iso,
                            "label": datetime.fromtimestamp(r_s).strftime("%H:%M"),
                            "duration_min": round((r_e - r_s) / 60.0, 1),
                        }
                    )

        night_boundary_info = {
            "night_date": ref_date.isoformat(),
            "morning_night_date": prev_date.isoformat(),
            "evening_night_date": ref_date.isoformat(),
            "start": tonight_nb["start"],
            "end": prev_nb["end"],
            "start_is_manual": tonight_nb["start_is_manual"],
            "end_is_manual": prev_nb["end_is_manual"],
            "auto_start": tonight_nb["auto_start"],
            "auto_end": prev_nb["auto_end"],
            "start_offset_min": round((tonight_nb["start_epoch"] - window_start_epoch) / 60.0, 2)
            if tonight_nb["start_epoch"] is not None
            else None,
            "end_offset_min": round((prev_nb["end_epoch"] - window_start_epoch) / 60.0, 2)
            if prev_nb["end_epoch"] is not None
            else None,
            "start_candidates": start_candidates,
            "end_candidates": end_candidates,
        }

    smoothed = _split_and_classify_awake_runs(
        runs=smoothed,
        night_intervals=night_intervals,
        fallback_fixed=not has_any_sleep,
    )

    # Step 8: Materialize final segment dicts
    segments: list[dict[str, Any]] = []
    for idx, run in enumerate(smoothed, start=1):
        is_manual = bool(run.get("is_manual", False))
        sock_worn = bool(run.get("sock_worn", not is_manual))
        segments.append(
            _compute_run_stats(
                seg_id=idx,
                state=run["state"],
                start_epoch=run["start_epoch"],
                end_epoch=run["end_epoch"],
                readings=run["readings"],
                window_start_epoch=window_start_epoch,
                is_manual=is_manual,
                manual_nap_id=run.get("manual_nap_id"),
                note=str(run.get("note") or ""),
                sock_worn=sock_worn,
                wake_period=run.get("wake_period"),
            )
        )
    return segments, night_boundary_info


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


def compute_sleep_cycle_stats(segments: list[dict[str, Any]]) -> dict[str, Any]:
    """Analyze sock-monitored deep and light sleep phases and transitions."""
    sock_sleep_segs = [
        s
        for s in segments
        if s.get("state") in {"deep", "light"}
        and not s.get("is_manual", False)
        and s.get("sock_worn", True)
    ]

    deep_durations = [
        float(s["duration_min"])
        for s in sock_sleep_segs
        if s["state"] == "deep" and float(s.get("duration_min", 0.0)) >= 2.0
    ]
    light_durations = [
        float(s["duration_min"])
        for s in sock_sleep_segs
        if s["state"] == "light" and float(s.get("duration_min", 0.0)) >= 2.0
    ]

    transitions_count = 0
    for prev, cur in zip(sock_sleep_segs, sock_sleep_segs[1:]):
        if prev["state"] != cur["state"]:
            gap_min = float(cur.get("start_offset_min", 0.0)) - float(prev.get("end_offset_min", 0.0))
            if abs(gap_min) <= 1.0:
                transitions_count += 1

    avg_deep = round(sum(deep_durations) / len(deep_durations), 1) if deep_durations else None
    avg_light = round(sum(light_durations) / len(light_durations), 1) if light_durations else None
    avg_cycle = (
        round(avg_deep + avg_light, 1)
        if (avg_deep is not None and avg_light is not None)
        else None
    )

    return {
        "deep_phases_count": len(deep_durations),
        "light_phases_count": len(light_durations),
        "avg_deep_min": avg_deep,
        "avg_light_min": avg_light,
        "median_deep_min": round(statistics.median(deep_durations), 1) if deep_durations else None,
        "median_light_min": round(statistics.median(light_durations), 1) if light_durations else None,
        "avg_cycle_min": avg_cycle,
        "transitions_count": transitions_count,
    }


def _compute_summary(
    segments: list[dict[str, Any]],
    wake_events: list[dict[str, Any]],
    readings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute overall sleep statistics for the analyzed window."""
    deep_min = sum(s["duration_min"] for s in segments if s["state"] == "deep")
    light_min = sum(s["duration_min"] for s in segments if s["state"] == "light")
    awake_min = sum(s["duration_min"] for s in segments if s["state"] == "awake")
    awake_sock_min = sum(
        s["duration_min"]
        for s in segments
        if s["state"] == "awake" and s.get("sock_worn", True)
    )
    awake_no_sock_min = sum(
        s["duration_min"]
        for s in segments
        if s["state"] == "awake" and not s.get("sock_worn", True)
    )
    night_awake_min = sum(
        s["duration_min"]
        for s in segments
        if s["state"] == "awake" and s.get("wake_period") == "night"
    )
    day_awake_min = sum(
        s["duration_min"]
        for s in segments
        if s["state"] == "awake" and s.get("wake_period") == "day"
    )
    offline_min = sum(s["duration_min"] for s in segments if s["state"] == "offline")
    total_sleep_min = deep_min + light_min

    night_wake_count = sum(1 for w in wake_events if w.get("wake_period") == "night")
    day_wake_count = sum(1 for w in wake_events if w.get("wake_period") == "day")

    # Count contiguous wake phases (so a wake split across night/day or sock/no-sock is 1 phase)
    wake_phase_count = 0
    last_wake_end: float | None = None
    for w in wake_events:
        w_start = float(w.get("start_offset_min", 0.0))
        w_end = float(w.get("end_offset_min", w_start))
        if last_wake_end is None or (w_start - last_wake_end) > 1.0:
            wake_phase_count += 1
        last_wake_end = max(last_wake_end, w_end) if last_wake_end is not None else w_end

    # Count contiguous sleep phases (deep + light, sock or manual, merged when touching)
    sleep_phase_count = 0
    last_sleep_end: float | None = None
    longest_stretch = 0.0
    current_stretch = 0.0
    for s in segments:
        if s["state"] in {"deep", "light"}:
            s_start = float(s.get("start_offset_min", 0.0))
            s_end = float(s.get("end_offset_min", s_start))
            if float(s.get("duration_min", 0.0)) >= 1.0:
                if last_sleep_end is None or (s_start - last_sleep_end) > 1.0:
                    sleep_phase_count += 1
                last_sleep_end = max(last_sleep_end, s_end) if last_sleep_end is not None else s_end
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
        "awake_sock_min": round(awake_sock_min, 1),
        "awake_no_sock_min": round(awake_no_sock_min, 1),
        "night_awake_min": round(night_awake_min, 1),
        "day_awake_min": round(day_awake_min, 1),
        "offline_min": round(offline_min, 1),
        "wake_count": wake_phase_count,
        "night_wake_count": night_wake_count,
        "day_wake_count": day_wake_count,
        "sleep_phase_count": sleep_phase_count,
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
    wake_min_duration_min: int = 5,
    wake_sensitivity: str = "balanced",
    wake_overrides: list[dict[str, Any]] | None = None,
    manual_naps: list[dict[str, Any]] | None = None,
    custom_boundaries: dict[str, dict[str, Any]] | None = None,
    now: datetime | None = None,
    include_timeseries: bool = True,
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
    target_date = date.fromisoformat(win["date"])

    # Filter readings defensively to [start_epoch, end_epoch]
    scoped = [r for r in readings if start_epoch <= int(r["epoch"]) <= end_epoch]

    scoped_overrides = [
        ov
        for ov in (wake_overrides or [])
        if int(ov["end_epoch"]) >= start_epoch and int(ov["start_epoch"]) <= end_epoch
    ]
    scoped_naps = [
        nap
        for nap in (manual_naps or [])
        if (nap.get("end_epoch") is None or int(nap["end_epoch"]) >= start_epoch)
        and int(nap["start_epoch"]) <= end_epoch
    ]

    segments, night_boundary = _build_segments_with_boundaries(
        readings=scoped,
        window_start_epoch=start_epoch,
        window_end_epoch=end_epoch,
        wake_movement_threshold=wake_movement_threshold,
        now_epoch=now_epoch,
        mode=mode,
        target_date=target_date,
        wake_min_duration_min=wake_min_duration_min,
        wake_sensitivity=wake_sensitivity,
        wake_overrides=scoped_overrides,
        manual_naps=scoped_naps,
        custom_boundaries=custom_boundaries,
    )

    wake_events = [
        {
            "id": seg["id"],
            "start": seg["start"],
            "end": seg["end"],
            "duration_min": seg["duration_min"],
            "sock_worn": seg["sock_worn"],
            "wake_period": seg["wake_period"],
            "note": seg["note"],
            "avg_hr": seg["avg_hr"],
            "min_spo2": seg["min_spo2"],
            "max_movement": seg["max_movement"],
            "start_offset_min": seg["start_offset_min"],
            "end_offset_min": seg["end_offset_min"],
        }
        for seg in segments
        if seg["state"] == "awake" and seg["duration_min"] >= 1.0
    ]

    ignored_wakes = [
        {
            "id": int(ov["id"]),
            "start": str(ov["start_iso"]),
            "end": str(ov["end_iso"]),
            "duration_min": round(
                max(0.0, (int(ov["end_epoch"]) - int(ov["start_epoch"])) / 60.0), 1
            ),
            "target_state": str(ov.get("target_state") or "light"),
            "override_state": str(ov.get("target_state") or "light"),
            "reason": str(ov.get("reason") or "false_wake"),
        }
        for ov in scoped_overrides
    ]

    formatted_manual_naps: list[dict[str, Any]] = []
    for nap in scoped_naps:
        nap_start = int(nap["start_epoch"])
        is_active = nap.get("end_epoch") is None
        nap_end = int(nap["end_epoch"]) if not is_active else min(now_epoch, end_epoch)
        clipped_start = max(nap_start, start_epoch)
        clipped_end = min(nap_end, end_epoch)
        if clipped_end <= clipped_start:
            continue
        formatted_manual_naps.append(
            {
                "id": int(nap["id"]),
                "start": str(nap["start_iso"]),
                "end": nap.get("end_iso"),
                "is_active": is_active,
                "duration_min": round(max(0.0, (nap_end - nap_start) / 60.0), 1),
                "start_offset_min": round(max(0.0, (clipped_start - start_epoch) / 60.0), 2),
                "end_offset_min": round(max(0.0, (clipped_end - start_epoch) / 60.0), 2),
                "note": str(nap.get("note") or ""),
            }
        )

    if include_timeseries:
        bucket_sec = 60 if mode == "night" else 120
        timeseries = _build_timeseries(
            readings=scoped,
            window_start_epoch=start_epoch,
            bucket_sec=bucket_sec,
            wake_movement_threshold=wake_movement_threshold,
        )
    else:
        timeseries = []

    summary = _compute_summary(segments=segments, wake_events=wake_events, readings=scoped)
    sleep_cycles = compute_sleep_cycle_stats(segments)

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
        "night_boundary": night_boundary,
        "segments": segments,
        "wake_events": wake_events,
        "ignored_wakes": ignored_wakes,
        "manual_naps": formatted_manual_naps,
        "timeseries": timeseries,
        "summary": summary,
        "sleep_cycles": sleep_cycles,
    }


async def get_window_analysis(
    db_path: Path | str,
    mode: WindowMode = "night",
    date_str: str | None = None,
    night_start_hour: int = 18,
    night_end_hour: int = 9,
    wake_movement_threshold: int = 15,
    wake_min_duration_min: int = 5,
    wake_sensitivity: str = "balanced",
    now: datetime | None = None,
    include_timeseries: bool = True,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch readings, overrides, naps, and custom night boundaries and analyze them."""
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
    target_date = date.fromisoformat(win["date"])
    is_live_window = end_epoch >= (now_epoch - 300)

    # Cache past windows aggressively; live windows use short TTL when using wall clock.
    can_use_cache = use_cache and (now is None or not is_live_window)
    cache_key = (
        mode,
        win["date"],
        night_start_hour,
        night_end_hour,
        wake_movement_threshold,
        wake_min_duration_min,
        wake_sensitivity,
        include_timeseries,
    )
    if can_use_cache:
        cached = get_cached_window(db_path, cache_key)
        if cached is not None:
            return cached

    boundary_dates = (
        [target_date.isoformat()]
        if mode == "night"
        else [(target_date - timedelta(days=1)).isoformat(), target_date.isoformat()]
    )

    readings, wake_overrides, manual_naps, custom_boundaries = await asyncio.gather(
        get_readings_for_analysis(db_path, start_epoch, end_epoch),
        list_wake_overrides(db_path, start_epoch, end_epoch),
        list_manual_naps(db_path, start_epoch, end_epoch),
        get_night_boundaries_for_dates(db_path, boundary_dates),
    )

    result = await asyncio.to_thread(
        analyze_readings,
        readings=readings,
        mode=mode,
        date_str=win["date"],
        night_start_hour=night_start_hour,
        night_end_hour=night_end_hour,
        wake_movement_threshold=wake_movement_threshold,
        wake_min_duration_min=wake_min_duration_min,
        wake_sensitivity=wake_sensitivity,
        wake_overrides=wake_overrides,
        manual_naps=manual_naps,
        custom_boundaries=custom_boundaries,
        now=current,
        include_timeseries=include_timeseries,
    )

    if can_use_cache:
        set_cached_window(db_path, cache_key, result, is_live=is_live_window)
    return result


async def get_available_days(
    db_path: Path | str,
    mode: WindowMode = "night",
    night_start_hour: int = 18,
    night_end_hour: int = 9,
    wake_movement_threshold: int = 15,
    wake_min_duration_min: int = 5,
    wake_sensitivity: str = "balanced",
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return available dates (newest first) with sleep summary metrics."""
    list_cache_key = (
        mode,
        night_start_hour,
        night_end_hour,
        wake_movement_threshold,
        wake_min_duration_min,
        wake_sensitivity,
    )
    if now is None:
        cached_list = get_cached_days_list(db_path, list_cache_key)
        if cached_list is not None:
            return cached_list

    min_ep, max_ep = await get_reading_epoch_bounds(db_path)
    if min_ep is None or max_ep is None:
        return []

    current = now or datetime.now()
    now_epoch = int(current.timestamp())
    min_date = datetime.fromtimestamp(min_ep).date() - timedelta(days=1)
    max_date = datetime.fromtimestamp(max_ep).date()

    # Build the list of candidate windows first
    windows: list[dict[str, Any]] = []
    all_boundary_dates: set[str] = set()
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
        windows.append(win)
        all_boundary_dates.add(d_str)
        if mode == "day24":
            all_boundary_dates.add((cursor_date - timedelta(days=1)).isoformat())
        cursor_date -= timedelta(days=1)

    if not windows:
        return []

    global_start_ep = int(windows[-1]["window_start_dt"].timestamp())
    global_end_ep = int(windows[0]["window_end_dt"].timestamp())

    # Batch-fetch overrides, naps, and custom boundaries in 3 queries instead of 3*N
    all_naps, all_overrides, all_boundaries = await asyncio.gather(
        list_manual_naps(db_path, global_start_ep, global_end_ep),
        list_wake_overrides(db_path, global_start_ep, global_end_ep),
        get_night_boundaries_for_dates(db_path, sorted(all_boundary_dates)),
    )

    results: list[dict[str, Any]] = []
    for win in windows:
        d_str = win["date"]
        start_epoch = int(win["window_start_dt"].timestamp())
        end_epoch = int(win["window_end_dt"].timestamp())
        is_live_window = end_epoch >= (now_epoch - 300)

        day_key = (
            mode,
            d_str,
            night_start_hour,
            night_end_hour,
            wake_movement_threshold,
            wake_min_duration_min,
            wake_sensitivity,
        )
        if now is None or not is_live_window:
            cached_day = get_cached_day_summary(db_path, day_key)
            if cached_day is not None:
                if cached_day.get("_has_data", True):
                    results.append(
                        {
                            "date": cached_day["date"],
                            "label": cached_day["label"],
                            "total_sleep_min": cached_day["total_sleep_min"],
                            "wake_count": cached_day["wake_count"],
                        }
                    )
                continue

        day_naps = [
            nap
            for nap in all_naps
            if (nap.get("end_epoch") is None or int(nap["end_epoch"]) >= start_epoch)
            and int(nap["start_epoch"]) <= end_epoch
        ]
        readings = await get_readings_for_analysis(db_path, start_epoch, end_epoch)

        if readings or day_naps:
            day_overrides = [
                ov
                for ov in all_overrides
                if int(ov["end_epoch"]) >= start_epoch and int(ov["start_epoch"]) <= end_epoch
            ]
            analysis = await asyncio.to_thread(
                analyze_readings,
                readings=readings,
                mode=mode,
                date_str=d_str,
                night_start_hour=night_start_hour,
                night_end_hour=night_end_hour,
                wake_movement_threshold=wake_movement_threshold,
                wake_min_duration_min=wake_min_duration_min,
                wake_sensitivity=wake_sensitivity,
                wake_overrides=day_overrides,
                manual_naps=day_naps,
                custom_boundaries=all_boundaries,
                now=current,
                include_timeseries=False,
            )
            entry = {
                "date": analysis["date"],
                "label": analysis["label"],
                "total_sleep_min": analysis["summary"]["total_sleep_min"],
                "wake_count": analysis["summary"]["wake_count"],
            }
            results.append(entry)
            if now is None or not is_live_window:
                set_cached_day_summary(
                    db_path, day_key, {**entry, "_has_data": True}, is_live=is_live_window
                )
        else:
            if now is None or not is_live_window:
                set_cached_day_summary(
                    db_path, day_key, {"_has_data": False}, is_live=is_live_window
                )

    if now is None:
        set_cached_days_list(db_path, list_cache_key, results)
    return results
