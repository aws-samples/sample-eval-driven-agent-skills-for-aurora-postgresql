"""Process-local admission limits for database calls and event streams."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field


class RequestLimited(RuntimeError):
    """The current request exceeded a configured rate or concurrency bound."""

    def __init__(self, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after


class RequestLimiter:
    """Bound concurrent work and starts within a sliding one-minute window."""

    WINDOW_SECONDS = 60.0

    def __init__(
        self,
        *,
        label: str,
        max_concurrent: int,
        max_per_minute: int,
        clock: Callable[[], float] = time.monotonic,
    ):
        if max_concurrent < 0 or max_per_minute < 0:
            raise ValueError("request limits must be non-negative")
        self.label = label
        self.max_concurrent = max_concurrent
        self.max_per_minute = max_per_minute
        self._clock = clock
        self._lock = threading.Lock()
        self._active = 0
        self._starts: deque[float] = deque()

    @property
    def active(self) -> int:
        with self._lock:
            return self._active

    def acquire(self) -> None:
        """Reserve one slot, or raise without changing limiter state."""
        with self._lock:
            now = self._clock()
            self._prune(now)
            if self.max_per_minute and len(self._starts) >= self.max_per_minute:
                oldest = self._starts[0]
                retry_after = max(1, int(self.WINDOW_SECONDS - (now - oldest)) + 1)
                raise RequestLimited(
                    f"Too many {self.label} requests. Wait before retrying.",
                    retry_after=retry_after,
                )
            if self.max_concurrent and self._active >= self.max_concurrent:
                raise RequestLimited(f"Too many concurrent {self.label} requests.")
            self._active += 1
            if self.max_per_minute:
                self._starts.append(now)

    def release(self) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)

    def _prune(self, now: float) -> None:
        cutoff = now - self.WINDOW_SECONDS
        while self._starts and self._starts[0] <= cutoff:
            self._starts.popleft()


@dataclass
class _SubjectWindow:
    active: int = 0
    starts: deque[float] = field(default_factory=deque)
    last_seen: float = 0.0


class PartitionedRequestLimiter:
    """Apply caller-isolated and process-wide admission bounds atomically."""

    WINDOW_SECONDS = 60.0

    def __init__(
        self,
        *,
        label: str,
        global_max_concurrent: int,
        global_max_per_minute: int,
        subject_max_concurrent: int,
        subject_max_per_minute: int,
        max_subjects: int = 1024,
        clock: Callable[[], float] = time.monotonic,
    ):
        limits = (
            global_max_concurrent,
            global_max_per_minute,
            subject_max_concurrent,
            subject_max_per_minute,
        )
        if any(value < 0 for value in limits):
            raise ValueError("request limits must be non-negative")
        if max_subjects <= 0:
            raise ValueError("max_subjects must be positive")
        self.label = label
        self.global_max_concurrent = global_max_concurrent
        self.global_max_per_minute = global_max_per_minute
        self.subject_max_concurrent = subject_max_concurrent
        self.subject_max_per_minute = subject_max_per_minute
        self._subject_limits_enabled = bool(subject_max_concurrent or subject_max_per_minute)
        self.max_subjects = max_subjects
        self._clock = clock
        self._lock = threading.Lock()
        self._active = 0
        self._starts: deque[float] = deque()
        self._subjects: dict[str, _SubjectWindow] = {}

    @property
    def active(self) -> int:
        with self._lock:
            return self._active

    @property
    def subject_count(self) -> int:
        with self._lock:
            self._prune(self._clock())
            return len(self._subjects)

    def active_for(self, subject: str) -> int:
        with self._lock:
            state = self._subjects.get(subject)
            return state.active if state else 0

    def acquire(self, subject: str) -> None:
        """Reserve one caller and global slot, or leave both unchanged."""
        if not subject:
            raise ValueError("subject must not be empty")
        with self._lock:
            now = self._clock()
            self._prune(now)
            state = self._subjects.get(subject)
            if state is not None:
                if self.subject_max_per_minute and len(state.starts) >= self.subject_max_per_minute:
                    raise RequestLimited(
                        f"Too many {self.label} requests for this caller. Wait before retrying.",
                        retry_after=self._retry_after(state.starts[0], now),
                    )
                if self.subject_max_concurrent and state.active >= self.subject_max_concurrent:
                    raise RequestLimited(
                        f"Too many concurrent {self.label} requests for this caller."
                    )
            if self.global_max_per_minute and len(self._starts) >= self.global_max_per_minute:
                raise RequestLimited(
                    f"Too many {self.label} requests overall. Wait before retrying.",
                    retry_after=self._retry_after(self._starts[0], now),
                )
            if self.global_max_concurrent and self._active >= self.global_max_concurrent:
                raise RequestLimited(f"Too many concurrent {self.label} requests overall.")
            if not self._subject_limits_enabled:
                self._active += 1
                if self.global_max_per_minute:
                    self._starts.append(now)
                return
            if state is None:
                if len(self._subjects) >= self.max_subjects:
                    raise RequestLimited(
                        f"Too many distinct {self.label} callers. Wait before retrying.",
                        retry_after=self._subject_registry_retry_after(now),
                    )
                state = _SubjectWindow(last_seen=now)
                self._subjects[subject] = state

            state.active += 1
            state.last_seen = now
            self._active += 1
            if self.subject_max_per_minute:
                state.starts.append(now)
            if self.global_max_per_minute:
                self._starts.append(now)

    def release(self, subject: str) -> None:
        with self._lock:
            if not self._subject_limits_enabled:
                self._active = max(0, self._active - 1)
                return
            state = self._subjects.get(subject)
            if state is None or state.active == 0:
                return
            state.active -= 1
            state.last_seen = self._clock()
            self._active = max(0, self._active - 1)

    def _prune(self, now: float) -> None:
        cutoff = now - self.WINDOW_SECONDS
        while self._starts and self._starts[0] <= cutoff:
            self._starts.popleft()
        expired: list[str] = []
        for subject, state in self._subjects.items():
            while state.starts and state.starts[0] <= cutoff:
                state.starts.popleft()
            if state.active == 0 and not state.starts and state.last_seen <= cutoff:
                expired.append(subject)
        for subject in expired:
            del self._subjects[subject]

    def _subject_registry_retry_after(self, now: float) -> int | None:
        retry_after: list[int] = []
        for state in self._subjects.values():
            if state.active:
                continue
            expiry_anchor = state.last_seen
            if state.starts:
                expiry_anchor = max(expiry_anchor, state.starts[-1])
            retry_after.append(self._retry_after(expiry_anchor, now))
        return min(retry_after) if retry_after else None

    def _retry_after(self, oldest: float, now: float) -> int:
        return max(1, int(self.WINDOW_SECONDS - (now - oldest)) + 1)
