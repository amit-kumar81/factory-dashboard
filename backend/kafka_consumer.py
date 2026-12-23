"""Moves events from Kafka to the database.

The order of work is what keeps events from being lost: store the batch, hand rejected
events to their own topic, and only then tell Kafka the batch is done. A crash in between
means the batch is read again, and the database ignores the events it already has.

Any fault it cannot fix (database or Kafka down) stops the process. Docker starts it again
and it continues from the last finished batch.
"""
import json
import logging
import os
import signal

from confluent_kafka import Consumer, KafkaException, Producer

import database as db
import ingest
from kafka_topics import BOOTSTRAP, EVENTS, GROUP, REJECTED, create_topics
from live import LiveUpdates, connect

logger = logging.getLogger(__name__)

BATCH = 1000


def decode(value):
    """The JSON in a message, or None, which validation then rejects."""
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def handle_batch(engine, messages, producer):
    """Store the good events and pass on the bad ones. Returns (new events, rejected)."""
    inserted, errors = ingest.store(engine, [decode(m.value()) for m in messages])
    for e in errors:
        m = messages[e["index"]]
        producer.produce(REJECTED, key=m.key(), value=m.value(), on_delivery=_raise_if_lost, headers={
            "error": e["error"], "source": f"{m.topic()}/{m.partition()}/{m.offset()}"})
    if errors and producer.flush(30):
        raise RuntimeError("Kafka did not accept the rejected events")
    return inserted, len(errors)


def _raise_if_lost(error, _):
    if error:
        raise KafkaException(error)


def run():
    create_topics()
    engine = db.make_engine()
    live = LiveUpdates(connect(os.environ["REDIS_URL"])) if os.getenv("REDIS_URL") else None
    producer = Producer({"bootstrap.servers": BOOTSTRAP, "enable.idempotence": True})
    consumer = Consumer({
        "bootstrap.servers": BOOTSTRAP,
        "group.id": GROUP,
        "enable.auto.commit": False,
        "auto.offset.reset": "earliest",
        "session.timeout.ms": 10000,  # how soon the others take over from a dead consumer
    })
    running = True

    def stop(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    consumer.subscribe([EVENTS])
    logger.info("Waiting for events")
    try:
        while running:
            batch = consumer.consume(BATCH, timeout=0.5)
            for m in batch:
                if m.error():
                    raise KafkaException(m.error())
            if not batch:
                continue
            inserted, rejected = handle_batch(engine, batch, producer)
            consumer.commit(asynchronous=False)
            if inserted and live:
                live.publish()
            logger.info("%s read, %s new, %s rejected", len(batch), inserted, rejected)
    finally:
        consumer.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
