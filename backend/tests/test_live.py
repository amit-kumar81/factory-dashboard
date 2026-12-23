"""Runs on a fake Redis, or on a real one if TEST_REDIS_URL is set (its database is wiped)."""
import os
import time

import fakeredis
import pytest
import redis

import live as live_module
from limits import RedisLimiter
from live import LiveUpdates, connect
from main import create_app

EVENT = {"timestamp": "2026-01-15T10:00:00Z", "worker_id": "W1", "workstation_id": "S1",
         "event_type": "working", "confidence": 0.9}


@pytest.fixture
def make_redis():
    """Each call is a separate connection to the same server, as separate processes have."""
    url = os.getenv("TEST_REDIS_URL")
    if url:
        redis.Redis.from_url(url).flushdb()
        return lambda: redis.Redis.from_url(url)
    server = fakeredis.FakeServer()
    return lambda: fakeredis.FakeRedis(server=server)


@pytest.fixture
def broken_redis():
    return connect("redis://127.0.0.1:1")


def wait_for_change(messages):
    """Skip heartbeats until a change is announced."""
    for _ in range(20):
        if next(messages).startswith("event: changed"):
            return
    pytest.fail("No change was announced")


def follow(updates):
    """Open a stream and wait until it is really subscribed. Returns the message generator."""
    messages = updates.events(updates.open(), heartbeat=0.5)
    assert next(messages).startswith("event: ready")
    wait_for_change(messages)
    return messages


def test_an_event_stored_by_one_process_reaches_a_browser_on_another(tmp_path, auth, make_redis):
    url = f"sqlite:///{tmp_path / 'live.db'}"
    writer = create_app(url, "test-token", redis_client=make_redis()).test_client()
    messages = follow(LiveUpdates(make_redis()))

    assert writer.post("/events", json=EVENT, headers=auth).status_code == 201
    wait_for_change(messages)

    # A duplicate changes nothing, so only heartbeats follow.
    assert writer.post("/events", json=EVENT, headers=auth).status_code == 200
    assert [next(messages)[0] for _ in range(2)] == [":", ":"]

    assert writer.post("/seed", json={"days_back": 1}, headers=auth).status_code == 200
    wait_for_change(messages)


def test_a_burst_becomes_one_refresh(make_redis):
    updates = LiveUpdates(make_redis())
    stream = updates.open()
    for _ in range(50):
        updates._notify()
    assert stream.qsize() == 1


def test_streams_are_limited_and_a_closed_one_frees_its_place(make_redis):
    updates = LiveUpdates(make_redis(), max_streams=1)
    messages = updates.events(updates.open())
    next(messages)
    assert updates.open() is None
    messages.close()
    assert updates.open() is not None


def test_the_subscription_comes_back_after_redis_fails(make_redis, monkeypatch):
    monkeypatch.setattr(live_module, "RETRY_SECONDS", 0)

    class FlakyRedis:
        """The first subscription attempt fails, like a Redis that is restarting."""
        def __init__(self):
            self.real, self.failures = make_redis(), 1

        def pubsub(self):
            if self.failures:
                self.failures -= 1
                raise redis.ConnectionError("down")
            return self.real.pubsub()

    follow(LiveUpdates(FlakyRedis()))


def test_stream_route(tmp_path, make_redis):
    app = create_app(f"sqlite:///{tmp_path / 'live.db'}", redis_client=make_redis()).test_client()
    r = app.get("/stream", buffered=False)
    assert r.status_code == 200
    assert r.mimetype == "text/event-stream"
    assert next(iter(r.response)).startswith(b"event: ready")
    r.close()


def test_without_redis_the_browser_is_told_to_poll(client):
    assert client.get("/stream").status_code == 503


def test_writes_still_work_when_redis_is_down(tmp_path, auth, broken_redis):
    app = create_app(f"sqlite:///{tmp_path / 'live.db'}", "test-token",
                     redis_client=broken_redis).test_client()
    started = time.perf_counter()
    assert app.post("/events", json=EVENT, headers=auth).status_code == 201
    assert time.perf_counter() - started < 1  # the camera does not wait for Redis


def test_limit_is_shared_between_processes_and_expires(make_redis):
    now = [time.time()]
    a, b = (RedisLimiter(make_redis(), clock=lambda: now[0]) for _ in range(2))
    assert [a.allow("q", 2, 60), b.allow("q", 2, 60), a.allow("q", 2, 60)] == [True, True, False]
    server = make_redis()
    key, = server.keys("limit:q:*")
    assert 0 < server.ttl(key) <= 60
    now[0] += 60
    assert b.allow("q", 2, 60)


def test_limit_still_applies_when_redis_is_down(broken_redis):
    limiter = RedisLimiter(broken_redis)
    assert [limiter.allow("q", 1, 3600) for _ in range(2)] == [True, False]


def test_latest_status(client, auth):
    def w1():
        return next(w for w in client.get("/workers/now").json if w["worker_id"] == "W1")

    assert len(client.get("/workers/now").json) == 6
    newest = {**EVENT, "timestamp": "2030-01-01T10:00:00Z", "event_type": "idle"}
    client.post("/events", json=newest, headers=auth)
    assert w1() == {"worker_id": "W1", "name": "Arjun Sharma", "state": "idle",
                    "station": "Assembly Line A", "since": "2030-01-01T10:00:00Z"}

    # Neither an older event that arrives late nor a product count changes the status.
    client.post("/events", json={**EVENT, "timestamp": "2029-01-01T10:00:00Z"}, headers=auth)
    client.post("/events", json={**newest, "timestamp": "2030-01-01T11:00:00Z",
                                 "event_type": "product_count", "count": 3}, headers=auth)
    assert w1()["since"] == "2030-01-01T10:00:00Z"
