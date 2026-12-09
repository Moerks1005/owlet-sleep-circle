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


def test_sock_off_converted_to_awake_with_night_day_split() -> None:
    from app.sleep_analysis import NO_SOCK_WAKE_NOTE, analyze_readings

    target = date(2026, 6, 15)
    # Build readings from 07:30 to 09:00 with sock disconnected (offline) -> crosses 08:00 boundary!
    readings = []
    start_dt = datetime(target.year, target.month, target.day, 7, 30, 0)
    for minute in range(91):
        dt = start_dt + timedelta(minutes=minute)
        readings.append(
            {
                "timestamp": dt.strftime("%Y-%m-%dT%H:%M:%S"),
                "epoch": int(dt.timestamp()),
                "heart_rate": None,
                "oxygen": None,
                "movement": 0,
                "sleep_state": "offline",
                "sock_disconnected": 1,
            }
        )

    res = analyze_readings(
        readings=readings,
        mode="day24",
        date_str=target.isoformat(),
        now=datetime(target.year, target.month, target.day, 12, 0, 0),
    )

    wakes = res["wake_events"]
    assert len(wakes) == 2

    night_wake, day_wake = wakes[0], wakes[1]
    assert night_wake["wake_period"] == "night"
    assert night_wake["start"] == "2026-06-15T07:30:00"
    assert night_wake["end"] == "2026-06-15T08:00:00"
    assert night_wake["sock_worn"] is False
    assert night_wake["note"] == NO_SOCK_WAKE_NOTE

    assert day_wake["wake_period"] == "day"
    assert day_wake["start"] == "2026-06-15T08:00:00"
    assert day_wake["end"] == "2026-06-15T09:01:00"
    assert day_wake["sock_worn"] is False
    assert day_wake["note"] == NO_SOCK_WAKE_NOTE

    summary = res["summary"]
    assert summary["night_wake_count"] == 1
    assert summary["day_wake_count"] == 1
    assert summary["awake_no_sock_min"] > 0
    assert summary["awake_sock_min"] == 0.0
    assert summary["offline_min"] == 0.0


def test_llm_export_is_anonymized_and_strips_pii(client: TestClient) -> None:
    secret_email = "eltern-geheim@example.org"
    secret_pw = "SuperGeheim123!"
    birthdate = (date.today() - timedelta(days=200)).isoformat()

    # Save settings with email/password/birthdate (keep demo_mode=True so no live Owlet auth runs)
    resp_set = client.post(
        "/api/settings",
        json={
            "owlet_email": secret_email,
            "owlet_password": secret_pw,
            "baby_birthdate": birthdate,
            "demo_mode": True,
        },
    )
    assert resp_set.status_code == 200

    # Add a manual daytime nap yesterday with a note to verify include_notes toggle
    yesterday = date.today() - timedelta(days=1)
    nap_start = datetime(yesterday.year, yesterday.month, yesterday.day, 11, 30, 0)
    nap_end = nap_start + timedelta(minutes=40)
    nap_resp = client.post(
        "/api/naps",
        json={
            "start": nap_start.isoformat(),
            "end": nap_end.isoformat(),
            "note": "KinderwagenTestNotiz",
        },
    )
    assert nap_resp.status_code in (200, 201)
    nap_id = nap_resp.json()["id"]

    exp_with_notes = client.get("/api/export/llm", params={"days": 7, "include_notes": "true"})
    assert exp_with_notes.status_code == 200
    data = exp_with_notes.json()

    assert data["anonymized"] is True
    prompt = data["prompt_markdown"]
    assert isinstance(prompt, str) and len(prompt) > 200
    assert data["stats"]["days_with_data"] > 0

    # Strict PII check: email, password, and exact birthdate must NEVER appear
    full_serialized = prompt + str(data["anonymized_data"])
    assert secret_email not in full_serialized
    assert secret_pw not in full_serialized
    assert birthdate not in full_serialized
    assert "KinderwagenTestNotiz" in full_serialized

    # When include_notes=false, nap notes must be excluded
    exp_no_notes = client.get("/api/export/llm", params={"days": 7, "include_notes": "false"})
    assert exp_no_notes.status_code == 200
    no_notes_serialized = exp_no_notes.json()["prompt_markdown"] + str(exp_no_notes.json()["anonymized_data"])
    assert "KinderwagenTestNotiz" not in no_notes_serialized

    client.delete(f"/api/naps/{nap_id}")


def test_dynamic_night_sleep_boundaries_auto_rules() -> None:
    from app.sleep_analysis import analyze_readings

    night_d = date(2026, 6, 15)
    next_d = night_d + timedelta(days=1)

    def make_block(start_dt: datetime, end_dt: datetime, state: str) -> list[dict]:
        rows = []
        t = start_dt
        while t < end_dt:
            is_off = state == "offline"
            rows.append(
                {
                    "timestamp": t.strftime("%Y-%m-%dT%H:%M:%S"),
                    "epoch": int(t.timestamp()),
                    "heart_rate": None if is_off else (148 if state == "awake" else 118),
                    "oxygen": None if is_off else 98,
                    "movement": 0 if is_off else (30 if state == "awake" else 2),
                    "sleep_state": state,
                    "sock_disconnected": 1 if is_off else 0,
                }
            )
            t += timedelta(minutes=1)
        return rows

    readings: list[dict] = []
    # 18:00-19:30: evening awake before bedtime -> MUST be 'day'
    readings += make_block(datetime(2026, 6, 15, 18, 0), datetime(2026, 6, 15, 19, 30), "offline")
    # 19:30-02:00: night sleep starts at 19:30!
    readings += make_block(datetime(2026, 6, 15, 19, 30), datetime(2026, 6, 16, 2, 0), "deep")
    # 02:00-02:20: middle-of-night wake -> 'night'
    readings += make_block(datetime(2026, 6, 16, 2, 0), datetime(2026, 6, 16, 2, 20), "awake")
    # 02:20-07:00: sleep
    readings += make_block(datetime(2026, 6, 16, 2, 20), datetime(2026, 6, 16, 7, 0), "light")
    # 07:00-07:30: early wake, BUT baby falls back asleep at 07:30 (< 08:00) -> MUST be 'night'!
    readings += make_block(datetime(2026, 6, 16, 7, 0), datetime(2026, 6, 16, 7, 30), "awake")
    # 07:30-08:25: back to sleep before 08:00 -> true morning wake is 08:25!
    readings += make_block(datetime(2026, 6, 16, 7, 30), datetime(2026, 6, 16, 8, 25), "light")
    # 08:25-09:00: awake after morning wake-up -> MUST be 'day'
    readings += make_block(datetime(2026, 6, 16, 8, 25), datetime(2026, 6, 16, 9, 0), "offline")

    res = analyze_readings(
        readings=readings,
        mode="night",
        date_str=night_d.isoformat(),
        now=datetime(next_d.year, next_d.month, next_d.day, 12, 0, 0),
    )

    nb = res["night_boundary"]
    assert nb["start"] == "2026-06-15T19:30:00"
    assert nb["end"] == "2026-06-16T08:25:00"
    assert nb["start_is_manual"] is False
    assert nb["end_is_manual"] is False

    wakes_by_start = {w["start"]: w["wake_period"] for w in res["wake_events"]}
    assert wakes_by_start["2026-06-15T18:00:00"] == "day"
    assert wakes_by_start["2026-06-16T02:00:00"] == "night"
    assert wakes_by_start["2026-06-16T07:00:00"] == "night"
    assert wakes_by_start["2026-06-16T08:25:00"] == "day"


def test_night_boundary_api_custom_override_and_reset(client: TestClient) -> None:
    before = client.get("/api/window", params={"mode": "night"}).json()
    nb = before["night_boundary"]
    night_date = nb["night_date"]
    assert nb["start"] is not None
    assert len(nb["start_candidates"]) > 0
    assert len(nb["end_candidates"]) > 0

    chosen_start = nb["start_candidates"][0]["iso"]
    chosen_end = nb["end_candidates"][0]["iso"]

    put_resp = client.put(
        f"/api/night-boundaries/{night_date}",
        json={"start": chosen_start, "end": chosen_end},
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["start"] == chosen_start
    assert put_resp.json()["end"] == chosen_end

    during = client.get("/api/window", params={"mode": "night", "date": night_date}).json()
    assert during["night_boundary"]["start"] == chosen_start
    assert during["night_boundary"]["end"] == chosen_end
    assert during["night_boundary"]["start_is_manual"] is True
    assert during["night_boundary"]["end_is_manual"] is True

    # Reset back to auto via DELETE
    del_resp = client.delete(f"/api/night-boundaries/{night_date}")
    assert del_resp.status_code == 200

    after = client.get("/api/window", params={"mode": "night", "date": night_date}).json()
    assert after["night_boundary"]["start_is_manual"] is False
    assert after["night_boundary"]["end_is_manual"] is False


# ── v0.3.2 Tests: Dynamic 10-Min Rule, AI Profile Import & Caching ───────────


def test_dynamic_nap_10min_awake_rule_and_overdue_anchoring(tmp_path: Path) -> None:
    import asyncio
    from app.database import create_manual_nap, init_db, insert_readings_bulk, save_settings
    from app.prediction import get_day_predictions

    db_path = tmp_path / "dyn_pred.db"
    target = date(2026, 6, 20)

    def make_readings(start_dt: datetime, end_dt: datetime, state: str) -> list[dict]:
        rows = []
        t = start_dt
        while t < end_dt:
            is_off = state == "offline"
            rows.append(
                {
                    "timestamp": t.strftime("%Y-%m-%dT%H:%M:%S"),
                    "epoch": int(t.timestamp()),
                    "heart_rate": None if is_off else (148 if state == "awake" else 118),
                    "oxygen": None if is_off else 98,
                    "movement": 0 if is_off else (30 if state == "awake" else 2),
                    "sleep_state": state,
                    "sock_disconnected": 1 if is_off else 0,
                    "is_demo": 0,
                }
            )
            t += timedelta(minutes=1)
        return rows

    async def scenario() -> None:
        await init_db(db_path)
        # 6-month-old baseline: wake_windows [120, 135, 150, 165], nap dur 60
        await save_settings(db_path, {"baby_birthdate": "2025-12-20", "demo_mode": False})

        # Morning sleep ending at 07:00 -> morning_wake = 07:00
        # 1st predicted nap should be 07:00 + 120m = 09:00
        rows = make_readings(datetime(2026, 6, 20, 4, 0), datetime(2026, 6, 20, 7, 0), "deep")
        rows += make_readings(datetime(2026, 6, 20, 7, 0), datetime(2026, 6, 20, 9, 20), "offline")
        await insert_readings_bulk(db_path, rows)

        # At 09:20, baby is still awake -> 1st nap at 09:00 MUST stay anchored at 09:00 with is_overdue=True
        pred_overdue = await get_day_predictions(
            db_path, date_str=target.isoformat(), now=datetime(2026, 6, 20, 9, 20)
        )
        assert pred_overdue["completed_naps"] == []
        assert pred_overdue["predicted_naps"][0]["start"] == "2026-06-20T09:00:00"
        assert pred_overdue["predicted_naps"][0]["is_overdue"] is True
        assert pred_overdue["predicted_naps"][0]["overdue_min"] == 20.0

        # Baby sleeps with sock 09:30-09:50, wakes 5 min (09:50-09:55), sleeps again 09:55-10:30
        # -> brief 5 min wake (<10 min) must merge into ONE single nap (09:30-10:30)!
        nap_rows = (
            make_readings(datetime(2026, 6, 20, 9, 30), datetime(2026, 6, 20, 9, 50), "light")
            + make_readings(datetime(2026, 6, 20, 9, 50), datetime(2026, 6, 20, 9, 55), "awake")
            + make_readings(datetime(2026, 6, 20, 9, 55), datetime(2026, 6, 20, 10, 30), "deep")
            + make_readings(datetime(2026, 6, 20, 10, 30), datetime(2026, 6, 20, 10, 45), "offline")
        )
        await insert_readings_bulk(db_path, nap_rows)

        # At 10:35 (only 5 min awake after 10:30): nap NOT yet confirmed -> forecast stays unchanged
        pred_unconfirmed = await get_day_predictions(
            db_path, date_str=target.isoformat(), now=datetime(2026, 6, 20, 10, 35)
        )
        assert len(pred_unconfirmed["completed_naps"]) == 0
        assert pred_unconfirmed["pending_sock_nap"] is not None
        assert pred_unconfirmed["predicted_naps"][0]["start"] == "2026-06-20T09:00:00"

        # At 10:41 (11 min awake >= 10 min): nap IS confirmed as 1 merged nap (09:30-10:30)
        # Next nap dynamically recalculated: 10:30 + 135m = 12:45!
        pred_confirmed = await get_day_predictions(
            db_path, date_str=target.isoformat(), now=datetime(2026, 6, 20, 10, 41)
        )
        assert len(pred_confirmed["completed_naps"]) == 1
        assert pred_confirmed["completed_naps"][0]["start"] == "2026-06-20T09:30:00"
        assert pred_confirmed["completed_naps"][0]["end"] == "2026-06-20T10:30:00"
        assert pred_confirmed["pending_sock_nap"] is None
        assert pred_confirmed["predicted_naps"][0]["start"] == "2026-06-20T12:45:00"
        assert pred_confirmed["predicted_naps"][0]["is_overdue"] is False

        # Manual nap ending at 13:40 recalculates IMMEDIATELY at 13:41 (no 10-min wait!)
        await create_manual_nap(
            db_path,
            start_iso="2026-06-20T12:50:00",
            end_iso="2026-06-20T13:40:00",
            note="Kinderwagen",
        )
        pred_manual = await get_day_predictions(
            db_path, date_str=target.isoformat(), now=datetime(2026, 6, 20, 13, 41)
        )
        assert len(pred_manual["completed_naps"]) == 2
        # 3rd nap = 13:40 + 150m = 16:10
        assert pred_manual["predicted_naps"][0]["start"] == "2026-06-20T16:10:00"

    asyncio.run(scenario())


def test_ai_profile_export_prompt_import_and_prediction_blending(client: TestClient) -> None:
    # 1. Export prompt must include the re-import JSON schema instructions
    exp = client.get("/api/export/llm", params={"days": 7}).json()
    assert "owlet-schlafkreis-ai-profile-v1" in exp["prompt_markdown"]
    assert "wake_windows_min" in exp["prompt_markdown"]
    assert "nap_durations_min" in exp["prompt_markdown"]

    # 2. Preview extracts JSON even from a full Gemini/Claude prose response
    llm_reply = """
    Hier ist meine Analyse eurer letzten 14 Tage:
    Euer Baby schläft sehr stabil. Ich empfehle 2 Nickerchen pro Tag.

    ```json
    {
      "schema": "owlet-schlafkreis-ai-profile-v1",
      "generated_date": "2026-06-20",
      "nap_count": 2,
      "wake_windows_min": [150, 180, 210],
      "nap_durations_min": [45, 95],
      "bedtime_earliest": "18:45",
      "bedtime_latest": "20:00",
      "summary": "Zwei klare Nickerchen mit längerem Mittagsschlaf.",
      "tips": ["Abendroutine 20 Min. vor Bettzeit starten", "Morgens direkt Tageslicht"]
    }
    ```
    Viel Erfolg!
    """
    prev_resp = client.post("/api/ai-profile/preview", json={"raw_text": llm_reply})
    assert prev_resp.status_code == 200
    prev = prev_resp.json()
    assert prev["valid"] is True
    assert prev["profile"]["nap_count"] == 2
    assert prev["profile"]["wake_windows_min"] == [150, 180, 210]
    assert prev["profile"]["nap_durations_min"] == [45, 95]

    # 3. Save AI profile via POST /api/ai-profile
    imp_resp = client.post("/api/ai-profile", json={"raw_text": llm_reply})
    assert imp_resp.status_code == 200
    imp = imp_resp.json()
    assert imp["active"] is True
    assert imp["is_stale"] is False
    assert imp["profile"]["bedtime_earliest"] == "18:45"

    # 4. GET /api/ai-profile returns persisted profile
    got = client.get("/api/ai-profile").json()
    assert got["active"] is True
    assert got["profile"]["summary"] == "Zwei klare Nickerchen mit längerem Mittagsschlaf."

    # 5. Predictions now use AI profile (ai_hybrid or ai_profile) with significant deviations
    pred = client.get("/api/predictions").json()
    assert pred["source"] in {"ai_profile", "ai_hybrid"}
    assert pred["ai_profile"]["active"] is True
    assert pred["ai_profile"]["effective_weight_pct"] == 40
    assert pred["ai_applied_adjustments"] > 0

    # 6. Delete AI profile reverts source back to hybrid / age_baseline
    del_resp = client.delete("/api/ai-profile")
    assert del_resp.status_code == 200
    assert client.get("/api/ai-profile").json()["active"] is False
    pred_after = client.get("/api/predictions").json()
    assert pred_after["source"] in {"hybrid", "age_baseline"}


def test_ai_profile_threshold_and_automatic_14day_fadeout(tmp_path: Path) -> None:
    import asyncio
    from app.ai_profile import enrich_ai_profile_meta
    from app.database import init_db, save_ai_profile, save_settings
    from app.prediction import get_day_predictions

    # 1. Verify linear decay metadata: Day 0 = 40%, Day 7 = 20%, Day 14 = 0% (faded out)
    old_profile = {
        "schema": "owlet-schlafkreis-ai-profile-v1",
        "nap_count": 3,
        "wake_windows_min": [120, 135, 150, 165],
        "nap_durations_min": [60, 60, 60],
        "imported_at": "2026-06-01T10:00:00",
    }
    day0 = enrich_ai_profile_meta(old_profile, now=datetime(2026, 6, 1, 12, 0))
    assert day0["effective_weight_pct"] == 40
    assert day0["is_faded_out"] is False

    day7 = enrich_ai_profile_meta(old_profile, now=datetime(2026, 6, 8, 12, 0))
    assert day7["effective_weight_pct"] == 20
    assert day7["is_faded_out"] is False
    assert day7["is_stale"] is False

    day14 = enrich_ai_profile_meta(old_profile, now=datetime(2026, 6, 15, 12, 0))
    assert day14["effective_weight_pct"] == 0
    assert day14["is_faded_out"] is True
    assert day14["is_stale"] is True

    # 2. Verify >= 15 min deadband threshold & fade-out in get_day_predictions
    db_path = tmp_path / "ai_decay.db"

    async def scenario() -> None:
        await init_db(db_path)
        # 6-month-old baseline: wake_windows [120, 135, 150, 165], nap dur 60
        await save_settings(db_path, {"baby_birthdate": "2025-12-01", "demo_mode": False})

        # Small AI deviation (< 15 min on every value): MUST NOT change any value
        await save_ai_profile(
            db_path,
            {
                "nap_count": 3,
                "wake_windows_min": [128, 142, 145, 175],  # deltas: +8, +7, -5, +10 (all < 15)
                "nap_durations_min": [65, 55, 68],         # deltas: +5, -5, +8 (all < 15)
            },
            imported_at="2026-06-01T08:00:00",
        )
        pred_small = await get_day_predictions(
            db_path, date_str="2026-06-01", now=datetime(2026, 6, 1, 9, 0)
        )
        assert pred_small["ai_applied_adjustments"] == 0
        assert pred_small["blended_wake_windows_min"] == [120, 135, 150, 165]
        assert pred_small["blended_nap_durations_min"] == [60, 60, 60]
        assert pred_small["source"] == "age_baseline"

        # Significant AI deviation (+50 min on 1st wake window, +30 min on 1st nap):
        await save_ai_profile(
            db_path,
            {
                "nap_count": 3,
                "wake_windows_min": [170, 135, 150, 165],  # +50 on idx 0; 0 on others
                "nap_durations_min": [90, 60, 60],         # +30 on idx 0; 0 on others
            },
            imported_at="2026-06-01T08:00:00",
        )
        # Day 0 (40% AI, 60% local): 120 + 0.4*50 = 140; 60 + 0.4*30 = 72
        pred_d0 = await get_day_predictions(
            db_path, date_str="2026-06-01", now=datetime(2026, 6, 1, 9, 0)
        )
        assert pred_d0["ai_applied_adjustments"] == 2
        assert pred_d0["blended_wake_windows_min"] == [140, 135, 150, 165]
        assert pred_d0["blended_nap_durations_min"] == [72, 60, 60]
        assert pred_d0["source"] == "ai_profile"

        # Day 7 (20% AI, 80% local): 120 + 0.2*50 = 130; 60 + 0.2*30 = 66
        pred_d7 = await get_day_predictions(
            db_path, date_str="2026-06-08", now=datetime(2026, 6, 8, 9, 0)
        )
        assert pred_d7["blended_wake_windows_min"] == [130, 135, 150, 165]
        assert pred_d7["blended_nap_durations_min"] == [66, 60, 60]

        # Day 14 (0% AI, 100% local): completely faded out back to [120, 135, 150, 165]
        pred_d14 = await get_day_predictions(
            db_path, date_str="2026-06-15", now=datetime(2026, 6, 15, 9, 0)
        )
        assert pred_d14["ai_applied_adjustments"] == 0
        assert pred_d14["blended_wake_windows_min"] == [120, 135, 150, 165]
        assert pred_d14["blended_nap_durations_min"] == [60, 60, 60]
        assert pred_d14["source"] == "age_baseline"

    asyncio.run(scenario())


def test_predictions_recalculate_endpoint(client: TestClient) -> None:
    resp = client.post("/api/predictions/recalculate")
    assert resp.status_code == 200
    data = resp.json()
    assert data["recalculated"] is True
    assert isinstance(data.get("recalculated_at"), str)
    assert "predicted_naps" in data
    assert "predicted_bedtime" in data
    assert "sleep_cycles" in data

    bad = client.post("/api/predictions/recalculate", params={"date": "not-a-date"})
    assert bad.status_code == 400


def test_contiguous_sleep_and_wake_phase_counting(tmp_path: Path) -> None:
    import asyncio
    from app.database import create_manual_nap, init_db, insert_readings_bulk, save_settings
    from app.prediction import get_day_predictions
    from app.sleep_analysis import analyze_readings, get_window_analysis

    db_path = tmp_path / "phase_counting.db"
    target = date(2026, 6, 22)

    def make_readings(start_dt: datetime, end_dt: datetime, state: str) -> list[dict]:
        rows = []
        t = start_dt
        while t < end_dt:
            is_off = state == "offline"
            rows.append(
                {
                    "timestamp": t.strftime("%Y-%m-%dT%H:%M:%S"),
                    "epoch": int(t.timestamp()),
                    "heart_rate": None if is_off else (146 if state == "awake" else 116),
                    "oxygen": None if is_off else 98,
                    "movement": 0 if is_off else (30 if state == "awake" else 2),
                    "sleep_state": state,
                    "sock_disconnected": 1 if is_off else 0,
                    "is_demo": 0,
                }
            )
            t += timedelta(minutes=1)
        return rows

    async def scenario() -> None:
        await init_db(db_path)
        await save_settings(db_path, {"baby_birthdate": "2025-12-22", "demo_mode": False})

        # Morning wake at 07:00, then awake 07:00-09:00 (offline),
        # 09:00-10:00 manual nap (no sock), immediately followed by 10:00-10:30 sock sleep!
        rows = (
            make_readings(datetime(2026, 6, 22, 4, 0), datetime(2026, 6, 22, 7, 0), "deep")
            + make_readings(datetime(2026, 6, 22, 7, 0), datetime(2026, 6, 22, 9, 0), "offline")
            + make_readings(datetime(2026, 6, 22, 10, 0), datetime(2026, 6, 22, 10, 30), "light")
            + make_readings(datetime(2026, 6, 22, 10, 30), datetime(2026, 6, 22, 11, 0), "offline")
        )
        await insert_readings_bulk(db_path, rows)
        await create_manual_nap(
            db_path,
            start_iso="2026-06-22T09:00:00",
            end_iso="2026-06-22T10:00:00",
            note="Ohne Socke",
        )

        # Predictions must count 09:00-10:00 (no sock) + 10:00-10:30 (sock) as ONE single nap
        pred = await get_day_predictions(
            db_path, date_str=target.isoformat(), now=datetime(2026, 6, 22, 11, 0)
        )
        assert len(pred["completed_naps"]) == 1
        assert pred["completed_naps"][0]["start"] == "2026-06-22T09:00:00"
        assert pred["completed_naps"][0]["end"] == "2026-06-22T10:30:00"
        assert pred["completed_naps"][0]["duration_min"] == 90.0

        # Window analysis summary must count 2 contiguous sleep phases (morning night + 09:00-10:30 nap)
        win = await get_window_analysis(
            db_path,
            mode="day24",
            date_str=target.isoformat(),
            now=datetime(2026, 6, 22, 11, 0),
        )
        assert win["summary"]["sleep_phase_count"] == 2

    asyncio.run(scenario())

    # Also verify contiguous wake phases (offline across 08:00 + sock-worn awake immediately after) = 1 wake phase
    wake_readings = (
        make_readings(datetime(2026, 6, 22, 7, 30), datetime(2026, 6, 22, 8, 30), "offline")
        + make_readings(datetime(2026, 6, 22, 8, 30), datetime(2026, 6, 22, 8, 50), "awake")
    )
    wake_res = analyze_readings(
        readings=wake_readings,
        mode="day24",
        date_str=target.isoformat(),
        now=datetime(2026, 6, 22, 12, 0),
    )
    assert wake_res["summary"]["wake_count"] == 1


def test_sleep_cycles_analysis_and_next_transition(tmp_path: Path) -> None:
    import asyncio
    from app.database import init_db, insert_readings_bulk, save_settings
    from app.prediction import get_day_predictions
    from app.sleep_analysis import analyze_readings

    db_path = tmp_path / "cycles.db"
    target = date(2026, 6, 25)

    def make_readings(start_dt: datetime, end_dt: datetime, state: str) -> list[dict]:
        rows = []
        t = start_dt
        while t < end_dt:
            rows.append(
                {
                    "timestamp": t.strftime("%Y-%m-%dT%H:%M:%S"),
                    "epoch": int(t.timestamp()),
                    "heart_rate": 115 if state == "deep" else 124,
                    "oxygen": 98,
                    "movement": 1 if state == "deep" else 4,
                    "sleep_state": state,
                    "sock_disconnected": 0,
                    "is_demo": 0,
                }
            )
            t += timedelta(minutes=1)
        return rows

    # Two historical cycles of 25m deep + 20m light, plus currently 22m into a deep phase
    rows = (
        make_readings(datetime(2026, 6, 25, 0, 0), datetime(2026, 6, 25, 0, 25), "deep")
        + make_readings(datetime(2026, 6, 25, 0, 25), datetime(2026, 6, 25, 0, 45), "light")
        + make_readings(datetime(2026, 6, 25, 0, 45), datetime(2026, 6, 25, 1, 10), "deep")
        + make_readings(datetime(2026, 6, 25, 1, 10), datetime(2026, 6, 25, 1, 30), "light")
        + make_readings(datetime(2026, 6, 25, 1, 30), datetime(2026, 6, 25, 1, 52), "deep")
    )

    win_res = analyze_readings(
        readings=rows,
        mode="day24",
        date_str=target.isoformat(),
        now=datetime(2026, 6, 25, 1, 52),
    )
    sc_win = win_res["sleep_cycles"]
    assert sc_win["avg_deep_min"] is not None
    assert sc_win["avg_light_min"] == 20.0
    assert sc_win["transitions_count"] == 4

    async def scenario() -> None:
        await init_db(db_path)
        await save_settings(db_path, {"demo_mode": False})
        await insert_readings_bulk(db_path, rows)

        pred = await get_day_predictions(
            db_path, date_str=target.isoformat(), now=datetime(2026, 6, 25, 1, 52)
        )
        sc = pred["sleep_cycles"]
        assert sc["is_sleeping_with_sock"] is True
        assert sc["current_phase"] == "deep"
        assert sc["next_phase"] == "light"
        assert sc["avg_deep_min"] == 25.0
        assert sc["avg_light_min"] == 20.0
        assert sc["avg_cycle_min"] == 45.0
        assert sc["next_transition_at"] == "2026-06-25T01:55:00"
        assert sc["next_transition_in_min"] == 3.0
        assert sc["wake_risk"] == "high"
        assert len(sc["upcoming_transitions"]) == 3

    asyncio.run(scenario())
