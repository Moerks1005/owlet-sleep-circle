"""Parser, validator, and formatter for imported LLM (Gemini / Claude) sleep profiles."""

from __future__ import annotations

from datetime import datetime
import json
import re
from typing import Any

AI_PROFILE_SCHEMA = "owlet-schlafkreis-ai-profile-v1"
AI_PROFILE_STALE_DAYS = 14
AI_DECAY_DAYS = 14
AI_MAX_WEIGHT = 0.40                 # Max 40% AI influence on day 0 -> 60%+ focus always on local days
AI_MIN_SIGNIFICANT_DELTA_MIN = 15.0  # Only apply AI value when |AI - local| >= 15 minutes

_FENCED_BLOCK_RE = re.compile(r"```(?:json|JSON)?\s*([\s\S]*?)```", re.MULTILINE)
_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _try_parse_json_obj(candidate: str) -> dict[str, Any] | None:
    text = candidate.strip()
    if not text:
        return None
    # Tolerate trailing commas before } or ] that LLMs occasionally produce
    cleaned = re.sub(r",\s*([}\]])", r"\1", text)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _extract_balanced_json_objects(text: str) -> list[dict[str, Any]]:
    """Scan free-form text for top-level JSON objects containing braces."""
    objs: list[dict[str, Any]] = []
    depth = 0
    start_idx: int | None = None
    in_string = False
    escape = False

    for i, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            if depth == 0:
                start_idx = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start_idx is not None:
                    obj = _try_parse_json_obj(text[start_idx : i + 1])
                    if obj is not None:
                        objs.append(obj)
                    start_idx = None
    return objs


def _score_candidate(obj: dict[str, Any]) -> int:
    score = 0
    schema = str(obj.get("schema") or "")
    if "ai-profile" in schema:
        score += 10
    if isinstance(obj.get("wake_windows_min"), list):
        score += 5
    if isinstance(obj.get("nap_durations_min"), list) or "typical_nap_duration_min" in obj:
        score += 3
    if "bedtime_earliest" in obj or "bedtime_latest" in obj:
        score += 1
    return score


def _validate_hhmm(val: Any, default_hhmm: str) -> str:
    if val is None or str(val).strip() == "":
        return default_hhmm
    raw = str(val).strip()
    m = _HHMM_RE.match(raw)
    if not m:
        raise ValueError(f"Ungültige Uhrzeit '{raw}' (erwartet HH:MM, z. B. 19:00).")
    return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"


def _hhmm_to_minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def parse_ai_profile_input(raw_text: str) -> dict[str, Any]:
    """Extract and validate an AI sleep profile from raw JSON or a full LLM chat reply."""
    if not raw_text or not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("Bitte füge die Antwort der KI oder den JSON-Block ein.")

    candidates: list[dict[str, Any]] = []

    # 1. Try direct JSON first
    direct = _try_parse_json_obj(raw_text)
    if direct is not None:
        candidates.append(direct)

    # 2. Try fenced ```json ... ``` blocks
    for match in _FENCED_BLOCK_RE.finditer(raw_text):
        obj = _try_parse_json_obj(match.group(1))
        if obj is not None:
            candidates.append(obj)

    # 3. Fallback: scan balanced {...} JSON objects anywhere in the reply
    if not candidates:
        candidates.extend(_extract_balanced_json_objects(raw_text))

    if not candidates:
        raise ValueError(
            "Kein gültiger JSON-Block gefunden. Bitte kopiere den ```json ... ``` Block "
            "oder die vollständige KI-Antwort."
        )

    # Pick the best matching candidate
    candidates.sort(key=_score_candidate, reverse=True)
    raw = candidates[0]

    # Validate wake_windows_min
    ww_raw = raw.get("wake_windows_min")
    if not isinstance(ww_raw, list) or len(ww_raw) < 2 or len(ww_raw) > 7:
        raise ValueError(
            "Feld 'wake_windows_min' muss eine Liste mit 2 bis 7 Wachfenstern (in Minuten) sein."
        )

    wake_windows_min: list[int] = []
    for item in ww_raw:
        try:
            val = int(round(float(item)))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Ungültiges Wachfenster '{item}' (Zahl in Minuten erwartet).") from exc
        if val < 30 or val > 480:
            raise ValueError(
                f"Wachfenster {val} Min. liegt außerhalb des plausiblen Bereichs (30–480 Min.)."
            )
        wake_windows_min.append(val)

    nap_count = len(wake_windows_min) - 1
    if raw.get("nap_count") is not None:
        try:
            declared_naps = int(round(float(raw["nap_count"])))
            if 1 <= declared_naps <= 6:
                nap_count = declared_naps
        except (TypeError, ValueError):
            pass

    # Ensure wake_windows_min length aligns with nap_count + 1
    if len(wake_windows_min) != nap_count + 1:
        nap_count = len(wake_windows_min) - 1

    # Validate nap_durations_min (accept list or single fallback number)
    dur_raw = raw.get("nap_durations_min")
    nap_durations_min: list[int] = []
    if isinstance(dur_raw, list) and len(dur_raw) > 0:
        for item in dur_raw:
            try:
                val = int(round(float(item)))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Ungültige Nickerchen-Dauer '{item}' (Zahl in Minuten erwartet)."
                ) from exc
            if val < 15 or val > 240:
                raise ValueError(
                    f"Nickerchen-Dauer {val} Min. liegt außerhalb des plausiblen Bereichs (15–240 Min.)."
                )
            nap_durations_min.append(val)
    elif raw.get("typical_nap_duration_min") is not None:
        try:
            single_dur = int(round(float(raw["typical_nap_duration_min"])))
        except (TypeError, ValueError) as exc:
            raise ValueError("Ungültige 'typical_nap_duration_min'.") from exc
        if single_dur < 15 or single_dur > 240:
            raise ValueError("Nickerchen-Dauer muss zwischen 15 und 240 Min. liegen.")
        nap_durations_min = [single_dur] * nap_count
    else:
        raise ValueError(
            "Feld 'nap_durations_min' fehlt (Liste mit typischen Nickerchen-Dauern in Minuten)."
        )

    # Normalize nap_durations_min length to match nap_count
    while len(nap_durations_min) < nap_count:
        nap_durations_min.append(nap_durations_min[-1])
    nap_durations_min = nap_durations_min[:nap_count]

    bedtime_earliest = _validate_hhmm(raw.get("bedtime_earliest"), "18:15")
    bedtime_latest = _validate_hhmm(raw.get("bedtime_latest"), "21:00")
    if _hhmm_to_minutes(bedtime_latest) <= _hhmm_to_minutes(bedtime_earliest):
        raise ValueError("bedtime_latest muss nach bedtime_earliest liegen.")

    summary = str(raw.get("summary") or "").strip()[:500]
    raw_tips = raw.get("tips")
    tips: list[str] = []
    if isinstance(raw_tips, list):
        for t in raw_tips[:8]:
            cleaned_tip = str(t or "").strip()
            if cleaned_tip:
                tips.append(cleaned_tip[:220])

    generated_date = str(raw.get("generated_date") or "").strip()[:20]

    return {
        "schema": AI_PROFILE_SCHEMA,
        "generated_date": generated_date,
        "nap_count": nap_count,
        "wake_windows_min": wake_windows_min,
        "nap_durations_min": nap_durations_min,
        "bedtime_earliest": bedtime_earliest,
        "bedtime_latest": bedtime_latest,
        "summary": summary,
        "tips": tips,
    }


def enrich_ai_profile_meta(
    profile: dict[str, Any] | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Attach active/age_days/decay/is_stale status metadata for API & UI responses."""
    if not profile:
        return {"active": False, "profile": None}

    current = now or datetime.now()
    imported_at_str = str(profile.get("imported_at") or "")
    age_days = 0
    if imported_at_str:
        try:
            imp_dt = datetime.fromisoformat(imported_at_str)
            age_days = max(0, (current.date() - imp_dt.date()).days)
        except ValueError:
            age_days = 0

    decay_factor = max(0.0, 1.0 - (age_days / float(AI_DECAY_DAYS)))
    effective_weight = round(AI_MAX_WEIGHT * decay_factor, 4)
    effective_weight_pct = int(round(effective_weight * 100))
    is_faded_out = effective_weight <= 0.0
    is_stale = age_days >= AI_PROFILE_STALE_DAYS

    return {
        "active": True,
        "imported_at": imported_at_str,
        "age_days": age_days,
        "decay_days": AI_DECAY_DAYS,
        "decay_factor": round(decay_factor, 4),
        "effective_weight": effective_weight,
        "effective_weight_pct": effective_weight_pct,
        "min_delta_min": int(AI_MIN_SIGNIFICANT_DELTA_MIN),
        "is_faded_out": is_faded_out,
        "is_stale": is_stale,
        "stale_after_days": AI_PROFILE_STALE_DAYS,
        "profile": {
            "schema": profile.get("schema", AI_PROFILE_SCHEMA),
            "generated_date": profile.get("generated_date", ""),
            "nap_count": profile["nap_count"],
            "wake_windows_min": list(profile["wake_windows_min"]),
            "nap_durations_min": list(profile["nap_durations_min"]),
            "bedtime_earliest": profile.get("bedtime_earliest", "18:15"),
            "bedtime_latest": profile.get("bedtime_latest", "21:00"),
            "summary": profile.get("summary", ""),
            "tips": list(profile.get("tips") or []),
            "imported_at": imported_at_str,
            "age_days": age_days,
            "effective_weight_pct": effective_weight_pct,
            "is_faded_out": is_faded_out,
            "is_stale": is_stale,
        },
    }
