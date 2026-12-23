"""Sends a burst of events through Kafka and checks that every one arrives exactly once.

    python kafka_loadtest.py [events]

One in 10 events is sent twice and one in 100 is broken. It adds the events to whatever
database it is pointed at, so run it in a separate Compose project (see the README).
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone

from confluent_kafka import Consumer, Producer, TopicPartition
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

import database as db
from kafka_topics import BOOTSTRAP, EVENTS, REJECTED, create_topics
from seed import WORKERS

TIMEOUT_SECONDS = 180
START = datetime(2000, 1, 1, tzinfo=timezone.utc)  # far from any other data


def send(count):
    """Returns (messages sent, broken ones)."""
    producer = Producer({"bootstrap.servers": BOOTSTRAP, "enable.idempotence": True,
                         "linger.ms": 20, "queue.buffering.max.messages": 1_000_000})
    failures = []

    def note(error, _):
        if error:
            failures.append(error)

    sent = broken = 0
    for i in range(count):
        worker_id = WORKERS[i % len(WORKERS)]["worker_id"]
        event = {"timestamp": (START + timedelta(milliseconds=i)).isoformat(),
                 "worker_id": worker_id, "workstation_id": "S1", "event_type": "product_count",
                 "confidence": 0.9, "count": 1}
        values = [json.dumps(event)] * (2 if i % 10 == 0 else 1)
        if i % 100 == 0:
            values.append(json.dumps({**event, "worker_id": "W999"}))
            broken += 1
        for value in values:
            producer.produce(EVENTS, key=worker_id, value=value, on_delivery=note)
            sent += 1
        producer.poll(0)
    if producer.flush(60) or failures:
        sys.exit(f"Kafka did not accept every message: {failures[:1]}")
    return sent, broken


def rejected_so_far():
    consumer = Consumer({"bootstrap.servers": BOOTSTRAP, "group.id": "loadtest"})
    try:
        return consumer.get_watermark_offsets(TopicPartition(REJECTED, 0), timeout=10)[1]
    finally:
        consumer.close()


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
    create_topics()
    engine = db.make_engine()
    in_test = db.events.c.timestamp < START + timedelta(days=1)

    def stored():
        try:
            with engine.connect() as conn:
                return conn.scalar(select(func.count()).select_from(db.events).where(in_test))
        except OperationalError:
            return -1  # restarting the database during the test is allowed

    if stored():
        sys.exit("This database already holds load test events. Start from a new Compose project.")
    rejected_before = rejected_so_far()

    started = time.perf_counter()
    sent, broken = send(count)
    print(f"sent {sent} messages in {time.perf_counter() - started:.1f} s", flush=True)
    while (found := stored()) < count:
        if time.perf_counter() - started > TIMEOUT_SECONDS:
            sys.exit(f"FAILED: only {found} of {count} events arrived")
        time.sleep(0.2)
    seconds = time.perf_counter() - started
    print(f"all stored after {seconds:.1f} s: {sent / seconds:.0f} messages per second")

    # Leave time for anything extra to show up.
    time.sleep(3)
    found, rejected = stored(), rejected_so_far() - rejected_before
    print(f"stored {found} of {count} different events, rejected {rejected} of {broken} broken ones")
    # A consumer that dies between two steps may hand over the same rejects again.
    if found != count or rejected < broken:
        sys.exit("FAILED: the counts do not match")
    print("OK")


if __name__ == "__main__":
    main()
