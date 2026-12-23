"""Request limits, so a public demo cannot run up the AI bill."""
import logging
import threading
import time

import redis

logger = logging.getLogger(__name__)


class MemoryLimiter:
    """Counts requests in fixed time windows, separately in each server process."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self._counts = {}

    def allow(self, name, limit, window_seconds):
        """Count one request against `name`. False once `limit` is passed in this window."""
        window = int(self._clock() // window_seconds)
        with self._lock:
            if len(self._counts) > 10_000:  # one entry per visitor, so do not grow forever
                self._counts.clear()
            started, count = self._counts.get(name, (window, 0))
            count = count + 1 if started == window else 1
            self._counts[name] = (window, count)
        return count <= limit


class RedisLimiter:
    """The same windows, shared by every process and kept across restarts."""

    def __init__(self, client, clock=time.time):
        self._redis = client
        self._clock = clock
        self._fallback = MemoryLimiter(clock)

    def allow(self, name, limit, window_seconds):
        key = f"limit:{name}:{int(self._clock() // window_seconds)}"
        try:
            # MULTI/EXEC, so a counter can never be left without an expiry.
            with self._redis.pipeline(transaction=True) as pipe:
                count, _ = pipe.incr(key).expire(key, window_seconds).execute()
        except redis.RedisError as exc:
            logger.warning("Redis is not answering, counting in memory: %s", exc)
            return self._fallback.allow(name, limit, window_seconds)
        return count <= limit
