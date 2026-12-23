"""What one batch does. The CI job "pipeline" covers the same path on a real Kafka."""
import json

import pytest

pytest.importorskip("confluent_kafka")

import database as db  # noqa: E402
from kafka_consumer import handle_batch  # noqa: E402
from kafka_topics import REJECTED  # noqa: E402
from main import create_app  # noqa: E402

GOOD = {"timestamp": "2026-01-15T10:00:00Z", "worker_id": "W1", "workstation_id": "S1",
        "event_type": "working", "confidence": 0.9}


class Message:
    def __init__(self, value, offset=0):
        self._value, self._offset = value, offset

    def value(self):
        return self._value

    def key(self):
        return b"W1"

    def topic(self):
        return "camera-events"

    def partition(self):
        return 2

    def offset(self):
        return self._offset


class FakeProducer:
    def __init__(self, unsent=0):
        self.sent, self.unsent = [], unsent

    def produce(self, topic, **message):
        self.sent.append((topic, message))

    def flush(self, _):
        return self.unsent


@pytest.fixture
def engine(tmp_path):
    url = f"sqlite:///{tmp_path / 'kafka.db'}"
    create_app(url)
    return db.make_engine(url)


def test_good_events_are_stored_and_bad_ones_are_passed_on_with_the_reason(engine):
    raw = [json.dumps(GOOD).encode(), b"not json", b"\xff\xfe", None,
           json.dumps({**GOOD, "worker_id": "W99"}).encode(), json.dumps(GOOD).encode()]
    producer = FakeProducer()
    assert handle_batch(engine, [Message(v, i) for i, v in enumerate(raw)], producer) == (1, 4)
    assert [m["value"] for _, m in producer.sent] == raw[1:5]
    topic, last = producer.sent[-1]
    assert topic == REJECTED
    assert last["headers"] == {"error": "Unknown worker_id: W99", "source": "camera-events/2/4"}


def test_reading_a_batch_again_changes_nothing(engine):
    batch = [Message(json.dumps(GOOD).encode())]
    assert handle_batch(engine, batch, FakeProducer()) == (1, 0)
    assert handle_batch(engine, batch, FakeProducer()) == (0, 0)


def test_a_batch_is_not_finished_until_its_rejects_are_safe(engine):
    with pytest.raises(RuntimeError):
        handle_batch(engine, [Message(b"{}")], FakeProducer(unsent=1))
