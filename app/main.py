"""FastAPI application entrypoint for Owlet Schlafkreis."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from app import __version__
from app.config import DB_PATH, STATIC_DIR, VALID_REGIONS
from app.database import (
    get_latest_reading,
    get_settings,
    get_state_since,
    init_db,
    save_settings,
    seed_demo_data,
)
from app.owlet_collector import OwletCollector, test_owlet_connection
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

    @field_validator("owlet_region")
    @classmethod
    def validate_region(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if cleaned not in VALID_REGIONS:
            raise ValueError(f"owlet_region must be one of {sorted(VALID_REGIONS)}")
        return cleaned


def _public_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Strip sensitive password before returning settings to the frontend."""
    email = str(settings.get("owlet_email", "") or "")
    password = str(settings.get("owlet_password", "") or "")
    return {
        "owlet_email": email,
        "owlet_region": str(settings.get("owlet_region", "europe")),
        "poll_interval_sec": int(settings.get("poll_interval_sec", 5)),
        "demo_mode": bool(settings.get("demo_mode", True)),
        "night_start_hour": int(settings.get("night_start_hour", 18)),
        "night_end_hour": int(settings.get("night_end_hour", 9)),
        "wake_movement_threshold": int(settings.get("wake_movement_threshold", 15)),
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
        if settings.get("demo_mode", True):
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
        )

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
        seeded = await seed_demo_data(resolved_db, force=True)
        await collector.restart()
        return {
            "status": "ok",
            "seeded_readings": seeded,
        }

    # Serve relative static assets (./styles.css, ./app.js, ./demo-engine.js, ./icon.svg) at root too
    application.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="root_static")

    return application


app = create_app()
