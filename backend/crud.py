from database import get_conn, clear_events_and_reseed
from models import EventIn
from datetime import datetime, timezone

# max gap we allow between two events when calculating duration
# stops overnight gaps from messing up the numbers
MAX_GAP = 30 * 60  # 30 mins in seconds


def _to_dict(rows):
    return [dict(r) for r in rows]


def _gap(ts1, ts2):
    def parse(ts):
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    diff = (parse(ts2) - parse(ts1)).total_seconds()
    if diff < 0:
        diff = 0
    return min(diff, MAX_GAP)


def insert_event(event: EventIn):
    with get_conn() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO events
               (timestamp, worker_id, workstation_id, event_type, confidence, count)
               VALUES (?,?,?,?,?,?)""",
            (event.timestamp, event.worker_id, event.workstation_id,
             event.event_type, event.confidence, event.count),
        )


def get_all_workers():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM workers ORDER BY worker_id").fetchall()
        return _to_dict(rows)


def get_all_workstations():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM workstations ORDER BY station_id").fetchall()
        return _to_dict(rows)


def get_events(limit, offset, worker_id, workstation_id):
    with get_conn() as conn:
        filters = []
        params = []
        if worker_id:
            filters.append("worker_id = ?")
            params.append(worker_id)
        if workstation_id:
            filters.append("workstation_id = ?")
            params.append(workstation_id)

        where = ""
        if filters:
            where = "WHERE " + " AND ".join(filters)

        sql = f"SELECT * FROM events {where} ORDER BY timestamp DESC LIMIT ? OFFSET ?"
        rows = conn.execute(sql, params + [limit, offset]).fetchall()
        return _to_dict(rows)


def _worker_metrics(worker_id, conn):
    rows = conn.execute(
        """SELECT timestamp, workstation_id, event_type, count
           FROM events WHERE worker_id = ?
           ORDER BY timestamp ASC""",
        (worker_id,),
    ).fetchall()

    worker = conn.execute(
        "SELECT name FROM workers WHERE worker_id = ?", (worker_id,)
    ).fetchone()
    name = worker["name"] if worker else worker_id

    active_secs = 0
    idle_secs = 0
    absent_secs = 0
    total_units = 0

    for i, row in enumerate(rows):
        etype = row["event_type"]
        ts = row["timestamp"]
        cnt = row["count"]

        if etype == "product_count":
            total_units += cnt if cnt > 0 else 1
            continue

        gap = 0
        if i + 1 < len(rows):
            gap = _gap(ts, rows[i + 1]["timestamp"])

        if etype == "working":
            active_secs += gap
        elif etype == "idle":
            idle_secs += gap
        elif etype == "absent":
            absent_secs += gap

    available = active_secs + idle_secs
    utilization = 0.0
    if available > 0:
        utilization = round(active_secs / available * 100, 1)

    active_hrs = active_secs / 3600
    uph = 0.0
    if active_hrs > 0:
        uph = round(total_units / active_hrs, 2)

    return {
        "worker_id": worker_id,
        "name": name,
        "active_time_min": round(active_secs / 60, 1),
        "idle_time_min": round(idle_secs / 60, 1),
        "absent_time_min": round(absent_secs / 60, 1),
        "utilization_pct": utilization,
        "total_units_produced": total_units,
        "units_per_hour": uph,
        "event_count": len(rows),
    }


def get_worker_metrics(worker_id=None):
    with get_conn() as conn:
        if worker_id:
            return _worker_metrics(worker_id, conn)
        workers = conn.execute("SELECT worker_id FROM workers ORDER BY worker_id").fetchall()
        return [_worker_metrics(w["worker_id"], conn) for w in workers]


def _station_metrics(station_id, conn):
    station = conn.execute(
        "SELECT name, station_type FROM workstations WHERE station_id = ?", (station_id,)
    ).fetchone()

    name = station["name"] if station else station_id
    stype = station["station_type"] if station else ""

    rows = conn.execute(
        """SELECT timestamp, event_type, count
           FROM events WHERE workstation_id = ?
           ORDER BY timestamp ASC""",
        (station_id,),
    ).fetchall()

    occupancy = 0
    total_units = 0

    for i, row in enumerate(rows):
        etype = row["event_type"]
        if etype == "product_count":
            total_units += row["count"] if row["count"] > 0 else 1
            continue
        if etype == "working":
            if i + 1 < len(rows):
                gap = _gap(row["timestamp"], rows[i + 1]["timestamp"])
            else:
                gap = 0
            occupancy += gap

    workers_here = conn.execute(
        "SELECT COUNT(DISTINCT worker_id) as c FROM events WHERE workstation_id = ?",
        (station_id,),
    ).fetchone()["c"]

    total_span = 1
    if rows:
        span = _gap(rows[0]["timestamp"], rows[-1]["timestamp"])
        total_span = span if span > 0 else 1

    util = min(round(occupancy / total_span * 100, 1), 100.0)
    occ_hrs = occupancy / 3600
    throughput = round(total_units / occ_hrs, 2) if occ_hrs > 0 else 0.0

    return {
        "station_id": station_id,
        "name": name,
        "station_type": stype,
        "occupancy_time_min": round(occupancy / 60, 1),
        "utilization_pct": util,
        "total_units_produced": total_units,
        "throughput_rate_per_hour": throughput,
        "distinct_workers": workers_here,
    }


def get_workstation_metrics(workstation_id=None):
    with get_conn() as conn:
        if workstation_id:
            return _station_metrics(workstation_id, conn)
        stations = conn.execute("SELECT station_id FROM workstations ORDER BY station_id").fetchall()
        return [_station_metrics(s["station_id"], conn) for s in stations]


def get_factory_metrics():
    with get_conn() as conn:
        all_workers = get_worker_metrics()

        total_active = sum(w["active_time_min"] for w in all_workers)
        total_idle = sum(w["idle_time_min"] for w in all_workers)
        total_units = sum(w["total_units_produced"] for w in all_workers)

        avg_util = 0.0
        if all_workers:
            avg_util = round(sum(w["utilization_pct"] for w in all_workers) / len(all_workers), 1)

        active_hrs = total_active / 60
        avg_rate = round(total_units / active_hrs, 2) if active_hrs > 0 else 0.0

        total_events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        dates = conn.execute(
            "SELECT MIN(timestamp) as first, MAX(timestamp) as last FROM events"
        ).fetchone()

        return {
            "total_productive_time_min": round(total_active, 1),
            "total_idle_time_min": round(total_idle, 1),
            "total_production_count": total_units,
            "avg_production_rate_per_hour": avg_rate,
            "avg_worker_utilization_pct": avg_util,
            "worker_count": len(all_workers),
            "total_events_ingested": total_events,
            "data_from": dates["first"],
            "data_to": dates["last"],
        }


def clear_and_reseed(days_back=3):
    return clear_events_and_reseed(days_back)
