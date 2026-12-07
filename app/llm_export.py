"""Anonymized sleep data export and prompt builder for free LLM analysis (Gemini / Claude)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
from pathlib import Path
from typing import Any

from app.ai_profile import AI_PROFILE_SCHEMA
from app.database import get_ai_profile, get_reading_epoch_bounds, get_settings
from app.prediction import (
    _extract_day_sleep_structure,
    calculate_age_months,
    get_day_predictions,
)
from app.sleep_analysis import get_window_analysis

WEEKDAYS_DE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
MAX_EXPORT_DAYS = 90


def _fmt_hhmm(iso_str: str | None) -> str | None:
    if not iso_str:
        return None
    try:
        return datetime.fromisoformat(iso_str).strftime("%H:%M")
    except ValueError:
        return None


def _fmt_min_hm(minutes: float | int | None) -> str:
    if minutes is None:
        return "--"
    total = max(0, int(round(float(minutes))))
    h, m = divmod(total, 60)
    if h == 0:
        return f"{m}m"
    if m == 0:
        return f"{h}h"
    return f"{h}h {m:02d}m"


def _compute_age_info(birthdate_str: str, ref_date: date) -> dict[str, Any]:
    """Return strictly anonymized age in months & weeks (never the exact birthdate)."""
    cleaned = (birthdate_str or "").strip()
    if not cleaned:
        return {"known": False, "months": None, "weeks": None, "label": "nicht hinterlegt"}
    try:
        bday = date.fromisoformat(cleaned)
    except ValueError:
        return {"known": False, "months": None, "weeks": None, "label": "nicht hinterlegt"}
    days_old = max(0, (ref_date - bday).days)
    weeks = round(days_old / 7.0, 1)
    months = calculate_age_months(cleaned, ref_date)
    return {
        "known": True,
        "months": months,
        "weeks": weeks,
        "label": f"ca. {months} Monate ({int(round(weeks))} Wochen)",
    }


def _build_prompt_markdown(
    anonymized_data: dict[str, Any],
    include_notes: bool,
) -> str:
    """Render a ready-to-paste German analysis prompt for Gemini or Claude."""
    profile = anonymized_data["baby_profile"]
    period = anonymized_data["period"]
    days = anonymized_data["days"]
    pred = anonymized_data.get("current_prediction") or {}

    lines: list[str] = [
        "# Baby-Schlafanalyse (anonymisierte Daten)",
        "",
        "Du bist ein erfahrener, einfühlsamer Schlafcoach für Babys und Datenanalyst. "
        "Analysiere bitte die folgenden **vollständig anonymisierten** Schlafdaten "
        "(ohne Namen oder persönliche Angaben) aus unserem Schlaftracker.",
        "",
        "## Profil & Zeitraum (anonymisiert)",
        f"- **Alter des Babys:** {profile['age_label']}",
        f"- **Analysierter Zeitraum:** {period['from_date']} bis {period['to_date']} "
        f"({period['days_with_data']} Tage mit Daten)",
        f"- **Nacht-Definition für Aufwachen:** 18:00–08:00 Uhr (Tag: 08:00–18:00 Uhr)",
        f"- **Notizen enthalten:** {'Ja' if include_notes else 'Nein (entfernt)'}",
        "- **Hinweis zu Wachphasen ohne Socke:** Zeiten, in denen die Socke nicht angelegt war "
        "und kein manuelles Nickerchen eingetragen wurde, sind als Wachphasen ohne Vitaldaten markiert.",
        "",
        "## Deine Aufgaben",
        "1. **Vorhersagegenauigkeit erhöhen:** Leite aus den tatsächlichen Schlaf- und Wachzeiten "
        "individuelle, optimale **Wachfenster** (morgens, zwischen den Nickerchen, abends), die ideale "
        "Nickerchen-Anzahl/-Dauer sowie die optimale **Bettzeit** ab. Vergleiche dies kurz mit der "
        "aktuellen App-Prognose.",
        "2. **Auffälligkeiten & Entwicklungsschübe erkennen:** Prüfe den Verlauf auf Muster oder "
        "Veränderungen (z. B. gehäuftes nächtliches Aufwachen, verkürzte Nickerchen, verschobene "
        "Einschlafzeiten, Unruhe, auffällige Puls-Trends), die auf einen Entwicklungsschub, "
        "eine Schlafregression, Übermüdung oder Unterforderung hindeuten könnten.",
        "3. **Konkrete Empfehlungen:** Gib 3–5 praxisnahe, sanfte Tipps für die nächsten Tage "
        "(keine medizinische Diagnose, sondern alltagstaugliche Orientierung für Eltern).",
        "4. **Rückimport-JSON für die App (wichtig!):** Beende deine Antwort unbedingt mit "
        "genau einem ```json Codeblock im folgenden Format, damit die App deine berechneten "
        "Wachfenster und Nickerchen-Dauern direkt für künftige Vorhersagen übernehmen kann:",
        "```json",
        "{",
        f'  "schema": "{AI_PROFILE_SCHEMA}",',
        f'  "generated_date": "{anonymized_data["generated_date"]}",',
        '  "nap_count": 3,',
        '  "wake_windows_min": [120, 140, 155, 175],',
        '  "nap_durations_min": [50, 75, 40],',
        '  "bedtime_earliest": "18:30",',
        '  "bedtime_latest": "20:15",',
        '  "summary": "Kurze Zusammenfassung der optimalen Schlafstruktur (1–2 Sätze).",',
        '  "tips": ["Praxistipp 1", "Praxistipp 2", "Praxistipp 3"]',
        "}",
        "```",
        "*(Hinweis zu den Feldern: `wake_windows_min` enthält `nap_count + 1` Werte in Minuten: "
        "Morgen→1. Nickerchen, zwischen den Nickerchen, letztes Nickerchen→Bettzeit. "
        "`nap_durations_min` enthält `nap_count` individuelle Nickerchen-Dauern in Minuten.)*",
        "",
        "## Tagesübersicht",
        "| Datum | Gesamtschlaf | Nachtschlaf | Aufgestanden | Bettzeit | Nickerchen (Dauer) | Wachfenster (Min.) | Nächtl. Aufwachen (18–08 Uhr) | Längste Phase | Ø Puls / Min. SpO₂ |",
        "|---|---:|---:|---:|---:|---|---|---|---:|---:|",
    ]

    for d in days:
        naps_str = (
            ", ".join(
                f"{n['start']}–{n['end']} ({int(round(n['duration_min']))}m"
                + (f", {n['note']}" if include_notes and n.get("note") else "")
                + (", manuell" if n.get("is_manual") else "")
                + ")"
                for n in d["naps"]
            )
            or "–"
        )
        ww_str = ", ".join(str(int(round(w))) for w in d["wake_windows_min"]) or "–"
        night_wakes = d["night_wakes"]
        if night_wakes:
            nw_parts = [
                f"{w['start']}–{w['end']} ({int(round(w['duration_min']))}m"
                + (", ohne Socke" if not w.get("sock_worn", True) else "")
                + ")"
                for w in night_wakes
            ]
            nw_str = f"{len(night_wakes)}×: " + "; ".join(nw_parts)
        else:
            nw_str = "0×"

        vitals_parts = []
        if d.get("avg_hr") is not None:
            vitals_parts.append(f"{int(round(d['avg_hr']))} BPM")
        if d.get("min_spo2") is not None:
            vitals_parts.append(f"{int(round(d['min_spo2']))}%")
        vitals_str = " / ".join(vitals_parts) or "–"

        lines.append(
            f"| {d['date']} ({d['weekday']}) "
            f"| {_fmt_min_hm(d['total_sleep_24h_min'])} "
            f"| {_fmt_min_hm(d['night_sleep_min'])} "
            f"| {d['morning_wake'] or '–'} "
            f"| {d['bedtime'] or '–'} "
            f"| {naps_str} "
            f"| {ww_str} "
            f"| {nw_str} "
            f"| {_fmt_min_hm(d['longest_night_stretch_min'])} "
            f"| {vitals_str} |"
        )

    if pred:
        lines.extend(["", "## Aktuelle App-Prognose (heute)"])
        if pred.get("morning_wake"):
            lines.append(f"- **Aufgewacht:** {pred['morning_wake']} Uhr")
        if pred.get("predicted_naps"):
            pn_str = ", ".join(
                f"{p['start']}–{p['end']} ({int(round(p['duration_min']))} Min.)"
                for p in pred["predicted_naps"]
            )
            lines.append(f"- **Geplante Nickerchen:** {pn_str}")
        if pred.get("predicted_bedtime"):
            lines.append(f"- **Prognostizierte Bettzeit:** ca. {pred['predicted_bedtime']} Uhr")
        lines.append(
            f"- **Basis:** {pred.get('source', 'age_baseline')} "
            f"({pred.get('learned_days', 0)} gelernte Tage)"
        )

    compact_json = json.dumps(anonymized_data, ensure_ascii=False, separators=(",", ":"))
    lines.extend(
        [
            "",
            "## Strukturierte Rohdaten (JSON, anonymisiert)",
            "```json",
            compact_json,
            "```",
        ]
    )
    return "\n".join(lines)


async def build_llm_export(
    db_path: Path | str,
    days: int = 14,
    include_notes: bool = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build an anonymized multi-day sleep export and ready-to-paste LLM prompt."""
    current = now or datetime.now()
    today = current.date()
    settings = await get_settings(db_path)

    night_start_hour = int(settings.get("night_start_hour", 18))
    night_end_hour = int(settings.get("night_end_hour", 9))
    wake_movement_threshold = int(settings.get("wake_movement_threshold", 15))
    wake_min_duration_min = int(settings.get("wake_min_duration_min", 5))
    wake_sensitivity = str(settings.get("wake_sensitivity", "balanced"))

    min_ep, max_ep = await get_reading_epoch_bounds(db_path)
    if days <= 0:
        if min_ep is not None:
            earliest = datetime.fromtimestamp(min_ep).date()
            span = (today - earliest).days + 1
            num_days = max(1, min(MAX_EXPORT_DAYS, span))
        else:
            num_days = 14
    else:
        num_days = max(1, min(MAX_EXPORT_DAYS, int(days)))

    age_info = _compute_age_info(str(settings.get("baby_birthdate", "")), today)

    exported_days: list[dict[str, Any]] = []
    total_naps = 0
    total_night_wakes = 0

    start_date = today - timedelta(days=num_days - 1)
    for offset in range(num_days):
        d = start_date + timedelta(days=offset)
        d_str = d.isoformat()

        day24 = await get_window_analysis(
            db_path=db_path,
            mode="day24",
            date_str=d_str,
            night_start_hour=night_start_hour,
            night_end_hour=night_end_hour,
            wake_movement_threshold=wake_movement_threshold,
            wake_min_duration_min=wake_min_duration_min,
            wake_sensitivity=wake_sensitivity,
            now=current,
            include_timeseries=False,
        )
        night_win = await get_window_analysis(
            db_path=db_path,
            mode="night",
            date_str=d_str,
            night_start_hour=night_start_hour,
            night_end_hour=night_end_hour,
            wake_movement_threshold=wake_movement_threshold,
            wake_min_duration_min=wake_min_duration_min,
            wake_sensitivity=wake_sensitivity,
            now=current,
            include_timeseries=False,
        )

        day_summary = day24["summary"]
        night_summary = night_win["summary"]
        has_data = bool(day24["segments"]) or bool(night_win["segments"])
        if not has_data:
            continue

        struct = await _extract_day_sleep_structure(
            db_path=db_path,
            target_date=d,
            settings=settings,
            now=current,
        )

        morning_wake_dt = struct["morning_wake_dt"] if struct["morning_wake_detected"] else None
        evening_bed_dt = struct["evening_bedtime_dt"]
        naps_raw = struct["daytime_naps"]

        # Compute wake windows in minutes
        wake_windows_min: list[float] = []
        prev_wake = morning_wake_dt
        formatted_naps: list[dict[str, Any]] = []
        for nap in naps_raw:
            if prev_wake is not None:
                ww = round((nap["start_dt"] - prev_wake).total_seconds() / 60.0, 1)
                if 15.0 <= ww <= 600.0:
                    wake_windows_min.append(ww)
            prev_wake = nap["end_dt"]
            nap_item: dict[str, Any] = {
                "start": nap["start_dt"].strftime("%H:%M"),
                "end": nap["end_dt"].strftime("%H:%M"),
                "duration_min": nap["duration_min"],
                "is_manual": bool(nap.get("is_manual", False)),
            }
            if include_notes and nap.get("note"):
                nap_item["note"] = str(nap["note"])
            formatted_naps.append(nap_item)

        if prev_wake is not None and evening_bed_dt is not None:
            bed_ww = round((evening_bed_dt - prev_wake).total_seconds() / 60.0, 1)
            if 15.0 <= bed_ww <= 600.0:
                wake_windows_min.append(bed_ww)

        # Night wakes (18:00-08:00) from the night window
        night_wakes = [
            {
                "start": _fmt_hhmm(w["start"]),
                "end": _fmt_hhmm(w["end"]),
                "duration_min": w["duration_min"],
                "sock_worn": bool(w.get("sock_worn", True)),
            }
            for w in night_win.get("wake_events", [])
            if w.get("wake_period") == "night"
        ]

        day_wakes = [
            {
                "start": _fmt_hhmm(w["start"]),
                "end": _fmt_hhmm(w["end"]),
                "duration_min": w["duration_min"],
                "sock_worn": bool(w.get("sock_worn", True)),
            }
            for w in day24.get("wake_events", [])
            if w.get("wake_period") == "day"
        ]

        total_naps += len(formatted_naps)
        total_night_wakes += len(night_wakes)

        exported_days.append(
            {
                "date": d_str,
                "weekday": WEEKDAYS_DE[d.weekday()],
                "total_sleep_24h_min": day_summary["total_sleep_min"],
                "deep_sleep_24h_min": day_summary["deep_sleep_min"],
                "light_sleep_24h_min": day_summary["light_sleep_min"],
                "night_sleep_min": night_summary["total_sleep_min"],
                "longest_night_stretch_min": night_summary["longest_stretch_min"],
                "morning_wake": morning_wake_dt.strftime("%H:%M") if morning_wake_dt else None,
                "bedtime": evening_bed_dt.strftime("%H:%M") if evening_bed_dt else None,
                "naps": formatted_naps,
                "wake_windows_min": wake_windows_min,
                "night_wakes": night_wakes,
                "day_wakes_count": len(day_wakes),
                "day_awake_min": day_summary.get("day_awake_min", 0.0),
                "awake_no_sock_min": day_summary.get("awake_no_sock_min", 0.0),
                "avg_hr": day_summary["avg_hr"],
                "avg_spo2": day_summary["avg_spo2"],
                "min_spo2": day_summary["min_spo2"],
            }
        )

    # Current day prediction summary (anonymized)
    pred_raw = await get_day_predictions(db_path, date_str=today.isoformat(), now=current)
    current_prediction = {
        "date": pred_raw["date"],
        "morning_wake": _fmt_hhmm(pred_raw.get("morning_wake")),
        "source": pred_raw.get("source"),
        "learned_days": pred_raw.get("learned_days", 0),
        "predicted_naps": [
            {
                "start": _fmt_hhmm(p.get("start")),
                "end": _fmt_hhmm(p.get("end")),
                "duration_min": p.get("duration_min"),
            }
            for p in pred_raw.get("predicted_naps", [])
        ],
        "predicted_bedtime": _fmt_hhmm((pred_raw.get("predicted_bedtime") or {}).get("start")),
    }

    active_ai = await get_ai_profile(db_path)
    anonymized_data: dict[str, Any] = {
        "schema": "owlet-schlafkreis-llm-export-v1",
        "anonymized": True,
        "generated_date": today.isoformat(),
        "baby_profile": {
            "age_months": age_info["months"],
            "age_weeks": age_info["weeks"],
            "age_label": age_info["label"],
        },
        "period": {
            "days_requested": num_days,
            "days_with_data": len(exported_days),
            "from_date": exported_days[0]["date"] if exported_days else start_date.isoformat(),
            "to_date": exported_days[-1]["date"] if exported_days else today.isoformat(),
        },
        "current_prediction": current_prediction,
        "active_ai_profile": (
            {
                "nap_count": active_ai["nap_count"],
                "wake_windows_min": active_ai["wake_windows_min"],
                "nap_durations_min": active_ai["nap_durations_min"],
                "bedtime_earliest": active_ai.get("bedtime_earliest"),
                "bedtime_latest": active_ai.get("bedtime_latest"),
                "imported_at": active_ai.get("imported_at"),
            }
            if active_ai
            else None
        ),
        "days": exported_days,
    }

    prompt_markdown = _build_prompt_markdown(anonymized_data, include_notes=include_notes)

    return {
        "anonymized": True,
        "prompt_markdown": prompt_markdown,
        "anonymized_data": anonymized_data,
        "stats": {
            "days_requested": num_days,
            "days_with_data": len(exported_days),
            "total_naps": total_naps,
            "total_night_wakes": total_night_wakes,
            "prompt_chars": len(prompt_markdown),
            "approx_tokens": max(1, len(prompt_markdown) // 4),
            "include_notes": include_notes,
        },
    }
