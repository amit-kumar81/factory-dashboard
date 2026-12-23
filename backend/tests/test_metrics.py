from datetime import datetime, timedelta, timezone

import metrics
from seed import WORKERS, WORKSTATIONS, generate_events

T0 = datetime(2026, 1, 15, 8, 0, tzinfo=timezone.utc)


def ev(minute, state, worker="W1", station="S1", count=0):
    return {"timestamp": T0 + timedelta(minutes=minute), "worker_id": worker,
            "workstation_id": station, "event_type": state, "count": count}


def worker(events, wid="W1"):
    return next(w for w in metrics.worker_metrics(WORKERS, events) if w["worker_id"] == wid)


def station(events, sid="S1"):
    return next(s for s in metrics.station_metrics(WORKSTATIONS, events) if s["station_id"] == sid)


def test_product_events_do_not_cut_working_time_short():
    m = worker([ev(0, "working"), ev(5, "product_count", count=3), ev(20, "idle"), ev(30, "absent")])
    assert (m["active_time_min"], m["idle_time_min"]) == (20, 10)
    assert m["utilization_pct"] == 66.7
    assert m["total_units_produced"] == 3
    assert m["units_per_hour"] == 9.0


def test_long_gap_is_capped_at_30_minutes():
    assert worker([ev(0, "working"), ev(600, "idle")])["active_time_min"] == 30


def test_events_can_arrive_out_of_order():
    ordered = [ev(0, "working"), ev(10, "idle"), ev(25, "working"), ev(30, "absent")]
    assert worker(ordered[::-1]) == worker(ordered)


def test_absent_time_is_left_out_of_worker_utilization():
    m = worker([ev(0, "working"), ev(10, "absent"), ev(30, "idle"), ev(40, "working")])
    assert m["absent_time_min"] == 20
    assert m["utilization_pct"] == 50.0


def test_product_count_without_a_count_is_one_unit():
    assert worker([ev(0, "product_count")])["total_units_produced"] == 1


def test_no_events_gives_zeros():
    assert worker([])["utilization_pct"] == 0
    assert station([])["utilization_pct"] == 0
    assert metrics.factory_metrics(WORKERS, [])["data_from"] is None


def test_another_worker_does_not_end_a_station_block():
    m = station([ev(0, "working"), ev(5, "idle", worker="W2"), ev(20, "absent"), ev(20, "absent", worker="W2")])
    assert m["occupancy_time_min"] == 20


def test_station_time_with_two_workers_is_counted_once():
    m = station([ev(0, "working"), ev(10, "working", worker="W2"),
                 ev(20, "absent"), ev(30, "absent", worker="W2")])
    assert m["occupancy_time_min"] == 30


def test_station_block_ends_when_the_worker_moves():
    events = [ev(0, "working"), ev(12, "working", station="S2"), ev(20, "idle", station="S2")]
    assert station(events)["occupancy_time_min"] == 12
    assert station(events, "S2")["occupancy_time_min"] == 8


def test_station_utilization_uses_observed_time():
    m = station([ev(0, "working"), ev(15, "idle"), ev(30, "working"), ev(30 + 24 * 60, "absent")])
    # 15 min working, 15 idle, then 30 working (capped). The night is not counted.
    assert m["observed_time_min"] == 60
    assert m["utilization_pct"] == 75.0


def test_seeded_totals_match_an_independent_calculation():
    events = generate_events(3, T0)
    expected = 0
    for w in WORKERS:
        rows = [e for e in events if e["worker_id"] == w["worker_id"] and e["event_type"] != "product_count"]
        for a, b in zip(rows, rows[1:]):
            if a["event_type"] == "working":
                expected += min((b["timestamp"] - a["timestamp"]).total_seconds(), 1800) / 60
    assert metrics.factory_metrics(WORKERS, events)["total_productive_time_min"] == expected
