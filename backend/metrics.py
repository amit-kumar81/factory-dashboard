"""Turns point-in-time events into durations and rates.

Pure functions with no database access, so the rules can be tested directly.

A camera event says what it saw at one moment. The time given to a state event
(working, idle, absent) is the gap to the same worker's next state event, at any
station, capped at MAX_GAP. product_count events add units and never affect time.
"""
from collections import defaultdict
from datetime import timedelta

from models import STATE_TYPES

# A longer silence means a break, the end of a shift or an outage, not work.
MAX_GAP = timedelta(minutes=30)


def build_intervals(events):
    """Return (worker_id, station_id, state, start, end) for every state event.

    A worker's last event has no next event, so it gets zero duration.
    """
    by_worker = defaultdict(list)
    for e in events:
        if e["event_type"] in STATE_TYPES:
            by_worker[e["worker_id"]].append(e)

    intervals = []
    for worker_id, rows in by_worker.items():
        rows.sort(key=lambda e: e["timestamp"])
        for i, e in enumerate(rows):
            start = e["timestamp"]
            following = rows[i + 1]["timestamp"] if i + 1 < len(rows) else start
            end = start + min(following - start, MAX_GAP)
            intervals.append((worker_id, e["workstation_id"], e["event_type"], start, end))
    return intervals


def covered_seconds(spans):
    """Total time covered by (start, end) spans, counting overlaps once."""
    total = 0.0
    current_end = None
    for start, end in sorted(spans):
        if current_end is None or start > current_end:
            total += (end - start).total_seconds()
            current_end = end
        elif end > current_end:
            total += (end - current_end).total_seconds()
            current_end = end
    return total


def units(event):
    """Some camera systems send product_count without a count; treat that as one unit."""
    if event["event_type"] != "product_count":
        return 0
    return event["count"] or 1


def _pct(part, whole):
    return round(part / whole * 100, 1) if whole else 0.0


def _per_hour(total, seconds):
    return round(total / (seconds / 3600), 2) if seconds else 0.0


def worker_metrics(workers, events):
    seconds = defaultdict(float)
    for worker_id, _, state, start, end in build_intervals(events):
        seconds[worker_id, state] += (end - start).total_seconds()
    produced = defaultdict(int)
    seen = defaultdict(int)
    for e in events:
        produced[e["worker_id"]] += units(e)
        seen[e["worker_id"]] += 1

    result = []
    for w in workers:
        wid = w["worker_id"]
        active, idle, absent = (seconds[wid, s] for s in ("working", "idle", "absent"))
        result.append({
            "worker_id": wid,
            "name": w["name"],
            "active_time_min": round(active / 60, 1),
            "idle_time_min": round(idle / 60, 1),
            "absent_time_min": round(absent / 60, 1),
            "utilization_pct": _pct(active, active + idle),
            "total_units_produced": produced[wid],
            "units_per_hour": _per_hour(produced[wid], active),
            "event_count": seen[wid],
        })
    return result


def station_metrics(stations, events):
    working = defaultdict(list)
    observed = defaultdict(list)
    for _, station_id, state, start, end in build_intervals(events):
        observed[station_id].append((start, end))
        if state == "working":
            working[station_id].append((start, end))
    produced = defaultdict(int)
    people = defaultdict(set)
    for e in events:
        produced[e["workstation_id"]] += units(e)
        people[e["workstation_id"]].add(e["worker_id"])

    result = []
    for s in stations:
        sid = s["station_id"]
        occupied = covered_seconds(working[sid])
        result.append({
            "station_id": sid,
            "name": s["name"],
            "station_type": s["station_type"],
            "occupancy_time_min": round(occupied / 60, 1),
            "observed_time_min": round(covered_seconds(observed[sid]) / 60, 1),
            "utilization_pct": _pct(occupied, covered_seconds(observed[sid])),
            "total_units_produced": produced[sid],
            "throughput_rate_per_hour": _per_hour(produced[sid], occupied),
            "distinct_workers": len(people[sid]),
        })
    return result


def factory_metrics(workers, events):
    per_worker = worker_metrics(workers, events)
    active_min = sum(w["active_time_min"] for w in per_worker)
    total_units = sum(w["total_units_produced"] for w in per_worker)
    times = [e["timestamp"] for e in events]
    return {
        "total_productive_time_min": round(active_min, 1),
        "total_idle_time_min": round(sum(w["idle_time_min"] for w in per_worker), 1),
        "total_production_count": total_units,
        "avg_production_rate_per_hour": _per_hour(total_units, active_min * 60),
        "avg_worker_utilization_pct": round(
            sum(w["utilization_pct"] for w in per_worker) / len(per_worker), 1
        ) if per_worker else 0.0,
        "worker_count": len(per_worker),
        "total_events_ingested": len(events),
        "data_from": min(times, default=None),
        "data_to": max(times, default=None),
    }
