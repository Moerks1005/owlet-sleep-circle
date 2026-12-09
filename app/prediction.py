"""Hybrid & AI-calibrated nap and bedtime prediction engine for Owlet Schlafkreis."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import statistics
from typing import Any

from app.ai_profile import AI_MIN_SIGNIFICANT_DELTA_MIN, enrich_ai_profile_meta
from app.database import get_active_nap, get_ai_profile, get_settings
from app.sleep_analysis import get_window_analysis

DEFAULT_AGE_MONTHS = 6.0
MIN_NAP_DURATION_MIN = 15.0
MIN_AWAKE_CONFIRM_MIN = 10.0  # Minimum continuous awake time after sock-sleep before recalculating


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


def _merge_sleep_episodes(
    segments: list[dict[str, Any]],
    max_gap_sec: float = MIN_AWAKE_CONFIRM_MIN * 60.0,
) -> list[dict[str, Any]]:
    """Merge contiguous deep/light segments into sleep episodes.

    Non-manual sleep segments separated by less than `max_gap_sec` (default 10 min)
    are merged into a single sleep episode so brief arousals do not prematurely split
    a nap or trigger a recalculation. Contiguous or overlapping manual and sock
    segments (gap <= 60s) are also merged into one continuous sleep episode.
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

        should_merge = False
        if episodes:
            gap_sec = (start_dt - episodes[-1]["end_dt"]).total_seconds()
            if not episodes[-1]["is_manual"] and not is_manual:
                should_merge = gap_sec < max_gap_sec
            else:
                # Contiguous or overlapping (e.g. 9:00-10:00 no-sock + 10:00-10:30 sock)
                should_merge = gap_sec <= 60.0

        if should_merge:
            if end_dt > episodes[-1]["end_dt"]:
                episodes[-1]["end_dt"] = end_dt
                episodes[-1]["last_is_manual"] = is_manual
            episodes[-1]["duration_min"] = round(
                (episodes[-1]["end_dt"] - episodes[-1]["start_dt"]).total_seconds() / 60.0, 1
            )
            episodes[-1]["has_sock"] = episodes[-1].get("has_sock", False) or (not is_manual)
            episodes[-1]["is_manual"] = episodes[-1]["is_manual"] or is_manual
            if episodes[-1].get("manual_nap_id") is None and manual_nap_id is not None:
                episodes[-1]["manual_nap_id"] = manual_nap_id
            if not episodes[-1].get("note") and note:
                episodes[-1]["note"] = note
        else:
            episodes.append(
                {
                    "start_dt": start_dt,
                    "end_dt": end_dt,
                    "duration_min": round((end_dt - start_dt).total_seconds() / 60.0, 1),
                    "is_manual": is_manual,
                    "has_sock": not is_manual,
                    "last_is_manual": is_manual,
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
    require_awake_confirm: bool = False,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Extract morning wake-up, daytime naps, and evening bedtime for a calendar date.

    When `require_awake_confirm=True` (used for today's live forecast):
    - Manual naps (already stopped) count immediately without the 10-min wait.
    - Sock-detected naps only count as completed once the baby has stayed awake for
      at least MIN_AWAKE_CONFIRM_MIN (10 min) after waking (or if another sleep
      episode occurred later). While sleeping with the sock or awake < 10 min,
      the episode is returned as `pending_sock_nap` and does not shift predictions yet.
    """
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
        include_timeseries=False,
        use_cache=use_cache,
    )
    segments = analysis.get("segments", [])
    episodes = _merge_sleep_episodes(
        segments,
        max_gap_sec=MIN_AWAKE_CONFIRM_MIN * 60.0,
    )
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
            if ep["is_manual"] and not ep.get("has_sock", False):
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
    candidate_naps: list[dict[str, Any]] = []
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
            candidate_naps.append(ep)

    daytime_naps: list[dict[str, Any]] = []
    pending_sock_nap: dict[str, Any] | None = None

    if require_awake_confirm and target_date == now.date():
        confirm_sec = MIN_AWAKE_CONFIRM_MIN * 60.0
        for idx, ep in enumerate(candidate_naps):
            if ep.get("last_is_manual", ep["is_manual"]):
                # Manual naps take effect immediately upon saving/stopping
                daytime_naps.append(ep)
                continue
            has_later_nap = idx < len(candidate_naps) - 1
            awake_after_sec = (now - ep["end_dt"]).total_seconds()
            if has_later_nap or awake_after_sec >= confirm_sec:
                daytime_naps.append(ep)
            else:
                awake_min = max(0.0, round(awake_after_sec / 60.0, 1))
                pending_sock_nap = {
                    "start": ep["start_dt"].strftime("%Y-%m-%dT%H:%M:%S"),
                    "end": ep["end_dt"].strftime("%Y-%m-%dT%H:%M:%S"),
                    "duration_min": ep["duration_min"],
                    "awake_since_min": awake_min,
                    "confirm_in_min": max(0.0, round(MIN_AWAKE_CONFIRM_MIN - awake_min, 1)),
                }
    else:
        daytime_naps = candidate_naps

    return {
        "morning_wake_dt": morning_wake_dt,
        "morning_wake_detected": morning_wake_detected,
        "daytime_naps": daytime_naps,
        "pending_sock_nap": pending_sock_nap,
        "evening_bedtime_dt": evening_bedtime_dt,
        "segments": segments,
    }


def _offset_from(base_dt: datetime, dt: datetime) -> float:
    """Return minutes elapsed from base_dt to dt."""
    return round((dt - base_dt).total_seconds() / 60.0, 1)


def _parse_hhmm_on_date(target_date: date, hhmm: str, fallback_h: int, fallback_m: int) -> datetime:
    try:
        h_str, m_str = hhmm.strip().split(":")
        return datetime(target_date.year, target_date.month, target_date.day, int(h_str), int(m_str), 0)
    except Exception:
        return datetime(target_date.year, target_date.month, target_date.day, fallback_h, fallback_m, 0)


async def get_day_predictions(
    db_path: Path | str,
    date_str: str | None = None,
    now: datetime | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Compute dynamic hybrid / AI-calibrated nap and bedtime predictions for a calendar day."""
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

    # Check for an imported AI sleep profile
    ai_profile = await get_ai_profile(db_path)
    ai_meta = enrich_ai_profile_meta(ai_profile, now=current)

    # 1. Learn actual wake windows & nap durations (and sleep cycle phases) from the last 5 days
    learned_ww_by_idx: dict[int, list[float]] = {}
    learned_bed_wws: list[float] = []
    learned_nap_durs_by_idx: dict[int, list[float]] = {}
    learned_nap_durs: list[float] = []
    learned_days = 0
    hist_deep_durs: list[float] = []
    hist_light_durs: list[float] = []

    for days_ago in range(1, 6):
        hist_date = target_date - timedelta(days=days_ago)
        hist = await _extract_day_sleep_structure(
            db_path=db_path,
            target_date=hist_date,
            settings=settings,
            now=current,
            require_awake_confirm=False,
            use_cache=use_cache,
        )
        for seg in hist.get("segments", []):
            if (
                seg.get("state") in {"deep", "light"}
                and not seg.get("is_manual", False)
                and seg.get("sock_worn", True)
                and float(seg.get("duration_min", 0.0)) >= 2.0
            ):
                if seg["state"] == "deep":
                    hist_deep_durs.append(float(seg["duration_min"]))
                else:
                    hist_light_durs.append(float(seg["duration_min"]))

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
                learned_nap_durs_by_idx.setdefault(idx, []).append(dur)
            prev_wake = nap["end_dt"]

        if hist["evening_bedtime_dt"] is not None:
            bed_ww = (hist["evening_bedtime_dt"] - prev_wake).total_seconds() / 60.0
            if 45.0 <= bed_ww <= 420.0:
                learned_bed_wws.append(bed_ww)

    # 2. Local-first baseline (recent 5 days are always the primary focus)
    local_weight = min(0.75, 0.25 * learned_days) if learned_days > 0 else 0.0
    local_wws: list[int] = []
    for idx, base_ww in enumerate(baseline_wws):
        is_last = idx == len(baseline_wws) - 1
        samples = learned_bed_wws if is_last else learned_ww_by_idx.get(idx, [])
        if samples and local_weight > 0.0:
            learned_med = float(statistics.median(samples))
            blended = int(round((1.0 - local_weight) * base_ww + local_weight * learned_med))
        else:
            blended = int(base_ww)
        local_wws.append(max(30, blended))

    target_nap_count = max(1, len(local_wws) - 1)
    local_nap_durs: list[int] = []
    for idx in range(target_nap_count):
        idx_samples = learned_nap_durs_by_idx.get(idx) or learned_nap_durs
        if idx_samples and local_weight > 0.0:
            learned_med_dur = float(statistics.median(idx_samples))
            blended_d = int(round((1.0 - local_weight) * baseline_nap_dur + local_weight * learned_med_dur))
        else:
            blended_d = int(baseline_nap_dur)
        local_nap_durs.append(max(20, min(180, blended_d)))

    # 2b. Apply AI profile ONLY for significant deviations (>= 15 min) with automatic 14-day fade-out
    ai_weight = float(ai_meta.get("effective_weight", 0.0)) if ai_profile is not None else 0.0
    ai_applied_adjustments = 0
    blended_wws = list(local_wws)
    blended_nap_durs = list(local_nap_durs)
    bedtime_earliest_str = "18:15"
    bedtime_latest_str = "21:00"

    if ai_profile is not None and ai_weight > 0.0:
        ai_wws = [int(w) for w in ai_profile["wake_windows_min"]]
        ai_durs = [int(d) for d in ai_profile["nap_durations_min"]]

        # Wake windows: only nudge when |AI - local| >= 15 min
        for idx, loc_ww in enumerate(local_wws):
            is_last = idx == len(local_wws) - 1
            ai_ww = ai_wws[-1] if is_last else ai_wws[min(idx, max(0, len(ai_wws) - 2))]
            if abs(ai_ww - loc_ww) >= AI_MIN_SIGNIFICANT_DELTA_MIN:
                nudged = int(round((1.0 - ai_weight) * loc_ww + ai_weight * ai_ww))
                blended_wws[idx] = max(30, nudged)
                ai_applied_adjustments += 1

        # Nap durations: only nudge when |AI - local| >= 15 min
        for idx, loc_dur in enumerate(local_nap_durs):
            ai_dur = ai_durs[min(idx, len(ai_durs) - 1)]
            if abs(ai_dur - loc_dur) >= AI_MIN_SIGNIFICANT_DELTA_MIN:
                nudged_d = int(round((1.0 - ai_weight) * loc_dur + ai_weight * ai_dur))
                blended_nap_durs[idx] = max(20, min(180, nudged_d))
                ai_applied_adjustments += 1

        # Apply AI bedtime window bounds only while AI profile has not faded out
        bedtime_earliest_str = str(ai_profile.get("bedtime_earliest") or "18:15")
        bedtime_latest_str = str(ai_profile.get("bedtime_latest") or "21:00")

    if ai_profile is not None and ai_weight > 0.0 and ai_applied_adjustments > 0:
        source = "ai_hybrid" if learned_days > 0 else "ai_profile"
    elif learned_days > 0:
        source = "hybrid"
    else:
        source = "age_baseline"

    default_nap_dur = blended_nap_durs[0] if blended_nap_durs else int(baseline_nap_dur)

    # 3. Check for currently active manual nap on target_date
    raw_active = await get_active_nap(db_path)
    active_nap: dict[str, Any] | None = None
    active_nap_id: int | None = None
    active_predicted_end_dt: datetime | None = None

    # First extract today's confirmed structure (excluding active manual nap)
    if raw_active is not None:
        active_start_dt_check = datetime.fromisoformat(str(raw_active["start_iso"]))
        if active_start_dt_check.date() == target_date:
            active_nap_id = int(raw_active["id"])

    today_struct = await _extract_day_sleep_structure(
        db_path=db_path,
        target_date=target_date,
        settings=settings,
        now=current,
        active_nap_id=active_nap_id,
        require_awake_confirm=(target_date == current.date()),
        use_cache=use_cache,
    )
    morning_wake_dt: datetime = today_struct["morning_wake_dt"]
    pending_sock_nap: dict[str, Any] | None = today_struct.get("pending_sock_nap")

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

    if active_nap_id is not None and raw_active is not None:
        active_start_dt = datetime.fromisoformat(str(raw_active["start_iso"]))
        active_nap_idx = min(len(completed_naps), len(blended_nap_durs) - 1)
        expected_active_dur = blended_nap_durs[active_nap_idx] if blended_nap_durs else default_nap_dur
        active_predicted_end_dt = max(
            current + timedelta(minutes=5),
            active_start_dt + timedelta(minutes=expected_active_dur),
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

    # 4. Dynamically project remaining naps anchored to the last confirmed wake-up
    if active_predicted_end_dt is not None:
        cursor_wake_dt = active_predicted_end_dt
    elif today_struct["daytime_naps"]:
        cursor_wake_dt = today_struct["daytime_naps"][-1]["end_dt"]
    else:
        cursor_wake_dt = morning_wake_dt

    nap_idx = len(completed_naps) + (1 if active_nap is not None else 0)
    nap_start_cutoff = datetime(target_date.year, target_date.month, target_date.day, 17, 30, 0)
    nap_end_cap = datetime(target_date.year, target_date.month, target_date.day, 18, 0, 0)

    predicted_naps: list[dict[str, Any]] = []
    while nap_idx < target_nap_count:
        ww_min = blended_wws[min(nap_idx, len(blended_wws) - 2)]
        nap_dur_min = blended_nap_durs[min(nap_idx, len(blended_nap_durs) - 1)]
        next_start = cursor_wake_dt + timedelta(minutes=ww_min)

        if next_start >= nap_start_cutoff:
            break

        next_end = min(next_start + timedelta(minutes=nap_dur_min), nap_end_cap)
        dur_min = round((next_end - next_start).total_seconds() / 60.0, 1)
        if dur_min < MIN_NAP_DURATION_MIN:
            break

        is_overdue = bool(
            target_date == current.date()
            and active_nap is None
            and next_start < current
        )
        overdue_min = (
            round((current - next_start).total_seconds() / 60.0, 1) if is_overdue else 0.0
        )

        if source in {"ai_hybrid", "ai_profile"}:
            base_conf = 0.92
        elif source == "hybrid":
            base_conf = 0.85
        else:
            base_conf = 0.70
        confidence = round(max(0.45, base_conf - 0.07 * len(predicted_naps)), 2)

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
                "is_overdue": is_overdue,
                "overdue_min": overdue_min,
                "is_manual": False,
                "manual_nap_id": None,
                "note": "",
                "confidence": confidence,
            }
        )
        cursor_wake_dt = next_end
        nap_idx += 1

    # 5. Project bedtime within realistic window (AI profile window or 18:15 – 21:00)
    bed_ww = blended_wws[-1]
    raw_bedtime = cursor_wake_dt + timedelta(minutes=bed_ww)
    min_bedtime = _parse_hhmm_on_date(target_date, bedtime_earliest_str, 18, 15)
    max_bedtime = _parse_hhmm_on_date(target_date, bedtime_latest_str, 21, 0)
    if max_bedtime <= min_bedtime:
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

    # 6. Sleep cycle analysis (deep & light average durations + next phase transition / wake risk)
    today_segments = today_struct.get("segments", [])
    active_sock_seg: dict[str, Any] | None = None
    if target_date == current.date() and today_segments:
        last_seg = today_segments[-1]
        if (
            last_seg.get("state") in {"deep", "light"}
            and not last_seg.get("is_manual", False)
            and last_seg.get("sock_worn", True)
        ):
            last_end_dt = datetime.fromisoformat(str(last_seg["end"]))
            if (current - last_end_dt).total_seconds() <= 300:
                active_sock_seg = last_seg

    all_deep_durs = list(hist_deep_durs)
    all_light_durs = list(hist_light_durs)
    for seg in today_segments:
        if active_sock_seg is not None and seg is active_sock_seg:
            continue
        if (
            seg.get("state") in {"deep", "light"}
            and not seg.get("is_manual", False)
            and seg.get("sock_worn", True)
            and float(seg.get("duration_min", 0.0)) >= 2.0
        ):
            if seg["state"] == "deep":
                all_deep_durs.append(float(seg["duration_min"]))
            else:
                all_light_durs.append(float(seg["duration_min"]))

    avg_deep_min = round(sum(all_deep_durs) / len(all_deep_durs), 1) if all_deep_durs else None
    avg_light_min = round(sum(all_light_durs) / len(all_light_durs), 1) if all_light_durs else None
    avg_cycle_min = (
        round(avg_deep_min + avg_light_min, 1)
        if (avg_deep_min is not None and avg_light_min is not None)
        else None
    )

    # Fallback durations for live estimation if no historical phases exist yet
    est_deep_dur = avg_deep_min if avg_deep_min is not None else 25.0
    est_light_dur = avg_light_min if avg_light_min is not None else 20.0

    sleep_cycles: dict[str, Any] = {
        "avg_deep_min": avg_deep_min,
        "avg_light_min": avg_light_min,
        "avg_cycle_min": avg_cycle_min,
        "deep_sample_count": len(all_deep_durs),
        "light_sample_count": len(all_light_durs),
        "is_sleeping_with_sock": active_sock_seg is not None,
        "current_phase": None,
        "current_phase_label": None,
        "current_phase_start": None,
        "current_phase_elapsed_min": None,
        "expected_phase_duration_min": None,
        "next_phase": None,
        "next_phase_label": None,
        "next_transition_at": None,
        "next_transition_in_min": None,
        "wake_risk": None,
        "wake_risk_label": None,
        "upcoming_transitions": [],
    }

    if active_sock_seg is not None:
        cur_state = str(active_sock_seg["state"])
        phase_start_dt = datetime.fromisoformat(str(active_sock_seg["start"]))
        elapsed_min = round(max(0.0, (current - phase_start_dt).total_seconds() / 60.0), 1)
        expected_dur = est_deep_dur if cur_state == "deep" else est_light_dur
        next_trans_dt = phase_start_dt + timedelta(minutes=expected_dur)
        remaining_min = round((next_trans_dt - current).total_seconds() / 60.0, 1)
        nxt_state = "light" if cur_state == "deep" else "deep"

        if remaining_min <= 5.0:
            wake_risk = "high"
            wake_risk_label = "Hoch (Phasenwechsel steht an)"
        elif remaining_min <= 10.0 or cur_state == "light":
            wake_risk = "medium"
            wake_risk_label = "Mittel"
        else:
            wake_risk = "low"
            wake_risk_label = "Niedrig (stabiler Tiefschlaf)"

        upcoming_transitions: list[dict[str, Any]] = []
        cursor_dt = max(current, next_trans_dt) if remaining_min < 0 else next_trans_dt
        sim_state = nxt_state
        for step in range(3):
            if step == 0:
                t_dt = next_trans_dt
                from_s = cur_state
                to_s = nxt_state
            else:
                dur = est_deep_dur if sim_state == "deep" else est_light_dur
                t_dt = cursor_dt + timedelta(minutes=dur)
                from_s = sim_state
                to_s = "light" if sim_state == "deep" else "deep"
                cursor_dt = t_dt
                sim_state = to_s
            upcoming_transitions.append(
                {
                    "at": t_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                    "in_min": round((t_dt - current).total_seconds() / 60.0, 1),
                    "from_phase": from_s,
                    "to_phase": to_s,
                    "to_phase_label": "Leichter Schlaf" if to_s == "light" else "Tiefschlaf",
                }
            )

        sleep_cycles.update(
            {
                "current_phase": cur_state,
                "current_phase_label": "Tiefschlaf" if cur_state == "deep" else "Leichter Schlaf",
                "current_phase_start": phase_start_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                "current_phase_elapsed_min": elapsed_min,
                "expected_phase_duration_min": expected_dur,
                "next_phase": nxt_state,
                "next_phase_label": "Leichter Schlaf" if nxt_state == "light" else "Tiefschlaf",
                "next_transition_at": next_trans_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                "next_transition_in_min": remaining_min,
                "wake_risk": wake_risk,
                "wake_risk_label": wake_risk_label,
                "upcoming_transitions": upcoming_transitions,
            }
        )

    return {
        "date": target_date.isoformat(),
        "baby_age_months": baby_age_months,
        "morning_wake": morning_wake_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": source,
        "learned_days": learned_days,
        "blended_wake_windows_min": blended_wws,
        "blended_nap_durations_min": blended_nap_durs,
        "ai_applied_adjustments": ai_applied_adjustments,
        "ai_profile": ai_meta,
        "pending_sock_nap": pending_sock_nap,
        "active_nap": active_nap,
        "completed_naps": completed_naps,
        "predicted_naps": predicted_naps,
        "predicted_bedtime": predicted_bedtime,
        "sleep_cycles": sleep_cycles,
    }
