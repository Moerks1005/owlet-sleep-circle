"""FastAPI application entrypoint for Owlet Schlafkreis."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from app import __version__
from app.ai_profile import enrich_ai_profile_meta, parse_ai_profile_input
from app.cache import invalidate_cache
from app.config import DB_PATH, STATIC_DIR, VALID_REGIONS, VALID_WAKE_SENSITIVITIES
from app.database import (
    clear_demo_readings,
    create_manual_nap,
    create_wake_override,
    delete_ai_profile,
    delete_manual_nap,
    delete_night_boundary,
    delete_wake_override,
    get_ai_profile,
    get_latest_reading,
    get_night_boundary,
    get_settings,
    get_state_since,
    init_db,
    list_manual_naps,
    list_wake_overrides,
    save_ai_profile,
    save_settings,
    seed_demo_data,
    update_manual_nap,
    upsert_night_boundary,
)
from app.llm_export import build_llm_export
from app.owlet_collector import OwletCollector, test_owlet_connection
from app.prediction import get_day_predictions
from app.sleep_analysis import WindowMode, get_available_days, get_window_analysis


class SettingsUpdateRequest(BaseModel):
    owlet_email: str | None = None
    owlet_password: str | None = None
    owlet_region: str | None = None
    poll_interval_sec: int | None = Field(default=None, ge=2, le=300)
    demo_mode: bool | None = None
    night_start_hour: int | None = Field(default=None, ge=0, le=23)
    night_end_hour: int | None = Field(default=None, ge=0, le=23)
    wake_movement_threshold: int | None = Field(default=None, ge=1, le=100)
    baby_birthdate: str | None = None
    wake_min_duration_min: int | None = Field(default=None, ge=1, le=20)
    wake_sensitivity: str | None = None

    @field_validator("owlet_region")
    @classmethod
    def validate_region(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if cleaned not in VALID_REGIONS:
            raise ValueError(f"owlet_region must be one of {sorted(VALID_REGIONS)}")
        return cleaned

    @field_validator("wake_sensitivity")
    @classmethod
    def validate_wake_sensitivity(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if cleaned not in VALID_WAKE_SENSITIVITIES:
            raise ValueError(
                f"wake_sensitivity must be one of {sorted(VALID_WAKE_SENSITIVITIES)}"
            )
        return cleaned

    @field_validator("baby_birthdate")
    @classmethod
    def validate_baby_birthdate(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if cleaned == "":
            return ""
        try:
            date.fromisoformat(cleaned)
        except ValueError as exc:
            raise ValueError("baby_birthdate must be ISO YYYY-MM-DD or empty") from exc
        return cleaned


class ManualNapCreateRequest(BaseModel):
    start: str
    end: str | None = None
    note: str = ""


class ManualNapUpdateRequest(BaseModel):
    start: str | None = None
    end: str | None = None
    note: str | None = None


class WakeOverrideCreateRequest(BaseModel):
    start: str
    end: str
    reason: str | None = None
    target_state: Literal["light", "awake"] | None = None
    override_state: Literal["light", "awake"] | None = None


class NightBoundaryUpdateRequest(BaseModel):
    start: str | None = None
    end: str | None = None


class AiProfileImportRequest(BaseModel):
    raw_text: str = Field(..., min_length=2)


def _format_nap(row: dict[str, Any]) -> dict[str, Any]:
    """Format a manual_naps DB row for API responses."""
    start_ep = int(row["start_epoch"])
    end_ep = row.get("end_epoch")
    is_active = end_ep is None
    eff_end = int(end_ep) if end_ep is not None else int(datetime.now().timestamp())
    return {
        "id": int(row["id"]),
        "start": str(row["start_iso"]),
        "end": row.get("end_iso"),
        "start_iso": str(row["start_iso"]),
        "end_iso": row.get("end_iso"),
        "is_active": is_active,
        "duration_min": round(max(0.0, (eff_end - start_ep) / 60.0), 1),
        "note": str(row.get("note") or ""),
        "created_at": str(row.get("created_at") or ""),
    }


def _format_wake_override(row: dict[str, Any]) -> dict[str, Any]:
    """Format a wake_overrides DB row for API responses."""
    start_ep = int(row["start_epoch"])
    end_ep = int(row["end_epoch"])
    target = str(row.get("target_state") or "light")
    return {
        "id": int(row["id"]),
        "start": str(row["start_iso"]),
        "end": str(row["end_iso"]),
        "start_iso": str(row["start_iso"]),
        "end_iso": str(row["end_iso"]),
        "duration_min": round(max(0.0, (end_ep - start_ep) / 60.0), 1),
        "target_state": target,
        "override_state": target,
        "reason": str(row.get("reason") or ("missed_wake" if target == "awake" else "false_wake")),
        "created_at": str(row.get("created_at") or ""),
    }


def _public_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Strip sensitive password before returning settings to the frontend."""
    email = str(settings.get("owlet_email", "") or "")
    password = str(settings.get("owlet_password", "") or "")
    return {
        "owlet_email": email,
        "owlet_region": str(settings.get("owlet_region", "europe")),
        "poll_interval_sec": int(settings.get("poll_interval_sec", 5)),
        "demo_mode": bool(settings.get("demo_mode", True)),
        "demo_cleared": bool(settings.get("demo_cleared", False)),
        "night_start_hour": int(settings.get("night_start_hour", 18)),
        "night_end_hour": int(settings.get("night_end_hour", 9)),
        "wake_movement_threshold": int(settings.get("wake_movement_threshold", 15)),
        "baby_birthdate": str(settings.get("baby_birthdate", "") or ""),
        "wake_min_duration_min": int(settings.get("wake_min_duration_min", 5)),
        "wake_sensitivity": str(settings.get("wake_sensitivity", "balanced")),
        "has_credentials": bool(email.strip() and password.strip()),
    }


def create_app(db_path: Path | str | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    resolved_db = Path(db_path) if db_path is not None else DB_PATH
    collector = OwletCollector(db_path=resolved_db)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        await init_db(resolved_db)
        settings = await get_settings(resolved_db)
        if settings.get("demo_mode", True) and not settings.get("demo_cleared", False):
            await seed_demo_data(resolved_db, force=False)
        await collector.start()
        try:
            yield
        finally:
            await collector.stop()

    application = FastAPI(
        title="Owlet Schlafkreis",
        description="Baby sleep circle dashboard and Owlet Dream Sock monitor",
        version=__version__,
        lifespan=lifespan,
    )
    application.state.db_path = resolved_db
    application.state.collector = collector

    # Static assets
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    async def serve_index():
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            return JSONResponse(
                status_code=404,
                content={"detail": "Frontend static/index.html not found."},
            )
        return FileResponse(str(index_file), media_type="text/html")

    @application.get("/manifest.json", include_in_schema=False)
    async def serve_manifest():
        manifest_file = STATIC_DIR / "manifest.json"
        if not manifest_file.exists():
            raise HTTPException(status_code=404, detail="manifest.json not found")
        return FileResponse(str(manifest_file), media_type="application/manifest+json")

    @application.get("/sw.js", include_in_schema=False)
    async def serve_sw():
        sw_file = STATIC_DIR / "sw.js"
        if not sw_file.exists():
            raise HTTPException(status_code=404, detail="sw.js not found")
        return FileResponse(str(sw_file), media_type="application/javascript")

    # ── REST API Endpoints ───────────────────────────────────────────────────

    @application.get("/api/health")
    async def api_health() -> dict[str, Any]:
        settings = await get_settings(resolved_db)
        mode = "demo" if settings.get("demo_mode", True) else "live"
        return {
            "status": "ok",
            "version": __version__,
            "mode": mode,
            "connected": collector.connected,
            "last_poll": collector.last_poll,
            "last_error": collector.last_error,
        }

    @application.get("/api/live")
    async def api_live() -> dict[str, Any]:
        settings = await get_settings(resolved_db)
        demo_mode = bool(settings.get("demo_mode", True))
        latest = await get_latest_reading(resolved_db)

        if not latest:
            return {
                "timestamp": None,
                "state": "offline",
                "state_since": None,
                "state_duration_sec": 0,
                "heart_rate": None,
                "oxygen": None,
                "movement": None,
                "battery": None,
                "charging": False,
                "signal_strength": None,
                "skin_temp": None,
                "base_station_on": False,
                "sock_disconnected": True,
                "alerts": [],
                "demo_mode": demo_mode,
                "connected": collector.connected,
                "last_error": collector.last_error,
            }

        state = str(latest.get("sleep_state") or "offline")
        latest_epoch = int(latest["epoch"])
        state_since, duration_sec = await get_state_since(resolved_db, state, latest_epoch)
        now_epoch = int(datetime.now().timestamp())
        # Add elapsed time since the latest reading if it's recent
        if 0 < (now_epoch - latest_epoch) <= 300:
            duration_sec += now_epoch - latest_epoch

        alerts_raw = latest.get("alerts_json") or "[]"
        try:
            alerts = json.loads(alerts_raw)
            if not isinstance(alerts, list):
                alerts = []
        except json.JSONDecodeError:
            alerts = []

        return {
            "timestamp": latest.get("timestamp"),
            "state": state,
            "state_since": state_since,
            "state_duration_sec": int(duration_sec),
            "heart_rate": latest.get("heart_rate"),
            "oxygen": latest.get("oxygen"),
            "movement": latest.get("movement"),
            "battery": latest.get("battery"),
            "charging": bool(latest.get("charging")),
            "signal_strength": latest.get("signal_strength"),
            "skin_temp": latest.get("skin_temp"),
            "base_station_on": bool(latest.get("base_station_on")),
            "sock_disconnected": bool(latest.get("sock_disconnected")),
            "alerts": alerts,
            "demo_mode": demo_mode,
            "connected": collector.connected,
            "last_error": collector.last_error,
        }

    @application.get("/api/window")
    async def api_window(
        mode: WindowMode = Query(default="night"),
        date_param: str | None = Query(default=None, alias="date"),
    ) -> dict[str, Any]:
        if date_param is not None:
            try:
                date.fromisoformat(date_param)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Ungültiges Datumsformat. Erwartet: YYYY-MM-DD.",
                ) from exc

        settings = await get_settings(resolved_db)
        return await get_window_analysis(
            db_path=resolved_db,
            mode=mode,
            date_str=date_param,
            night_start_hour=int(settings.get("night_start_hour", 18)),
            night_end_hour=int(settings.get("night_end_hour", 9)),
            wake_movement_threshold=int(settings.get("wake_movement_threshold", 15)),
            wake_min_duration_min=int(settings.get("wake_min_duration_min", 5)),
            wake_sensitivity=str(settings.get("wake_sensitivity", "balanced")),
        )

    @application.get("/api/days")
    async def api_days(
        mode: Literal["night", "day24"] = Query(default="night"),
    ) -> list[dict[str, Any]]:
        settings = await get_settings(resolved_db)
        return await get_available_days(
            db_path=resolved_db,
            mode=mode,
            night_start_hour=int(settings.get("night_start_hour", 18)),
            night_end_hour=int(settings.get("night_end_hour", 9)),
            wake_movement_threshold=int(settings.get("wake_movement_threshold", 15)),
            wake_min_duration_min=int(settings.get("wake_min_duration_min", 5)),
            wake_sensitivity=str(settings.get("wake_sensitivity", "balanced")),
        )

    @application.get("/api/predictions")
    async def api_predictions(
        date_param: str | None = Query(default=None, alias="date"),
    ) -> dict[str, Any]:
        if date_param is not None:
            try:
                date.fromisoformat(date_param)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Ungültiges Datumsformat. Erwartet: YYYY-MM-DD.",
                ) from exc
        return await get_day_predictions(resolved_db, date_str=date_param)

    @application.post("/api/predictions/recalculate")
    async def api_recalculate_predictions(
        date_param: str | None = Query(default=None, alias="date"),
    ) -> dict[str, Any]:
        if date_param is not None:
            try:
                date.fromisoformat(date_param)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Ungültiges Datumsformat. Erwartet: YYYY-MM-DD.",
                ) from exc
        invalidate_cache(resolved_db)
        result = await get_day_predictions(resolved_db, date_str=date_param, use_cache=False)
        result["recalculated"] = True
        result["recalculated_at"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        return result

    @application.get("/api/export/llm")
    async def api_export_llm(
        days: int = Query(default=14, ge=0, le=90),
        include_notes: bool = Query(default=True),
    ) -> dict[str, Any]:
        return await build_llm_export(
            db_path=resolved_db,
            days=days,
            include_notes=include_notes,
        )

    @application.get("/api/ai-profile")
    async def api_get_ai_profile() -> dict[str, Any]:
        profile = await get_ai_profile(resolved_db)
        return enrich_ai_profile_meta(profile)

    @application.post("/api/ai-profile/preview")
    async def api_preview_ai_profile(payload: AiProfileImportRequest) -> dict[str, Any]:
        try:
            parsed = parse_ai_profile_input(payload.raw_text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"valid": True, "profile": parsed}

    @application.post("/api/ai-profile")
    async def api_import_ai_profile(payload: AiProfileImportRequest) -> dict[str, Any]:
        try:
            parsed = parse_ai_profile_input(payload.raw_text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        saved = await save_ai_profile(resolved_db, parsed)
        invalidate_cache(resolved_db)
        return enrich_ai_profile_meta(saved)

    @application.delete("/api/ai-profile")
    async def api_delete_ai_profile() -> dict[str, Any]:
        deleted = await delete_ai_profile(resolved_db)
        invalidate_cache(resolved_db)
        return {"status": "ok", "deleted": deleted}

    @application.get("/api/naps")
    async def api_list_naps(
        date_param: str | None = Query(default=None, alias="date"),
    ) -> list[dict[str, Any]]:
        start_ep: int | None = None
        end_ep: int | None = None
        if date_param is not None:
            try:
                d = date.fromisoformat(date_param)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Ungültiges Datumsformat. Erwartet: YYYY-MM-DD.",
                ) from exc
            day_start = datetime(d.year, d.month, d.day, 0, 0, 0)
            day_end = day_start + timedelta(days=1)
            start_ep = int(day_start.timestamp())
            end_ep = int(day_end.timestamp())

        rows = await list_manual_naps(resolved_db, start_epoch=start_ep, end_epoch=end_ep)
        return [_format_nap(r) for r in rows]

    @application.post("/api/naps")
    async def api_create_nap(payload: ManualNapCreateRequest) -> dict[str, Any]:
        try:
            row = await create_manual_nap(
                resolved_db,
                start_iso=payload.start,
                end_iso=payload.end,
                note=payload.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        invalidate_cache(resolved_db)
        return _format_nap(row)

    @application.put("/api/naps/{nap_id}")
    async def api_update_nap(nap_id: int, payload: ManualNapUpdateRequest) -> dict[str, Any]:
        try:
            row = await update_manual_nap(
                resolved_db,
                nap_id=nap_id,
                start_iso=payload.start,
                end_iso=payload.end,
                note=payload.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if row is None:
            raise HTTPException(status_code=404, detail="Nickerchen nicht gefunden.")
        invalidate_cache(resolved_db)
        return _format_nap(row)

    @application.delete("/api/naps/{nap_id}")
    async def api_delete_nap(nap_id: int) -> dict[str, Any]:
        deleted = await delete_manual_nap(resolved_db, nap_id=nap_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Nickerchen nicht gefunden.")
        invalidate_cache(resolved_db)
        return {"status": "ok", "deleted_id": nap_id}

    @application.get("/api/wake-overrides")
    async def api_list_wake_overrides(
        date_param: str | None = Query(default=None, alias="date"),
    ) -> list[dict[str, Any]]:
        start_ep: int | None = None
        end_ep: int | None = None
        if date_param is not None:
            try:
                d = date.fromisoformat(date_param)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Ungültiges Datumsformat. Erwartet: YYYY-MM-DD.",
                ) from exc
            day_start = datetime(d.year, d.month, d.day, 0, 0, 0)
            day_end = day_start + timedelta(days=1)
            start_ep = int(day_start.timestamp())
            end_ep = int(day_end.timestamp())

        rows = await list_wake_overrides(resolved_db, start_epoch=start_ep, end_epoch=end_ep)
        return [_format_wake_override(r) for r in rows]

    @application.post("/api/wake-overrides")
    async def api_create_wake_override(payload: WakeOverrideCreateRequest) -> dict[str, Any]:
        resolved_target = payload.target_state or payload.override_state or "light"
        resolved_reason = payload.reason or (
            "missed_wake" if resolved_target == "awake" else "false_wake"
        )
        try:
            row = await create_wake_override(
                resolved_db,
                start_iso=payload.start,
                end_iso=payload.end,
                reason=resolved_reason,
                target_state=resolved_target,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        invalidate_cache(resolved_db)
        return _format_wake_override(row)

    @application.delete("/api/wake-overrides/{override_id}")
    async def api_delete_wake_override(override_id: int) -> dict[str, Any]:
        deleted = await delete_wake_override(resolved_db, override_id=override_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Eintrag nicht gefunden.")
        invalidate_cache(resolved_db)
        return {"status": "ok", "deleted_id": override_id}

    @application.get("/api/night-boundaries/{night_date}")
    async def api_get_night_boundary(night_date: str) -> dict[str, Any]:
        try:
            date.fromisoformat(night_date)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Ungültiges Datumsformat. Erwartet: YYYY-MM-DD.",
            ) from exc
        row = await get_night_boundary(resolved_db, night_date)
        return {
            "night_date": night_date,
            "start": row["start_iso"] if row else None,
            "end": row["end_iso"] if row else None,
        }

    @application.put("/api/night-boundaries/{night_date}")
    async def api_put_night_boundary(
        night_date: str, payload: NightBoundaryUpdateRequest
    ) -> dict[str, Any]:
        fields = payload.model_fields_set
        try:
            row = await upsert_night_boundary(
                resolved_db,
                night_date=night_date,
                start_iso=payload.start,
                end_iso=payload.end,
                set_start="start" in fields,
                set_end="end" in fields,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        invalidate_cache(resolved_db)
        return {
            "night_date": row["night_date"],
            "start": row["start_iso"],
            "end": row["end_iso"],
        }

    @application.delete("/api/night-boundaries/{night_date}")
    async def api_delete_night_boundary(night_date: str) -> dict[str, Any]:
        try:
            date.fromisoformat(night_date)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Ungültiges Datumsformat. Erwartet: YYYY-MM-DD.",
            ) from exc
        await delete_night_boundary(resolved_db, night_date)
        invalidate_cache(resolved_db)
        return {"status": "ok", "night_date": night_date}

    @application.get("/api/settings")
    async def api_get_settings() -> dict[str, Any]:
        settings = await get_settings(resolved_db)
        return _public_settings(settings)

    @application.post("/api/settings")
    async def api_post_settings(payload: SettingsUpdateRequest) -> dict[str, Any]:
        current = await get_settings(resolved_db)
        updates: dict[str, Any] = {}

        data = payload.model_dump(exclude_unset=True)
        for key, value in data.items():
            if value is None:
                continue
            if key == "owlet_password":
                # Preserve existing password if empty string is sent without changing email
                if value == "" and current.get("owlet_password"):
                    continue
            updates[key] = value

        saved = await save_settings(resolved_db, updates)
        invalidate_cache(resolved_db)

        connection_test: dict[str, Any] | None = None
        if saved.get("demo_mode") is False:
            connection_test = await test_owlet_connection(
                region=str(saved.get("owlet_region", "europe")),
                email=str(saved.get("owlet_email", "")),
                password=str(saved.get("owlet_password", "")),
            )

        await collector.restart()

        response = _public_settings(saved)
        if connection_test is not None:
            response["connection_test"] = connection_test
        return response

    @application.post("/api/demo/reset")
    async def api_demo_reset() -> dict[str, Any]:
        await save_settings(resolved_db, {"demo_cleared": False})
        seeded = await seed_demo_data(resolved_db, force=True)
        invalidate_cache(resolved_db)
        await collector.restart()
        return {
            "status": "ok",
            "seeded_readings": seeded,
        }

    @application.post("/api/demo/clear")
    async def api_demo_clear() -> dict[str, Any]:
        deleted = await clear_demo_readings(resolved_db)
        await save_settings(resolved_db, {"demo_cleared": True})
        invalidate_cache(resolved_db)
        await collector.restart()
        return {
            "status": "ok",
            "cleared": True,
            "deleted_readings": deleted,
        }

    # Serve relative static assets (./styles.css, ./app.js, ./demo-engine.js, ./icon.svg) at root too
    application.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="root_static")

    return application


app = create_app()
