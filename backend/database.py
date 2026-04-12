import sqlite3
import os
import random
from datetime import datetime, timedelta, timezone

DB_PATH = os.getenv("DB_PATH", "/app/data/factory.db")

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

EVENT_TYPES = ["working", "idle", "absent", "product_count"]


def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS workers (
                worker_id TEXT PRIMARY KEY,
                name      TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS workstations (
                station_id   TEXT PRIMARY KEY,
                name         TEXT NOT NULL,
                station_type TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS events (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp      TEXT    NOT NULL,
                worker_id      TEXT    NOT NULL,
                workstation_id TEXT    NOT NULL,
                event_type     TEXT    NOT NULL,
                confidence     REAL    NOT NULL DEFAULT 1.0,
                count          INTEGER NOT NULL DEFAULT 0,
                created_at     TEXT    NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (worker_id)      REFERENCES workers(worker_id),
                FOREIGN KEY (workstation_id) REFERENCES workstations(station_id),
                UNIQUE (timestamp, worker_id, workstation_id, event_type)
            );

            CREATE INDEX IF NOT EXISTS idx_events_worker    ON events(worker_id);
            CREATE INDEX IF NOT EXISTS idx_events_station   ON events(workstation_id);
            CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events(timestamp);
        """)


def seed_data(days_back=3):
    with get_conn() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO workers VALUES (:worker_id, :name)", WORKERS
        )
        conn.executemany(
            "INSERT OR IGNORE INTO workstations VALUES (:station_id, :name, :station_type)",
            WORKSTATIONS,
        )
        count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        if count == 0:
            _generate_events(conn, days_back)


def clear_events_and_reseed(days_back=3):
    with get_conn() as conn:
        conn.execute("DELETE FROM events")
        return _generate_events(conn, days_back)


def _generate_events(conn, days_back=3):
    random.seed(42)
    now = datetime.now(tz=timezone.utc).replace(microsecond=0)
    events = []

    for day_offset in range(days_back, 0, -1):
        shift_start = now.replace(hour=8, minute=0, second=0) - timedelta(days=day_offset)

        for worker in WORKERS:
            wid = worker["worker_id"]
            primary_station = random.choice(WORKSTATIONS)["station_id"]
            current_time = shift_start

            while current_time < shift_start + timedelta(hours=8):
                r = random.random()
                if r < 0.65:
                    block_type = "working"
                    duration = timedelta(minutes=random.randint(10, 45))
                elif r < 0.85:
                    block_type = "idle"
                    duration = timedelta(minutes=random.randint(5, 20))
                else:
                    block_type = "absent"
                    duration = timedelta(minutes=random.randint(5, 15))

                station = primary_station
                confidence = round(random.uniform(0.72, 0.99), 2)

                events.append((
                    current_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    wid, station, block_type, confidence, 0
                ))

                if block_type == "working":
                    pc_time = current_time + timedelta(minutes=random.randint(2, 8))
                    while pc_time < current_time + duration:
                        units = random.randint(1, 5)
                        events.append((
                            pc_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                            wid, station, "product_count",
                            round(random.uniform(0.80, 0.99), 2),
                            units
                        ))
                        pc_time += timedelta(minutes=random.randint(5, 15))

                current_time += duration

    conn.executemany(
        """INSERT OR IGNORE INTO events
           (timestamp, worker_id, workstation_id, event_type, confidence, count)
           VALUES (?,?,?,?,?,?)""",
        events,
    )
    return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
