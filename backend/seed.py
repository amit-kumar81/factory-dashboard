"""Simulated data. There is no real camera or vision model behind this project."""
import random
from datetime import timedelta

from database import add_reference_data, delete_events, has_events, insert_events, utc_now

WORKERS = [
    {"worker_id": "W1", "name": "Arjun Sharma"},
    {"worker_id": "W2", "name": "Priya Nair"},
    {"worker_id": "W3", "name": "Rahul Verma"},
    {"worker_id": "W4", "name": "Sneha Pillai"},
    {"worker_id": "W5", "name": "Kiran Desai"},
    {"worker_id": "W6", "name": "Meera Iyer"},
]

WORKSTATIONS = [
    {"station_id": "S1", "name": "Assembly Line A", "station_type": "assembly"},
    {"station_id": "S2", "name": "Welding Bay", "station_type": "welding"},
    {"station_id": "S3", "name": "Painting Booth", "station_type": "painting"},
    {"station_id": "S4", "name": "Quality Control", "station_type": "qc"},
    {"station_id": "S5", "name": "Packaging Zone", "station_type": "packaging"},
    {"station_id": "S6", "name": "Assembly Line B", "station_type": "assembly"},
]


def generate_events(days_back, now):
    rng = random.Random(42)  # fixed seed, so the demo looks the same every time
    rows = []

    def add(ts, worker_id, station_id, event_type, confidence, count=0):
        rows.append({
            "timestamp": ts, "worker_id": worker_id, "workstation_id": station_id,
            "event_type": event_type, "confidence": round(confidence, 2), "count": count,
        })

    for day_offset in range(days_back, 0, -1):
        shift_start = now.replace(hour=8, minute=0, second=0, microsecond=0) - timedelta(days=day_offset)
        for worker in WORKERS:
            wid = worker["worker_id"]
            station = rng.choice(WORKSTATIONS)["station_id"]
            current = shift_start
            while current < shift_start + timedelta(hours=8):
                r = rng.random()
                if r < 0.65:
                    state, minutes = "working", rng.randint(10, 45)
                elif r < 0.85:
                    state, minutes = "idle", rng.randint(5, 20)
                else:
                    state, minutes = "absent", rng.randint(5, 15)
                end = current + timedelta(minutes=minutes)
                add(current, wid, station, state, rng.uniform(0.72, 0.99))

                if state == "working":
                    made_at = current + timedelta(minutes=rng.randint(2, 8))
                    while made_at < end:
                        units = rng.randint(1, 5)
                        add(made_at, wid, station, "product_count", rng.uniform(0.80, 0.99), units)
                        made_at += timedelta(minutes=rng.randint(5, 15))
                current = end
    return rows


def seed_if_empty(engine, days_back=3):
    with engine.begin() as conn:
        add_reference_data(conn, WORKERS, WORKSTATIONS)
        if not has_events(conn):
            insert_events(conn, generate_events(days_back, utc_now()))


def reseed(engine, days_back):
    """Replace all events in one transaction, so a failure keeps the old data."""
    with engine.begin() as conn:
        delete_events(conn)
        return insert_events(conn, generate_events(days_back, utc_now()))
