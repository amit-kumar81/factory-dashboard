"""Simulated cameras that send live events to Kafka until stopped.

Real networks repeat and damage messages, so some are sent twice and some are broken.
"""
import json
import logging
import random
import time

from confluent_kafka import Producer

from database import utc_now
from kafka_topics import BOOTSTRAP, EVENTS, create_topics
from seed import WORKERS, WORKSTATIONS

logger = logging.getLogger(__name__)

DUPLICATE_RATE = 0.05
BROKEN_RATE = 0.01


def next_event(rng, worker_id, station_id, now):
    kind = rng.choices(["working", "idle", "absent", "product_count"], [45, 12, 5, 38])[0]
    return {
        "timestamp": now.isoformat(),
        "worker_id": worker_id,
        "workstation_id": station_id,
        "event_type": kind,
        "confidence": round(rng.uniform(0.75, 0.99), 2),
        "count": rng.randint(1, 5) if kind == "product_count" else 0,
    }


def run():
    rng = random.Random()
    create_topics()
    producer = Producer({"bootstrap.servers": BOOTSTRAP, "enable.idempotence": True})
    places = {w["worker_id"]: rng.choice(WORKSTATIONS)["station_id"] for w in WORKERS}
    logger.info("Sending events for %s workers", len(places))
    while True:
        worker_id = rng.choice(list(places))
        event = next_event(rng, worker_id, places[worker_id], utc_now())
        if rng.random() < BROKEN_RATE:
            event["confidence"] = 7
        copies = 2 if rng.random() < DUPLICATE_RATE else 1
        for _ in range(copies):
            # The key keeps one worker's events in one partition, so they stay in order.
            producer.produce(EVENTS, key=worker_id, value=json.dumps(event))
        producer.poll(0)
        time.sleep(rng.uniform(0.5, 1.5))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
