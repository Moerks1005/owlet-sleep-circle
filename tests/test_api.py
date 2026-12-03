"""Automated API test suite for Owlet Schlafkreis."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

# Ensure project root is importable regardless of where pytest is invoked from.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Provide a TestClient backed by an isolated temporary SQLite database."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OWLET_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OWLET_DB_PATH", raising=False)

    # Reload app modules if already imported so DATA_DIR/DB_PATH is picked up cleanly.
    if "app.config" in sys.modules:
        importlib.reload(sys.modules["app.config"])
    for mod_name in sorted(m for m in list(sys.modules) if m.startswith("app.") and m not in {"app.config", "app.main"}):
        importlib.reload(sys.modules[mod_name])
    if "app.main" in sys.modules:
        importlib.reload(sys.modules["app.main"])

    main_mod = importlib.import_module("app.main")
    app = main_mod.app

    with TestClient(app) as test_client:
        yield test_client


def test_health(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("status") == "ok"


def test_live_vitals_and_sleep_state(client: TestClient) -> None:
    resp = client.get("/api/live")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, dict)

    # Sleep state must be present and non-empty.
    sleep_state = data.get("sleep_state") or data.get("state")
    assert isinstance(sleep_state, str) and len(sleep_state) > 0

    # Vitals fields should be present (heart rate & oxygen saturation).
    has_hr = any(k in data for k in ("heart_rate", "hr", "bpm"))
    has_spo2 = any(k in data for k in ("oxygen_saturation", "oxygen", "spo2"))
    assert has_hr, f"Expected heart rate field in /api/live response: {data}"
    assert has_spo2, f"Expected oxygen field in /api/live response: {data}"

    for key in ("heart_rate", "hr", "bpm"):
        if key in data and data[key] is not None:
            assert 40 <= data[key] <= 240
    for key in ("oxygen_saturation", "oxygen", "spo2"):
        if key in data and data[key] is not None:
            assert 50 <= data[key] <= 100


def test_window_night(client: TestClient) -> None:
    resp = client.get("/api/window", params={"mode": "night"})
    assert resp.status_code == 200
    data = resp.json()

    assert data["window_hours"] == 15
    assert data["night_start_hour"] == 18
    assert data["night_end_hour"] == 9

    assert isinstance(data["segments"], list)
    assert len(data["segments"]) > 0

    assert isinstance(data["wake_events"], list)
    assert len(data["wake_events"]) > 0

    assert isinstance(data["timeseries"], list)
    assert len(data["timeseries"]) > 0

    assert isinstance(data["summary"], dict)
    assert len(data["summary"]) > 0


def test_window_day24(client: TestClient) -> None:
    resp = client.get("/api/window", params={"mode": "day24"})
    assert resp.status_code == 200
    data = resp.json()

    assert data["window_hours"] == 24

    assert isinstance(data["segments"], list)
    assert len(data["segments"]) > 0

    assert isinstance(data["summary"], dict)
    assert len(data["summary"]) > 0


def test_days_returns_available_dates(client: TestClient) -> None:
    resp = client.get("/api/days")
    assert resp.status_code == 200
    data = resp.json()

    days = data["days"] if isinstance(data, dict) and "days" in data else data
    assert isinstance(days, list)
    assert len(days) > 0


def test_settings_get_and_persist(client: TestClient) -> None:
    initial_resp = client.get("/api/settings")
    assert initial_resp.status_code == 200
    initial = initial_resp.json()
    assert isinstance(initial, dict)

    payload = {
        "poll_interval_sec": 30,
        "night_start_hour": 19,
        "night_end_hour": 8,
    }
    post_resp = client.post("/api/settings", json=payload)
    assert post_resp.status_code == 200

    after_resp = client.get("/api/settings")
    assert after_resp.status_code == 200
    after = after_resp.json()

    assert after["poll_interval_sec"] == 30
    assert after["night_start_hour"] == 19
    assert after["night_end_hour"] == 8


def test_index_serves_html_with_schlafkreis(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    assert "Schlafkreis" in resp.text
