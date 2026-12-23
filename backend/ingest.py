"""Checks and stores events. The HTTP API and the Kafka consumer both use this."""
import database as db
from models import EventIn


def store(engine, items):
    """Store the valid events in one transaction.

    Returns (new event count, errors by position). Storing an event again changes nothing.
    """
    rows, errors = [], []
    with engine.begin() as conn:
        worker_ids = {w["worker_id"] for w in db.list_workers(conn)}
        station_ids = {s["station_id"] for s in db.list_workstations(conn)}
        for i, item in enumerate(items):
            try:
                e = EventIn.from_json(item)
                if e.worker_id not in worker_ids:
                    raise ValueError(f"Unknown worker_id: {e.worker_id}")
                if e.workstation_id not in station_ids:
                    raise ValueError(f"Unknown workstation_id: {e.workstation_id}")
                rows.append(vars(e))
            except ValueError as exc:
                errors.append({"index": i, "error": str(exc)})
        return db.insert_events(conn, rows), errors
