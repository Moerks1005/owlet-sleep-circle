"""Background collector for Owlet Dream Sock (Live API via pyowletapi & Demo Mode)."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import DB_PATH
from app.database import (
    generate_vital_sample,
    get_latest_reading,
    get_settings,
    insert_reading,
)

logger = logging.getLogger("owlet.collector")

# Owlet Dream Sock sleep_state codes
OWLET_SLEEP_STATE_MAP: dict[int, str] = {
    1: "awake",
    8: "light",
    15: "deep",
}

ALERT_KEYS: tuple[str, ...] = (
    "high_heart_rate_alert",
    "low_heart_rate_alert",
    "low_oxygen_alert",
    "low_battery_alert",
    "critical_battery_alert",
    "sock_off",
    "lost_power_alert",
    "high_oxygen_alert",
)


def _as_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return int(val) if isinstance(val, bool) else None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def _as_bool_int(val: Any) -> int:
    if isinstance(val, bool):
        return 1 if val else 0
    if isinstance(val, (int, float)):
        return 1 if val != 0 else 0
    if isinstance(val, str):
        return 1 if val.strip().lower() in {"1", "true", "yes", "on"} else 0
    return 0


def _normalize_skin_temp(val: Any) -> float | None:
    if val is None:
        return None
    try:
        temp = float(val)
    except (TypeError, ValueError):
        return None
    if temp <= 0:
        return None
    # Owlet firmware sometimes reports tenths of °C or °F
    if temp > 200:
        temp = temp / 10.0
    if 50.0 < temp < 120.0:
        temp = (temp - 32.0) * 5.0 / 9.0
    return round(temp, 1)


def map_owlet_properties_to_reading(
    props: dict[str, Any],
    wake_movement_threshold: int = 15,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Convert raw pyowletapi Sock properties into a normalized DB reading dict."""
    current = now or datetime.now()

    def _get(*keys: str) -> Any:
        for k in keys:
            if k in props and props[k] is not None:
                v = props[k]
                # Some pyowletapi structures wrap values in {"value": ...}
                if isinstance(v, dict) and "value" in v:
                    return v["value"]
                return v
        return None

    hr = _as_int(_get("heart_rate", "hr"))
    oxygen = _as_int(_get("oxygen_saturation", "oxygen", "ox"))
    movement = _as_int(_get("movement", "mv"))
    battery = _as_int(_get("battery_percentage", "battery", "bat"))
    charging = _as_bool_int(_get("charging", "chg"))
    signal_strength = _as_int(_get("signal_strength", "ble_rssi", "wifi_rssi"))
    skin_temp = _normalize_skin_temp(_get("skin_temperature", "skin_temp", "skt"))
    base_station_on = _as_bool_int(_get("base_station_on", "bso", "base_on"))
    sock_disconnected = _as_bool_int(_get("sock_disconnected", "sock_off", "sck_off"))
    raw_sleep_code = _as_int(_get("sleep_state", "ss"))

    # Determine normalized sleep_state
    if sock_disconnected == 1 or charging == 1:
        sleep_state = "offline"
    elif raw_sleep_code in OWLET_SLEEP_STATE_MAP:
        sleep_state = OWLET_SLEEP_STATE_MAP[raw_sleep_code]
        if sleep_state != "awake" and movement is not None and movement >= wake_movement_threshold:
            sleep_state = "awake"
    elif hr is None and oxygen is None:
        sleep_state = "offline"
    elif movement is not None and movement >= wake_movement_threshold:
        sleep_state = "awake"
    else:
        sleep_state = "light"

    # Extract active alert names
    alerts: list[str] = []
    for key in ALERT_KEYS:
        val = _get(key)
        if _as_bool_int(val) == 1:
            alerts.append(key)

    safe_raw: dict[str, Any] = {}
    for k, v in props.items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            safe_raw[k] = v
        elif isinstance(v, dict) and "value" in v:
            safe_raw[k] = v["value"]

    return {
        "timestamp": current.strftime("%Y-%m-%dT%H:%M:%S"),
        "epoch": int(current.timestamp()),
        "heart_rate": None if sleep_state == "offline" else hr,
        "oxygen": None if sleep_state == "offline" else oxygen,
        "movement": 0 if sleep_state == "offline" else (movement if movement is not None else 0),
        "sleep_state": sleep_state,
        "battery": battery,
        "charging": charging,
        "signal_strength": signal_strength,
        "skin_temp": None if sleep_state == "offline" else skin_temp,
        "base_station_on": base_station_on,
        "sock_disconnected": sock_disconnected,
        "alerts_json": json.dumps(alerts),
        "raw_json": json.dumps(safe_raw),
        "is_demo": 0,
    }


def _extract_device_list(devices_resp: Any) -> list[dict[str, Any]]:
    """Normalize pyowletapi get_devices() return value into a list of device dicts."""
    if isinstance(devices_resp, list):
        return [d for d in devices_resp if isinstance(d, dict)]
    if isinstance(devices_resp, dict):
        resp = devices_resp.get("response")
        if isinstance(resp, list):
            out: list[dict[str, Any]] = []
            for item in resp:
                if isinstance(item, dict):
                    out.append(item.get("device", item))
            return out
    return []


async def test_owlet_connection(region: str, email: str, password: str) -> dict[str, Any]:
    """Validate Owlet credentials by authenticating and discovering devices."""
    if not email or not password:
        return {
            "ok": False,
            "device_name": None,
            "device_count": 0,
            "error": "E-Mail und Passwort sind erforderlich.",
        }

    try:
        from pyowletapi.api import OwletAPI
    except ImportError as exc:
        return {
            "ok": False,
            "device_name": None,
            "device_count": 0,
            "error": f"pyowletapi ist nicht installiert: {exc}",
        }

    api = OwletAPI(region=region, user=email, password=password)
    try:
        await api.authenticate()
        devices_resp = await api.get_devices()
        devices = _extract_device_list(devices_resp)
        device_name = None
        if devices:
            first = devices[0]
            device_name = (
                first.get("product_name")
                or first.get("model")
                or first.get("dsn")
                or "Owlet Dream Sock"
            )
        return {
            "ok": True,
            "device_name": device_name,
            "device_count": len(devices),
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "device_name": None,
            "device_count": 0,
            "error": str(exc),
        }
    finally:
        try:
            await api.close()
        except Exception:
            pass


class OwletCollector:
    """Manages periodic data collection in Demo Mode or Live Owlet API Mode."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._rng = random.Random()

        # Public status fields
        self.mode: str = "demo"
        self.connected: bool = False
        self.last_poll: str | None = None
        self.last_error: str | None = None
        self.device_name: str | None = None

        # Demo continuity state
        self._demo_state: str = "light"
        self._demo_ticks_in_state: int = 0
        self._demo_hr: float | None = None
        self._demo_spo2: float | None = None
        self._demo_temp: float | None = None
        self._demo_battery: float = 88.0

    @property
    def status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "connected": self.connected,
            "last_poll": self.last_poll,
            "last_error": self.last_error,
            "device_name": self.device_name,
        }

    async def start(self) -> None:
        """Start the background collector loop."""
        if self._task and not self._task.done():
            return
        self._stop_event.clear()
        settings = await get_settings(self.db_path)
        self.mode = "demo" if settings.get("demo_mode", True) else "live"
        self._task = asyncio.create_task(self._run_loop(), name="owlet-collector")

    async def stop(self) -> None:
        """Stop the background collector loop gracefully."""
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def restart(self) -> None:
        """Restart the collector so updated settings take effect immediately."""
        await self.stop()
        self.connected = False
        self.last_error = None
        await self.start()

    async def _sleep_or_stop(self, seconds: float) -> bool:
        """Wait for `seconds` or return True immediately if stop was requested."""
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=max(0.5, seconds))
            return True
        except asyncio.TimeoutError:
            return False

    async def _run_loop(self) -> None:
        settings = await get_settings(self.db_path)
        if settings.get("demo_mode", True):
            self.mode = "demo"
            await self._run_demo_loop(settings)
        else:
            self.mode = "live"
            await self._run_live_loop(settings)

    async def _init_demo_state_from_db(self) -> None:
        latest = await get_latest_reading(self.db_path)
        if latest:
            self._demo_state = str(latest.get("sleep_state") or "light")
            if latest.get("heart_rate") is not None:
                self._demo_hr = float(latest["heart_rate"])
            if latest.get("oxygen") is not None:
                self._demo_spo2 = float(latest["oxygen"])
            if latest.get("skin_temp") is not None:
                self._demo_temp = float(latest["skin_temp"])
            if latest.get("battery") is not None:
                self._demo_battery = float(latest["battery"])
        else:
            hour = datetime.now().hour
            self._demo_state = "deep" if (hour >= 20 or hour < 7) else "light"
        self._demo_ticks_in_state = 0

    def _maybe_transition_demo_state(self, poll_interval_sec: int) -> None:
        """Gently evolve demo sleep state over time so live mode feels natural."""
        self._demo_ticks_in_state += 1
        elapsed_min = (self._demo_ticks_in_state * poll_interval_sec) / 60.0
        hour = datetime.now().hour
        is_night = hour >= 19 or hour < 7

        if self._demo_state == "deep" and elapsed_min >= 35:
            if self._rng.random() < 0.08:
                self._demo_state = "light"
                self._demo_ticks_in_state = 0
        elif self._demo_state == "light" and elapsed_min >= 18:
            roll = self._rng.random()
            if is_night and roll < 0.07:
                self._demo_state = "deep"
                self._demo_ticks_in_state = 0
            elif roll < 0.10:
                self._demo_state = "awake"
                self._demo_ticks_in_state = 0
        elif self._demo_state == "awake" and elapsed_min >= 12:
            if self._rng.random() < 0.12:
                self._demo_state = "light" if is_night else "offline"
                self._demo_ticks_in_state = 0
        elif self._demo_state == "offline" and elapsed_min >= 60:
            if is_night and self._rng.random() < 0.15:
                self._demo_state = "awake"
                self._demo_ticks_in_state = 0

    async def _run_demo_loop(self, settings: dict[str, Any]) -> None:
        poll_interval = max(2, int(settings.get("poll_interval_sec", 5)))
        self.device_name = "Owlet Dream Sock (Demo)"
        self.connected = True
        self.last_error = None
        if settings.get("demo_cleared", False):
            self.connected = False
            self.last_error = None
            while not self._stop_event.is_set():
                if await self._sleep_or_stop(30):
                    break
            return

        await self._init_demo_state_from_db()

        while not self._stop_event.is_set():
            try:
                now = datetime.now()
                self._maybe_transition_demo_state(poll_interval)
                sample = generate_vital_sample(
                    state=self._demo_state,
                    rng=self._rng,
                    prev_hr=self._demo_hr,
                    prev_spo2=self._demo_spo2,
                    prev_temp=self._demo_temp,
                    battery=self._demo_battery,
                )
                self._demo_battery = sample.pop("_battery_f")
                if sample["heart_rate"] is not None:
                    self._demo_hr = float(sample["heart_rate"])
                if sample["oxygen"] is not None:
                    self._demo_spo2 = float(sample["oxygen"])
                if sample["skin_temp"] is not None:
                    self._demo_temp = float(sample["skin_temp"])

                sample["timestamp"] = now.strftime("%Y-%m-%dT%H:%M:%S")
                sample["epoch"] = int(now.timestamp())
                await insert_reading(self.db_path, sample)

                self.connected = True
                self.last_poll = sample["timestamp"]
                self.last_error = None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Demo collector error: %s", exc)
                self.last_error = str(exc)

            if await self._sleep_or_stop(poll_interval):
                break

    async def _run_live_loop(self, settings: dict[str, Any]) -> None:
        poll_interval = max(2, int(settings.get("poll_interval_sec", 5)))
        region = str(settings.get("owlet_region", "europe"))
        email = str(settings.get("owlet_email", ""))
        password = str(settings.get("owlet_password", ""))
        wake_threshold = int(settings.get("wake_movement_threshold", 15))

        if not email or not password:
            self.connected = False
            self.last_error = "Owlet Zugangsdaten fehlen. Bitte in den Einstellungen hinterlegen."
            while not self._stop_event.is_set():
                if await self._sleep_or_stop(30):
                    break
            return

        try:
            from pyowletapi.api import OwletAPI
            from pyowletapi.sock import Sock
        except ImportError as exc:
            self.connected = False
            self.last_error = f"pyowletapi ist nicht installiert: {exc}"
            return

        backoff = max(5.0, float(poll_interval))
        api: Any = None
        sock: Any = None

        try:
            while not self._stop_event.is_set():
                try:
                    if api is None or sock is None:
                        if api is not None:
                            try:
                                await api.close()
                            except Exception:
                                pass
                        api = OwletAPI(region=region, user=email, password=password)
                        await api.authenticate()
                        devices_resp = await api.get_devices()
                        devices = _extract_device_list(devices_resp)
                        if not devices:
                            raise RuntimeError("Kein Owlet Dream Sock Gerät im Konto gefunden.")
                        device_data = devices[0]
                        self.device_name = (
                            device_data.get("product_name")
                            or device_data.get("model")
                            or device_data.get("dsn")
                            or "Owlet Dream Sock"
                        )
                        sock = Sock(api, device_data)

                    props_result = await sock.update_properties()
                    props = getattr(sock, "properties", None)
                    if not isinstance(props, dict) or not props:
                        if isinstance(props_result, dict):
                            props = props_result.get("properties", props_result)
                        else:
                            props = {}

                    reading = map_owlet_properties_to_reading(
                        props=props,
                        wake_movement_threshold=wake_threshold,
                    )
                    await insert_reading(self.db_path, reading)

                    self.connected = True
                    self.last_poll = reading["timestamp"]
                    self.last_error = None
                    backoff = max(5.0, float(poll_interval))

                    if await self._sleep_or_stop(poll_interval):
                        break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning("Owlet live poll error (retry in %.0fs): %s", backoff, exc)
                    self.connected = False
                    self.last_error = str(exc)
                    # Force re-authentication on next attempt
                    sock = None
                    if api is not None:
                        try:
                            await api.close()
                        except Exception:
                            pass
                        api = None
                    if await self._sleep_or_stop(backoff):
                        break
                    backoff = min(120.0, backoff * 2.0)
        finally:
            if api is not None:
                try:
                    await api.close()
                except Exception:
                    pass
