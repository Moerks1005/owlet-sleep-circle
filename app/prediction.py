"""Hybrid nap and bedtime prediction engine for Owlet Schlafkreis."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import statistics
from typing import Any

from app.database import get_active_nap, get_settings
from app.sleep_analysis import get_window_analysis

DEFAULT_AGE_MONTHS = 6.0
MIN_NAP_DURATION_MIN = 15.0


def calculate_age_months(birthdate_str: str, ref_date: date) -> float:
    """Compute baby age in months from ISO YYYY-MM-DD birthdate, or default to 6.0."""
    cleaned = (birthdate_str or "").strip()
    if not cleaned:
        return DEFAULT_AGE_MONTHS
    try:
        bday = date.fromisoformat(cleaned)
    except ValueError:
        return DEFAULT_AGE_MONTHS
    days_old = max(0, (ref_date - bday).days)
    return round(days_old / 30.4375, 1)


def age_baseline_schedule(age_months: float) -> tuple[list[int], int]:
    """Return (wake_windows_min, typical_nap_duration_min) for the given age in months."""
    if age_months < 3.0:
        return [60, 75, 75, 90, 90], 60
    if age_months < 5.0:
        return [90, 105, 115, 125], 55
    if age_months < 7.0:
        return [120, 135, 150, 165], 60
    if age_months < 10.0:
        return [150, 180, 195], 70
    if age_months < 15.0:
        return [180, 210, 240], 75
    return [280, 310], 105


def _merge_sleep_episodes(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge contiguous deep/light segments into sleep episodes.

    Preserves manual nap metadata when an episode originates from a manual nap.
    """
    episodes: list[dict[str, Any]] = []
    for seg in segments:
        if seg.get("state") not in {"deep", "light"}:
            continue
        start_dt = datetime.fromisoformat(seg["start"])
        end_dt = datetime.fromisoformat(seg["end"])
        if end_dt <= start_dt:
            continue

        is_manual = bool(seg.get("is_manual", False))
        manual_nap_id = seg.get("manual_nap_id")
        note = str(seg.get("note") or "")

        if (
            episodes
            and not episodes[-1]["is_manual"]
            and not is_manual
            and (start_dt - episodes[-1]["end_dt"]).total_seconds() <= 60
        ):
            episodes[-1]["end_dt"] = end_dt
            episodes[-1]["duration_min"] = round(
                (episodes[-1]["end_dt"] - episodes[-1]["start_dt"]).total_seconds() / 60.0, 1
            )
        else:
            episodes.append(
                {
                    "start_dt": start_dt,
                    "end_dt": end_dt,
                    "duration_min": round((end_dt - start_dt).total_seconds() / 60.0, 1),
                    "is_manual": is_manual,
                    "manual_nap_id": manual_nap_id,
                    "note": note,
                }
            )
    return episodes


async def _extract_day_sleep_structure(
    db_path: Path | str,
    target_date: date,
    settings: dict[str, Any],
    now: datetime,
    active_nap_id: int | None = None,
) -> dict[str, Any]:
    """Extract morning wake-up, daytime naps, and evening bedtime for a calendar date."""
    analysis = await get_window_analysis(
        db_path=db_path,
        mode="day24",
        date_str=target_date.isoformat(),
        night_start_hour=int(settings.get("night_start_hour", 18)),
        night_end_hour=int(settings.get("night_end_hour", 9)),
        wake_movement_threshold=int(settings.get("wake_movement_threshold", 15)),
        wake_min_duration_min=int(settings.get("wake_min_duration_min", 5)),
        wake_sensitivity=str(settings.get("wake_sensitivity", "balanced")),
        now=now,
    )
    episodes = _merge_sleep_episodes(analysis.get("segments", []))
    nb = analysis.get("night_boundary") or {}

    day_0430 = datetime(target_date.year, target_date.month, target_date.day, 4, 30, 0)
    day_0630 = datetime(target_date.year, target_date.month, target_date.day, 6, 30, 0)
    day_0700 = datetime(target_date.year, target_date.month, target_date.day, 7, 0, 0)
    day_1000 = datetime(target_date.year, target_date.month, target_date.day, 10, 0, 0)
    day_1730 = datetime(target_date.year, target_date.month, target_date.day, 17, 30, 0)
    day_1830 = datetime(target_date.year, target_date.month, target_date.day, 18, 30, 0)
    day_2230 = datetime(target_date.year, target_date.month, target_date.day, 22, 30, 0)

    # 1. Detect morning wake-up (prefer user's explicit night_boundary end if set)
    last_night_end: datetime | None = None
    morning_wake_dt: datetime | None = None
    if nb.get("end_is_manual") and nb.get("end"):
        try:
            morning_wake_dt = datetime.fromisoformat(str(nb["end"]))
        except ValueError:
            morning_wake_dt = None

    if morning_wake_dt is None:
        for ep in episodes:
            if ep["is_manual"]:
                continue
            if ep["start_dt"] >= day_1000:
                break
            if ep["start_dt"] < day_0630:
                last_night_end = ep["end_dt"]
                if ep["end_dt"] >= day_0430:
                    morning_wake_dt = ep["end_dt"]
            elif last_night_end is not None:
                gap_min = (ep["start_dt"] - last_night_end).total_seconds() / 60.0
                if gap_min < 60.0 and ep["end_dt"] <= day_1000:
                    last_night_end = ep["end_dt"]
                    if ep["end_dt"] >= day_0430:
                        morning_wake_dt = ep["end_dt"]
                else:
                    break

    morning_wake_detected = morning_wake_dt is not None
    if morning_wake_dt is None:
        morning_wake_dt = day_0700

    # 2. Extract daytime naps (between morning_wake and evening bedtime, >= 15 min)
    nap_search_start = morning_wake_dt if morning_wake_detected else day_0630
    daytime_naps: list[dict[str, Any]] = []
    evening_bedtime_dt: datetime | None = None
    if nb.get("start_is_manual") and nb.get("start"):
        try:
            evening_bedtime_dt = datetime.fromisoformat(str(nb["start"]))
        except ValueError:
            evening_bedtime_dt = None

    nap_upper_cutoff = evening_bedtime_dt if evening_bedtime_dt is not None else day_1830

    for ep in episodes:
        if active_nap_id is not None and ep.get("manual_nap_id") == active_nap_id:
            continue
        if ep["start_dt"] >= day_1730 and ep["start_dt"] <= day_2230 and ep["duration_min"] >= 20.0:
            if evening_bedtime_dt is None and ep["start_dt"] >= day_1830:
                evening_bedtime_dt = ep["start_dt"]
        if (
            ep["start_dt"] >= nap_search_start
            and ep["start_dt"] < nap_upper_cutoff
            and ep["duration_min"] >= MIN_NAP_DURATION_MIN
        ):
            daytime_naps.append(ep)

    return {
        "morning_wake_dt": morning_wake_dt,
        "morning_wake_detected": morning_wake_detected,
        "daytime_naps": daytime_naps,
        "evening_bedtime_dt": evening_bedtime_dt,
    }


def _offset_from(base_dt: datetime, dt: datetime) -> float:
    """Return minutes elapsed from base_dt to dt."""
    return round((dt - base_dt).total_seconds() / 60.0, 1)


async def get_day_predictions(
    db_path: Path | str,
    date_str: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute hybrid nap and bedtime predictions for the requested calendar day."""
    current = now or datetime.now()
    target_date = date.fromisoformat(date_str) if date_str else current.date()
    day_start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0)

    settings = await get_settings(db_path)
    night_start_hour = int(settings.get("night_start_hour", 18))
    night_start_dt = datetime(
        target_date.year, target_date.month, target_date.day, night_start_hour, 0, 0
    )

    baby_age_months = calculate_age_months(str(settings.get("baby_birthdate", "")), target_date)
    baseline_wws, baseline_nap_dur = age_baseline_schedule(baby_age_months)

    # 1. Learn actual wake windows & nap durations from the last 5 days
    learned_ww_by_idx: dict[int, list[float]] = {}
    learned_bed_wws: list[float] = []
    learned_nap_durs: list[float] = []
    learned_days = 0

    for days_ago in range(1, 6):
        hist_date = target_date - timedelta(days=days_ago)
        hist = await _extract_day_sleep_structure(
            db_path=db_path,
            target_date=hist_date,
            settings=settings,
            now=current,
        )
        naps = hist["daytime_naps"]
        if not hist["morning_wake_detected"] or not naps:
            continue

        learned_days += 1
        prev_wake = hist["morning_wake_dt"]
        for idx, nap in enumerate(naps):
            ww = (nap["start_dt"] - prev_wake).total_seconds() / 60.0
            if 30.0 <= ww <= 420.0:
                learned_ww_by_idx.setdefault(idx, []).append(ww)
            dur = float(nap["duration_min"])
            if 15.0 <= dur <= 240.0:
                learned_nap_durs.append(dur)
            prev_wake = nap["end_dt"]

        if hist["evening_bedtime_dt"] is not None:
            bed_ww = (hist["evening_bedtime_dt"] - prev_wake).total_seconds() / 60.0
            if 45.0 <= bed_ww <= 420.0:
                learned_bed_wws.append(bed_ww)

    # Hybrid blending: up to 60% learned weight when 3+ days exist
    if learned_days > 0:
        source = "hybrid"
        weight = min(0.6, 0.2 * learned_days)
    else:
        source = "age_baseline"
        weight = 0.0

    blended_wws: list[int] = []
    for idx, base_ww in enumerate(baseline_wws):
        is_last = idx == len(baseline_wws) - 1
        samples = learned_bed_wws if is_last else learned_ww_by_idx.get(idx, [])
        if samples and weight > 0.0:
            learned_med = float(statistics.median(samples))
            blended = int(round((1.0 - weight) * base_ww + weight * learned_med))
        else:
            blended = int(base_ww)
        blended_wws.append(max(30, blended))

    if learned_nap_durs and weight > 0.0:
        blended_nap_dur = int(
            round((1.0 - weight) * baseline_nap_dur + weight * float(statistics.median(learned_nap_durs)))
        )
    else:
        blended_nap_dur = int(baseline_nap_dur)
    blended_nap_dur = max(25, min(150, blended_nap_dur))

    # 2. Check for currently active manual nap on target_date
    raw_active = await get_active_nap(db_path)
    active_nap: dict[str, Any] | None = None
    active_nap_id: int | None = None
    active_predicted_end_dt: datetime | None = None

    if raw_active is not None:
        active_start_dt = datetime.fromisoformat(str(raw_active["start_iso"]))
        if active_start_dt.date() == target_date:
            active_nap_id = int(raw_active["id"])
            active_predicted_end_dt = max(
                current + timedelta(minutes=5),
                active_start_dt + timedelta(minutes=blended_nap_dur),
            )
            elapsed_min = round(max(0.0, (current - active_start_dt).total_seconds() / 60.0), 1)
            active_nap = {
                "id": active_nap_id,
                "manual_nap_id": active_nap_id,
                "start": active_start_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                "end": active_predicted_end_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                "predicted_end": active_predicted_end_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                "start_offset_min": _offset_from(day_start, active_start_dt),
                "end_offset_min": _offset_from(day_start, active_predicted_end_dt),
                "elapsed_min": elapsed_min,
                "duration_min": round(
                    (active_predicted_end_dt - active_start_dt).total_seconds() / 60.0, 1
                ),
                "status": "active",
                "is_manual": True,
                "note": str(raw_active.get("note") or ""),
            }

    # 3. Extract today's morning wake-up and completed naps
    today_struct = await _extract_day_sleep_structure(
        db_path=db_path,
        target_date=target_date,
        settings=settings,
        now=current,
        active_nap_id=active_nap_id,
    )
    morning_wake_dt: datetime = today_struct["morning_wake_dt"]

    completed_naps: list[dict[str, Any]] = []
    for idx, nap in enumerate(today_struct["daytime_naps"], start=1):
        completed_naps.append(
            {
                "index": idx,
                "label": f"{idx}. Nickerchen",
                "start": nap["start_dt"].strftime("%Y-%m-%dT%H:%M:%S"),
                "end": nap["end_dt"].strftime("%Y-%m-%dT%H:%M:%S"),
                "start_offset_min": _offset_from(day_start, nap["start_dt"]),
                "end_offset_min": _offset_from(day_start, nap["end_dt"]),
                "duration_min": nap["duration_min"],
                "status": "completed",
                "is_manual": bool(nap["is_manual"]),
                "manual_nap_id": nap.get("manual_nap_id"),
                "note": str(nap.get("note") or ""),
                "confidence": 1.0,
            }
        )

    # 4. Project remaining naps for today (stopping before ~17:30)
    if active_predicted_end_dt is not None:
        cursor_wake_dt = active_predicted_end_dt
    elif today_struct["daytime_naps"]:
        cursor_wake_dt = today_struct["daytime_naps"][-1]["end_dt"]
    else:
        cursor_wake_dt = morning_wake_dt

    nap_idx = len(completed_naps) + (1 if active_nap is not None else 0)
    target_nap_count = max(1, len(blended_wws) - 1)
    nap_start_cutoff = datetime(target_date.year, target_date.month, target_date.day, 17, 30, 0)
    nap_end_cap = datetime(target_date.year, target_date.month, target_date.day, 18, 0, 0)

    predicted_naps: list[dict[str, Any]] = []
    while nap_idx < target_nap_count:
        ww_min = blended_wws[min(nap_idx, len(blended_wws) - 2)]
        next_start = cursor_wake_dt + timedelta(minutes=ww_min)

        if (
            target_date == current.date()
            and active_nap is None
            and next_start < current
        ):
            next_start = current + timedelta(minutes=5)

        if next_start >= nap_start_cutoff:
            break

        next_end = min(next_start + timedelta(minutes=blended_nap_dur), nap_end_cap)
        dur_min = round((next_end - next_start).total_seconds() / 60.0, 1)
        if dur_min < MIN_NAP_DURATION_MIN:
            break

        base_conf = 0.85 if source == "hybrid" else 0.70
        confidence = round(max(0.45, base_conf - 0.08 * len(predicted_naps)), 2)

        predicted_naps.append(
            {
                "index": nap_idx + 1,
                "label": f"{nap_idx + 1}. Nickerchen",
                "start": next_start.strftime("%Y-%m-%dT%H:%M:%S"),
                "end": next_end.strftime("%Y-%m-%dT%H:%M:%S"),
                "start_offset_min": _offset_from(day_start, next_start),
                "end_offset_min": _offset_from(day_start, next_end),
                "duration_min": dur_min,
                "status": "predicted",
                "is_manual": False,
                "manual_nap_id": None,
                "note": "",
                "confidence": confidence,
            }
        )
        cursor_wake_dt = next_end
        nap_idx += 1

    # 5. Project bedtime (realistic window: 18:15 – 21:00)
    bed_ww = blended_wws[-1]
    raw_bedtime = cursor_wake_dt + timedelta(minutes=bed_ww)
    min_bedtime = datetime(target_date.year, target_date.month, target_date.day, 18, 15, 0)
    max_bedtime = datetime(target_date.year, target_date.month, target_date.day, 21, 0, 0)
    bedtime_dt = max(min_bedtime, min(max_bedtime, raw_bedtime))

    predicted_bedtime = {
        "start": bedtime_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "start_offset_min": _offset_from(day_start, bedtime_dt),
        "night_offset_min": _offset_from(night_start_dt, bedtime_dt),
        "wake_window_min": round(
            max(0.0, (bedtime_dt - cursor_wake_dt).total_seconds() / 60.0), 1
        ),
        "label": f"Bettzeit (~{bedtime_dt.strftime('%H:%M')})",
    }

    return {
        "date": target_date.isoformat(),
        "baby_age_months": baby_age_months,
        "morning_wake": morning_wake_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": source,
        "learned_days": learned_days,
        "active_nap": active_nap,
        "completed_naps": completed_naps,
        "predicted_naps": predicted_naps,
        "predicted_bedtime": predicted_bedtime,
    }
