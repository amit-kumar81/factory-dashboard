import pytest

GOOD = {"timestamp": "2026-01-15T10:00:00Z", "worker_id": "W1", "workstation_id": "S1",
        "event_type": "working", "confidence": 0.9}


def total(client):
    return client.get("/metrics/factory").json["total_events_ingested"]


def test_dashboard_reads_are_public_and_seeded(client):
    assert total(client) > 0
    assert len(client.get("/metrics/workers").json) == 6
    stations = client.get("/metrics/workstations").json
    assert len(stations) == 6
    assert any(s["utilization_pct"] < 100 for s in stations)


@pytest.mark.parametrize("path", ["/events", "/events/batch", "/seed"])
@pytest.mark.parametrize("headers", [{}, {"X-API-Token": "wrong"}])
def test_writes_need_the_token(client, path, headers):
    before = total(client)
    assert client.post(path, json=GOOD, headers=headers).status_code == 401
    assert total(client) == before


def test_same_event_sent_twice_is_stored_once(client, auth):
    before = total(client)
    assert client.post("/events", json=GOOD, headers=auth).status_code == 201
    assert client.post("/events", json=GOOD, headers=auth).status_code == 200
    # The same moment written with an offset is also a duplicate.
    shifted = {**GOOD, "timestamp": "2026-01-15T15:30:00+05:30"}
    assert client.post("/events", json=shifted, headers=auth).status_code == 200
    assert total(client) == before + 1


@pytest.mark.parametrize("change", [
    {"worker_id": "W99"}, {"workstation_id": "S99"}, {"worker_id": 1}, {"timestamp": 123},
    {"timestamp": "yesterday"}, {"timestamp": "0001-01-01T00:00:00+05:30"},
    {"event_type": "sleeping"}, {"confidence": 1.5}, {"confidence": "high"},
    {"confidence": float("nan")}, {"count": -1}, {"count": 1.5}, {"count": 10**12}, {"extra": 1},
])
def test_bad_events_are_rejected_not_crashed(client, auth, change):
    r = client.post("/events", json={**GOOD, **change}, headers=auth)
    assert r.status_code == 422
    assert r.json["error"]


@pytest.mark.parametrize("body", [None, [], "text", {}])
def test_non_events_are_rejected(client, auth, body):
    assert client.post("/events", json=body, headers=auth).status_code == 422


def test_batch_keeps_good_events_and_reports_bad_ones(client, auth):
    batch = [GOOD, {**GOOD, "worker_id": "W99"}, GOOD, "nonsense", {**GOOD, "worker_id": "W2"}]
    r = client.post("/events/batch", json=batch, headers=auth)
    assert r.status_code == 207
    assert (r.json["inserted"], r.json["duplicates"]) == (2, 1)
    assert [e["index"] for e in r.json["errors"]] == [1, 3]


def test_batch_limits(client, auth):
    assert client.post("/events/batch", json=[], headers=auth).status_code == 201
    assert client.post("/events/batch", json={}, headers=auth).status_code == 400
    assert client.post("/events/batch", json=[GOOD] * 1001, headers=auth).status_code == 413


def test_raw_events_filter_and_time_format(client, auth):
    client.post("/events", json=GOOD, headers=auth)
    rows = client.get("/events/raw?worker_id=W1&limit=500").json
    assert {r["worker_id"] for r in rows} == {"W1"}
    assert rows[-1]["timestamp"] == "2026-01-15T10:00:00Z"
    assert client.get("/events/raw?limit=abc").status_code == 400


def test_unknown_metric_ids_return_404(client):
    assert client.get("/metrics/workers?worker_id=W99").status_code == 404
    assert client.get("/metrics/workstations?workstation_id=S1").json["station_id"] == "S1"


def test_reseed(client, auth):
    client.post("/events", json=GOOD, headers=auth)
    assert client.post("/seed", json={"days_back": 1}, headers=auth).status_code == 200
    assert all(e["timestamp"] != GOOD["timestamp"] for e in client.get("/events/raw?limit=500").json)
    assert client.post("/seed", json={"days_back": "x"}, headers=auth).status_code == 400
