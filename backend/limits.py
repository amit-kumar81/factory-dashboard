"""Request limits, so a public demo cannot run up the AI bill."""
import threading
import time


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
            started, count = self._counts.get(name, (window, 0))
            count = count + 1 if started == window else 1
            self._counts[name] = (window, count)
        return count <= limit
