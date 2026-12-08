"""
Per-user request limits and safe retries, kept in memory.

Designed for ONE backend process (a single free-tier instance). With
several processes or instances, each one would keep its own counts and
its own results; that would need a shared store such as the database.
Everything here is lost on restart, which is acceptable for its purpose.

- RateLimiter: at most `limit` requests per user in a sliding window.
- IdempotencyStore: remembers the result of a triage request for a while,
  keyed by (user, request_id). If the browser retries the same request
  (for example after a timeout), the saved result is returned instead of
  creating a second ticket.
"""

import hashlib
import math
import threading
import time
from collections import OrderedDict, deque


class RateLimiter:

    def __init__(self, limit: int, window_seconds: float, clock=time.monotonic):
        self.limit = limit
        self.window_seconds = window_seconds
        self.clock = clock
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> int | None:
        """
        Record one request for `key`. Returns None if it is allowed, or
        the number of seconds to wait if the limit has been reached
        (a refused request is not counted).
        """

        now = self.clock()

        with self._lock:
            hits = self._hits.setdefault(key, deque())

            while hits and hits[0] <= now - self.window_seconds:
                hits.popleft()

            if len(hits) >= self.limit:
                return max(1, math.ceil(hits[0] + self.window_seconds - now))

            hits.append(now)
            return None

    def reset(self):
        with self._lock:
            self._hits.clear()


def request_fingerprint(*parts) -> str:
    """A hash of the request content (the content itself is not kept)."""

    return hashlib.sha256(repr(parts).encode("utf-8")).hexdigest()


class IdempotencyStore:

    NEW = "new"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    MISMATCH = "mismatch"

    def __init__(self, ttl_seconds: float = 600, max_entries: int = 1000,
                 clock=time.monotonic):
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self.clock = clock
        self._entries: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def _drop_expired(self, now: float):
        for key in [k for k, entry in self._entries.items()
                    if entry["expires"] <= now]:
            del self._entries[key]

    def begin(self, key, fingerprint: str):
        """
        Start a request. Returns (state, result):
        - (NEW, None):         go ahead, then call complete() or abandon()
        - (IN_PROGRESS, None): the same request is still running
        - (DONE, result):      it already finished: reuse its result
        - (MISMATCH, None):    this key was used for a different request
        """

        now = self.clock()

        with self._lock:
            self._drop_expired(now)
            entry = self._entries.get(key)

            if entry is not None:
                if entry["fingerprint"] != fingerprint:
                    return self.MISMATCH, None
                return entry["state"], entry["result"]

            # Keep memory bounded: forget the oldest entries first
            while len(self._entries) >= self.max_entries:
                self._entries.popitem(last=False)

            self._entries[key] = {
                "state": self.IN_PROGRESS,
                "fingerprint": fingerprint,
                "result": None,
                "expires": now + self.ttl_seconds,
            }
            return self.NEW, None

    def complete(self, key, result):
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                entry["state"] = self.DONE
                entry["result"] = result
                entry["expires"] = self.clock() + self.ttl_seconds

    def abandon(self, key):
        """The request failed: allow it to be tried again."""

        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry["state"] == self.IN_PROGRESS:
                del self._entries[key]

    def reset(self):
        with self._lock:
            self._entries.clear()
