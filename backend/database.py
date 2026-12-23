"""Tables and queries. Runs on Postgres, or on a SQLite file for quick local work."""
import os
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Integer, MetaData,
    String, Table, UniqueConstraint, create_engine, delete, event, func, select,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.types import TypeDecorator

from models import STATE_TYPES

DEFAULT_URL = "sqlite:///factory_dev.db"


class UtcDateTime(TypeDecorator):
    """SQLite drops time zones, so put UTC back when reading."""
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


metadata = MetaData()

workers = Table(
    "workers", metadata,
    Column("worker_id", String(32), primary_key=True),
    Column("name", String(100), nullable=False),
)

workstations = Table(
    "workstations", metadata,
    Column("station_id", String(32), primary_key=True),
    Column("name", String(100), nullable=False),
    Column("station_type", String(32), nullable=False),
)

events = Table(
    "events", metadata,
    Column("id", Integer, primary_key=True),
    Column("timestamp", UtcDateTime, nullable=False),
    Column("worker_id", ForeignKey("workers.worker_id"), nullable=False),
    Column("workstation_id", ForeignKey("workstations.station_id"), nullable=False),
    Column("event_type", String(20), nullable=False),
    Column("confidence", Float, nullable=False),
    Column("count", Integer, nullable=False),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    # Makes retries safe: the same event sent twice is stored once.
    UniqueConstraint("timestamp", "worker_id", "workstation_id", "event_type",
                     name="uq_event"),
    CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_confidence"),
    CheckConstraint("count >= 0", name="ck_count"),
    Index("idx_events_worker_time", "worker_id", "timestamp"),
    Index("idx_events_station_time", "workstation_id", "timestamp"),
)


def make_engine(url=None):
    url = url or os.getenv("DATABASE_URL") or DEFAULT_URL
    # Hosts hand out postgres:// or postgresql://; name the driver explicitly.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    # pool_pre_ping replaces connections the host closed while it was idle.
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
    return engine


def _insert_ignore(conn, table):
    dialect = postgresql if conn.dialect.name == "postgresql" else sqlite
    return dialect.insert(table).on_conflict_do_nothing()


def insert_events(conn, rows, chunk=1000):
    """Insert event dicts, skipping duplicates. Returns how many were new."""
    inserted = 0
    for i in range(0, len(rows), chunk):
        stmt = _insert_ignore(conn, events).values(rows[i:i + chunk]).returning(events.c.id)
        inserted += len(conn.execute(stmt).all())
    return inserted


def add_reference_data(conn, worker_rows, station_rows):
    conn.execute(_insert_ignore(conn, workers), worker_rows)
    conn.execute(_insert_ignore(conn, workstations), station_rows)


def list_workers(conn):
    return [dict(r) for r in conn.execute(select(workers).order_by(workers.c.worker_id)).mappings()]


def list_workstations(conn):
    return [dict(r) for r in conn.execute(
        select(workstations).order_by(workstations.c.station_id)).mappings()]


def load_events(conn):
    """The columns the metrics need, for every event, in one query."""
    stmt = select(
        events.c.timestamp, events.c.worker_id, events.c.workstation_id,
        events.c.event_type, events.c.count,
    ).order_by(events.c.timestamp, events.c.id)
    return [dict(r) for r in conn.execute(stmt).mappings()]


def latest_states(conn):
    """Each worker's most recent state event."""
    is_state = events.c.event_type.in_(sorted(STATE_TYPES))
    newest = (select(events.c.worker_id, func.max(events.c.timestamp).label("timestamp"))
              .where(is_state).group_by(events.c.worker_id).subquery())
    stmt = (
        select(workers.c.worker_id, workers.c.name, events.c.event_type.label("state"),
               workstations.c.name.label("station"), events.c.timestamp.label("since"))
        .join_from(events, newest, (events.c.worker_id == newest.c.worker_id)
                   & (events.c.timestamp == newest.c.timestamp))
        .join(workers, workers.c.worker_id == events.c.worker_id)
        .join(workstations, workstations.c.station_id == events.c.workstation_id)
        .where(is_state)
        .order_by(workers.c.worker_id, events.c.id.desc())
    )
    # Two cameras can report the same worker at the same moment. Keep the later arrival.
    by_worker = {}
    for r in conn.execute(stmt).mappings():
        by_worker.setdefault(r["worker_id"], dict(r))
    return list(by_worker.values())


def list_events(conn, limit, offset, worker_id=None, workstation_id=None):
    stmt = select(events).order_by(events.c.timestamp.desc(), events.c.id.desc())
    if worker_id:
        stmt = stmt.where(events.c.worker_id == worker_id)
    if workstation_id:
        stmt = stmt.where(events.c.workstation_id == workstation_id)
    return [dict(r) for r in conn.execute(stmt.limit(limit).offset(offset)).mappings()]


def has_events(conn):
    return conn.execute(select(events.c.id).limit(1)).first() is not None


def delete_events(conn):
    conn.execute(delete(events))


def utc_now():
    return datetime.now(tz=timezone.utc)
