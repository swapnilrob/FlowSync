"""Step 5 tests: API contract (SRS 9), approval over HTTP, errors (T08/T11)."""
import time

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_health_and_routes(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    r = client.get("/api/routes").json()
    assert r["provenance"] == "synthetic" and len(r["stops"]) == 12


def test_reset_and_get_does_not_advance(client):
    s = client.post("/api/simulation/reset", json={"seed": 7, "scenario": "normal"}).json()
    assert s["status"] == "paused" and s["source"] == "synthetic_simulation"
    assert len(s["buses"]) == 20 and len(s["stops"]) == 12
    t = s["sim_time_s"]
    for _ in range(3):
        assert client.get("/api/simulation/state").json()["sim_time_s"] == t
    s2 = client.post("/api/simulation/step", json={"ticks": 12}).json()
    assert s2["sim_time_s"] == t + 60
    assert s2["metrics"]["mean_wait_s"] is None or s2["metrics"]["mean_wait_s"] >= 0
    run1 = s["run_id"]
    assert client.post("/api/simulation/reset", json={}).json()["run_id"] != run1


def test_start_pause(client):
    client.post("/api/simulation/reset", json={"scenario": "normal", "mode": "fixed"})
    assert client.post("/api/simulation/start", json={"speed": 200}).json()["status"] == "running"
    time.sleep(0.5)
    st = client.post("/api/simulation/pause").json()
    assert st["status"] == "paused" and st["sim_time_s"] > 5
    t = client.get("/api/simulation/state").json()["sim_time_s"]
    time.sleep(0.3)
    assert client.get("/api/simulation/state").json()["sim_time_s"] == t


def test_validation_errors(client):
    assert client.post("/api/simulation/mode", json={"mode": "magic"}).status_code == 422
    assert client.post("/api/simulation/start", json={"speed": 7}).status_code == 422
    assert client.post("/api/simulation/reset", json={"scenario": "flood"}).status_code == 422
    assert client.get("/api/passenger/eta", params={"stop_id": "S99"}).status_code == 404
    assert client.post("/api/recommendations/nope/approve").status_code == 404
    assert client.get("/api/experiments/job-x").status_code == 404


def _step_until_pending(client, limit=3000):
    for _ in range(limit // 20):
        s = client.post("/api/simulation/step", json={"ticks": 20}).json()
        if s["pending_recommendations"]:
            return s["pending_recommendations"][0]
    raise AssertionError("no recommendation")


def test_manual_approval_flow(client):
    client.post("/api/simulation/reset", json={"seed": 1, "scenario": "rush", "mode": "flowsync",
                                               "approval_mode": "manual"})
    rec = _step_until_pending(client)
    assert rec["status"] == "pending" and 0 < rec["hold_s"] <= 90 and rec["reason"]
    r = client.post(f"/api/recommendations/{rec['id']}/approve")
    assert r.status_code == 200 and r.json()["status"] == "executed"
    assert client.post(f"/api/recommendations/{rec['id']}/approve").json()["status"] == "executed"
    rec2 = _step_until_pending(client)
    assert client.post(f"/api/recommendations/{rec2['id']}/reject").json()["status"] == "rejected"
    assert client.post(f"/api/recommendations/{rec2['id']}/approve").status_code == 409
    rec3 = _step_until_pending(client)
    client.post("/api/simulation/step", json={"ticks": 30})      # let it expire
    assert client.post(f"/api/recommendations/{rec3['id']}/approve").status_code == 409
    statuses = {r["status"] for r in client.get("/api/recommendations").json()}
    assert {"executed", "rejected", "expired"} <= statuses


def test_pause_on_recommendation_while_running(client):
    client.post("/api/simulation/reset", json={"seed": 1, "scenario": "rush", "mode": "flowsync"})
    client.post("/api/simulation/start", json={"speed": 200})
    for _ in range(100):
        time.sleep(0.1)
        s = client.get("/api/simulation/state").json()
        if s["status"] == "paused":
            break
    assert s["paused_reason"] == "awaiting approval" and s["pending_recommendations"]
    rec = s["pending_recommendations"][0]
    client.post(f"/api/recommendations/{rec['id']}/approve")
    assert client.get("/api/simulation/state").json()["status"] == "running"
    client.post("/api/simulation/pause")


def test_live_mode_switch_and_gps_disruption(client):
    client.post("/api/simulation/reset", json={"scenario": "normal", "mode": "fixed"})
    s = client.post("/api/simulation/mode", json={"mode": "flowsync"}).json()
    assert s["mode"] == "flowsync" and s["live_modified"]
    d = client.post("/api/simulation/disruption",
                    json={"kind": "gps", "duration_s": 300, "bus_ids": ["BUS005"]}).json()
    assert d["event_id"].startswith("dis-")
    s = client.post("/api/simulation/step", json={"ticks": 10}).json()
    bus = next(b for b in s["buses"] if b["bus_id"] == "BUS005")
    assert bus["stale"] and bus["freshness_s"] > 30
    eta = client.get("/api/passenger/eta", params={"stop_id": "S04"}).json()
    assert len(eta["next"]) == 2 and eta["source"] == "synthetic_simulation"
    assert client.post("/api/simulation/disruption", json={"kind": "traffic", "segment_from": "S77"}).status_code == 404


def test_saved_results_and_experiment_job(client):
    r = client.get("/api/results")
    if r.status_code == 200:
        assert r.json()["n_runs"] > 0
    job = client.post("/api/experiments/run", json={"scenarios": ["normal"], "seeds": [3]}).json()
    for _ in range(100):
        j = client.get(f"/api/experiments/{job['job_id']}").json()
        if j["status"] != "running":
            break
        time.sleep(0.1)
    assert j["status"] == "done" and len(j["rows"]) == 3
