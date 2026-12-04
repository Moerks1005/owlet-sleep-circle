"""Automated API test suite for Owlet Schlafkreis."""

from __future__ import annotations

import importlib
import sys
from datetime import date, datetime, timedelta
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


# ── v0.2.0 Tests ─────────────────────────────────────────────────────────────


def test_health_reports_version(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("status") == "ok"
    assert data.get("version") == (PROJECT_ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_manual_nap_crud_and_live_timer(client: TestClient) -> None:
    start_iso = (datetime.now() - timedelta(minutes=25)).replace(microsecond=0).isoformat()
    create_resp = client.post("/api/naps", json={"start": start_iso})
    assert create_resp.status_code in (200, 201)
    created = create_resp.json()
    nap_id = created["id"]
    assert nap_id is not None
    assert created.get("end") is None

    # Active nap appears in GET /api/naps
    list_resp = client.get("/api/naps")
    assert list_resp.status_code == 200
    list_payload = list_resp.json()
    naps = list_payload["naps"] if isinstance(list_payload, dict) and "naps" in list_payload else list_payload
    assert any(n["id"] == nap_id for n in naps)

    # Active nap is exposed in GET /api/predictions as active_nap
    pred_resp = client.get("/api/predictions")
    assert pred_resp.status_code == 200
    pred = pred_resp.json()
    assert pred.get("active_nap") is not None
    assert pred["active_nap"]["id"] == nap_id

    # Stop the live nap with end timestamp and note
    end_iso = datetime.now().replace(microsecond=0).isoformat()
    update_resp = client.put(
        f"/api/naps/{nap_id}",
        json={"end": end_iso, "note": "Kinderwagen"},
    )
    assert update_resp.status_code == 200
    updated = update_resp.json()
    assert updated["id"] == nap_id
    assert updated["end"] is not None
    assert updated["note"] == "Kinderwagen"

    # Verify persistence and that active_nap is cleared
    after_list_resp = client.get("/api/naps")
    assert after_list_resp.status_code == 200
    after_payload = after_list_resp.json()
    after_naps = (
        after_payload["naps"]
        if isinstance(after_payload, dict) and "naps" in after_payload
        else after_payload
    )
    matching = [n for n in after_naps if n["id"] == nap_id]
    assert len(matching) == 1
    assert matching[0]["end"] is not None
    assert matching[0]["note"] == "Kinderwagen"

    pred_after = client.get("/api/predictions").json()
    assert pred_after.get("active_nap") is None

    # Delete the manual nap and confirm removal
    del_resp = client.delete(f"/api/naps/{nap_id}")
    assert del_resp.status_code in (200, 204)

    final_payload = client.get("/api/naps").json()
    final_naps = (
        final_payload["naps"]
        if isinstance(final_payload, dict) and "naps" in final_payload
        else final_payload
    )
    assert all(n["id"] != nap_id for n in final_naps)


def test_wake_override_removes_and_restores_wake(client: TestClient) -> None:
    before_resp = client.get("/api/window", params={"mode": "night"})
    assert before_resp.status_code == 200
    before = before_resp.json()
    wake_events_before = before["wake_events"]
    assert len(wake_events_before) > 0

    initial_count = len(wake_events_before)
    target_wake = wake_events_before[0]

    # Ignore the chosen wake event
    create_resp = client.post(
        "/api/wake-overrides",
        json={"start": target_wake["start"], "end": target_wake["end"]},
    )
    assert create_resp.status_code in (200, 201)
    override = create_resp.json()
    override_id = override["id"]
    assert override_id is not None

    # Verify wake count decreased by 1 and ignored_wakes contains the override
    during_resp = client.get("/api/window", params={"mode": "night"})
    assert during_resp.status_code == 200
    during = during_resp.json()
    assert len(during["wake_events"]) == initial_count - 1

    ignored_wakes = during.get("ignored_wakes", [])
    assert isinstance(ignored_wakes, list)
    assert any(item["id"] == override_id for item in ignored_wakes)

    # Restore the wake event by deleting the override
    del_resp = client.delete(f"/api/wake-overrides/{override_id}")
    assert del_resp.status_code in (200, 204)

    after_resp = client.get("/api/window", params={"mode": "night"})
    assert after_resp.status_code == 200
    after = after_resp.json()
    assert len(after["wake_events"]) == initial_count
    assert all(item["id"] != override_id for item in after.get("ignored_wakes", []))


def test_predictions_endpoint_hybrid_schedule(client: TestClient) -> None:
    six_months_ago = (date.today() - timedelta(days=183)).isoformat()
    settings_resp = client.post("/api/settings", json={"baby_birthdate": six_months_ago})
    assert settings_resp.status_code == 200
    assert settings_resp.json().get("baby_birthdate") == six_months_ago

    pred_resp = client.get("/api/predictions")
    assert pred_resp.status_code == 200
    data = pred_resp.json()

    assert data.get("morning_wake") is not None
    assert isinstance(data.get("baby_age_months"), (int, float))
    assert 5.0 <= float(data["baby_age_months"]) <= 7.0

    predicted_naps = data.get("predicted_naps")
    completed_naps = data.get("completed_naps") or []
    assert isinstance(predicted_naps, list)
    assert len(predicted_naps) + len(completed_naps) > 0
    for nap in predicted_naps:
        assert isinstance(nap["start_offset_min"], (int, float))
        assert isinstance(nap["end_offset_min"], (int, float))
        assert nap["end_offset_min"] > nap["start_offset_min"]

    predicted_bedtime = data.get("predicted_bedtime")
    assert isinstance(predicted_bedtime, dict)
    assert isinstance(predicted_bedtime["start_offset_min"], (int, float))
    assert 0 <= predicted_bedtime["start_offset_min"] <= 1440


def test_smart_wake_filter_settings(client: TestClient) -> None:
    for sensitivity, min_duration in (
        ("strict", 5),
        ("balanced", 3),
        ("sensitive", 2),
    ):
        post_resp = client.post(
            "/api/settings",
            json={
                "wake_min_duration_min": min_duration,
                "wake_sensitivity": sensitivity,
            },
        )
        assert post_resp.status_code == 200
        posted = post_resp.json()
        assert posted["wake_min_duration_min"] == min_duration
        assert posted["wake_sensitivity"] == sensitivity

        get_resp = client.get("/api/settings")
        assert get_resp.status_code == 200
        fetched = get_resp.json()
        assert fetched["wake_min_duration_min"] == min_duration
        assert fetched["wake_sensitivity"] == sensitivity


def test_partial_wake_override_splits_wake_phase(client: TestClient) -> None:
    before = client.get("/api/window", params={"mode": "night"}).json()
    long_wakes = [w for w in before["wake_events"] if float(w["duration_min"]) >= 10.0]
    assert len(long_wakes) > 0
    w = long_wakes[0]

    w_start = datetime.fromisoformat(w["start"])
    w_end = datetime.fromisoformat(w["end"])
    orig_dur = float(w["duration_min"])

    partial_end = w_start + timedelta(minutes=5)
    assert partial_end < w_end

    resp = client.post(
        "/api/wake-overrides",
        json={
            "start": w_start.strftime("%Y-%m-%dT%H:%M:%S"),
            "end": partial_end.strftime("%Y-%m-%dT%H:%M:%S"),
            "target_state": "light",
        },
    )
    assert resp.status_code in (200, 201)
    ov_id = resp.json()["id"]
    assert resp.json()["target_state"] == "light"

    during = client.get("/api/window", params={"mode": "night"}).json()
    matching = [
        ev
        for ev in during["wake_events"]
        if ev["end"] == w["end"] and ev["start"] == partial_end.strftime("%Y-%m-%dT%H:%M:%S")
    ]
    assert len(matching) == 1
    assert abs(float(matching[0]["duration_min"]) - (orig_dur - 5.0)) <= 1.0

    assert client.delete(f"/api/wake-overrides/{ov_id}").status_code == 200
    after = client.get("/api/window", params={"mode": "night"}).json()
    assert len(after["wake_events"]) == len(before["wake_events"])


def test_sleep_to_awake_partial_override_and_restore(client: TestClient) -> None:
    before = client.get("/api/window", params={"mode": "night"}).json()
    initial_wake_count = len(before["wake_events"])

    sleep_segs = [
        s
        for s in before["segments"]
        if s["state"] in {"deep", "light"} and float(s["duration_min"]) >= 30.0
    ]
    assert len(sleep_segs) > 0
    seg = sleep_segs[0]

    s_start = datetime.fromisoformat(seg["start"])
    wake_slice_start = s_start + timedelta(minutes=10)
    wake_slice_end = s_start + timedelta(minutes=25)

    resp = client.post(
        "/api/wake-overrides",
        json={
            "start": wake_slice_start.strftime("%Y-%m-%dT%H:%M:%S"),
            "end": wake_slice_end.strftime("%Y-%m-%dT%H:%M:%S"),
            "target_state": "awake",
        },
    )
    assert resp.status_code in (200, 201)
    ov = resp.json()
    assert ov["target_state"] == "awake"
    ov_id = ov["id"]

    during = client.get("/api/window", params={"mode": "night"}).json()
    assert len(during["wake_events"]) == initial_wake_count + 1
    created_wake = [
        ev
        for ev in during["wake_events"]
        if ev["start"] == wake_slice_start.strftime("%Y-%m-%dT%H:%M:%S")
        and ev["end"] == wake_slice_end.strftime("%Y-%m-%dT%H:%M:%S")
    ]
    assert len(created_wake) == 1
    assert abs(float(created_wake[0]["duration_min"]) - 15.0) <= 0.5
    assert any(
        item["id"] == ov_id and item.get("target_state") == "awake"
        for item in during.get("ignored_wakes", [])
    )

    assert client.delete(f"/api/wake-overrides/{ov_id}").status_code == 200
    after = client.get("/api/window", params={"mode": "night"}).json()
    assert len(after["wake_events"]) == initial_wake_count


def test_demo_clear_removes_only_readings_and_preserves_user_data(client: TestClient) -> None:
    client.post("/api/settings", json={"night_start_hour": 19})
    nap_start = (datetime.now() - timedelta(hours=2)).replace(microsecond=0).isoformat()
    nap_end = (datetime.now() - timedelta(hours=1)).replace(microsecond=0).isoformat()
    nap_id = client.post("/api/naps", json={"start": nap_start, "end": nap_end, "note": "Trage"}).json()["id"]

    clear_resp = client.post("/api/demo/clear")
    assert clear_resp.status_code == 200
    assert clear_resp.json().get("cleared") is True

    live = client.get("/api/live").json()
    assert live["heart_rate"] is None
    assert live["state"] == "offline"

    settings = client.get("/api/settings").json()
    assert settings["night_start_hour"] == 19
    assert settings["demo_cleared"] is True
    naps = client.get("/api/naps").json()
    assert any(n["id"] == nap_id for n in naps)

    reset_resp = client.post("/api/demo/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json().get("seeded_readings", 0) > 0
    assert client.get("/api/settings").json()["demo_cleared"] is False
    client.delete(f"/api/naps/{nap_id}")


def test_demo_clear_preserves_real_owlet_readings(client: TestClient) -> None:
    import asyncio
    from app.database import insert_reading

    db_path = client.app.state.db_path
    now = datetime.now().replace(microsecond=0)
    real_reading = {
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S"),
        "epoch": int(now.timestamp()),
        "heart_rate": 119,
        "oxygen": 99,
        "movement": 2,
        "sleep_state": "deep",
        "battery": 88,
        "charging": 0,
        "signal_strength": 92,
        "skin_temp": 36.6,
        "base_station_on": 1,
        "sock_disconnected": 0,
        "alerts_json": "[]",
        "raw_json": '{"heart_rate": 119, "oxygen_saturation": 99}',
        "is_demo": 0,
    }
    asyncio.run(insert_reading(db_path, real_reading))

    clear_resp = client.post("/api/demo/clear")
    assert clear_resp.status_code == 200
    assert clear_resp.json().get("cleared") is True
    assert clear_resp.json().get("deleted_readings", 0) > 0

    # Real Owlet reading must still be present as latest live reading
    live = client.get("/api/live").json()
    assert live["heart_rate"] == 119
    assert live["oxygen"] == 99
    assert live["state"] == "deep"


