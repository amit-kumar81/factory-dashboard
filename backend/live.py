"""Tells open dashboards that new events have arrived.

The API runs as several processes, and the one that stores an event is rarely the one a
given browser is connected to. Redis pub/sub carries the news between them. The message
holds no data: browsers fetch the metrics again, so Postgres stays the only source of truth.
"""
import logging
import queue
import threading
import time

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

logger = logging.getLogger(__name__)

CHANNEL = "factory:changed"
HEARTBEAT_SECONDS = 5  # also how soon a closed browser gives up its place
MAX_STREAMS = 10  # per process; each open stream holds one of its threads
RETRY_SECONDS = 2


def connect(url):
    """A client that gives up quickly. By default it retries a failed call for seconds."""
    return redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=2,
                                health_check_interval=60, retry=Retry(NoBackoff(), 1))


class LiveUpdates:
    """One Redis subscription per process, shared by every browser connected to it."""

    def __init__(self, client, max_streams=MAX_STREAMS):
        self._redis = client
        self._max_streams = max_streams
        self._lock = threading.Lock()
        self._streams = set()
        self._news = threading.Event()
        self._running = set()

    def publish(self):
        """Announce new events without making the request that stored them wait for Redis."""
        with self._lock:
            self._start(self._announce)
        self._news.set()

    def _start(self, loop):
        """Threads start on first use, because they do not survive gunicorn's fork."""
        if loop.__name__ not in self._running:
            self._running.add(loop.__name__)
            threading.Thread(target=loop, daemon=True).start()

    def _announce(self):
        while True:
            self._news.wait()
            self._news.clear()  # before publishing, so later news is never lost
            try:
                self._redis.publish(CHANNEL, "1")
            except redis.RedisError as exc:
                # Dropped on purpose: the events are stored, and browsers that lose their
                # stream go back to polling.
                logger.warning("Could not announce new events: %s", exc)

    def open(self):
        """Register a browser. Returns its queue, or None when this process is full."""
        with self._lock:
            if len(self._streams) >= self._max_streams:
                return None
            # One slot: news that arrives while a browser is busy merges into one refresh.
            stream = queue.Queue(maxsize=1)
            self._streams.add(stream)
            self._start(self._listen)
            return stream

    def close(self, stream):
        with self._lock:
            self._streams.discard(stream)

    def events(self, stream, heartbeat=HEARTBEAT_SECONDS):
        """Server-sent events for one browser. Closing the generator frees its place."""
        try:
            yield "event: ready\ndata: 1\n\n"
            while True:
                try:
                    stream.get(timeout=heartbeat)
                    yield "event: changed\ndata: 1\n\n"
                except queue.Empty:
                    # Keeps proxies from closing the connection and detects closed browsers.
                    yield ": still here\n\n"
        finally:
            self.close(stream)

    def _notify(self):
        with self._lock:
            streams = list(self._streams)
        for stream in streams:
            try:
                stream.put_nowait(True)
            except queue.Full:
                pass

    def _listen(self):
        while True:
            try:
                with self._redis.pubsub() as subscription:
                    subscription.subscribe(CHANNEL)
                    while True:
                        message = subscription.get_message(timeout=30)
                        # "subscribe" confirms a new connection. News may have been missed
                        # before it, so browsers refresh then too.
                        if message and message["type"] in ("subscribe", "message"):
                            self._notify()
            except redis.RedisError as exc:
                logger.warning("Lost the Redis subscription, trying again: %s", exc)
                time.sleep(RETRY_SECONDS)
