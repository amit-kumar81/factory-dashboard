"""Kafka settings shared by the cameras, the consumer and the load test."""
import os

from confluent_kafka import KafkaError, KafkaException
from confluent_kafka.admin import AdminClient, NewTopic

BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
EVENTS = "camera-events"
REJECTED = "camera-events-rejected"
GROUP = "event-writer"
PARTITIONS = 3  # the most consumers that can share the work


def create_topics():
    admin = AdminClient({"bootstrap.servers": BOOTSTRAP})
    wanted = [NewTopic(EVENTS, PARTITIONS, 1), NewTopic(REJECTED, 1, 1)]
    for result in admin.create_topics(wanted).values():
        try:
            result.result()
        except KafkaException as exc:
            if exc.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise
