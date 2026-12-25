"""How many of a run's recorded checkouts failed in each minute, for the live signals.

A checkout worker appends one JSON line per order, about 1 MB a minute while checkout is healthy, so
the file's last 256 KB holds less than a minute and the whole file is too long to read on every
poll. Each
file is counted once and then only as it grows: a count remembers where it stopped, always at a
whole line, and the totals of the minutes still shown.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime

from workshop_backend.workspace_files import PARTICIPANT_FILE_FLAGS, Linked, Refused

MINUTE = 60
CHUNK = 1 << 20
#: How far back the first read of a file starts: more than 15 healthy minutes of an event's
#: orders (2,856 in one minute, about 330 bytes each, on the 25 December 2026 test event).
FIRST_BYTES = 32 << 20
#: How much of a file's start must read the same for its count to carry on: an inode can be
#: reused by a new file. The first line is the launch's ``process_start``, which names its run.
HEAD_BYTES = 4096
#: Files whose counts are remembered; more than this starts the memory over.
MAX_FILES = 64

Instant = Callable[[object], datetime | None]
#: A minute's checkouts, by the minute since the epoch: how many failed, and how many ended.
Minutes = dict[int, tuple[int, int]]


@dataclass
class Count:
    """One file's count: the next byte to read, the digest of its start, and its minutes."""

    offset: int = 0
    head: bytes = b""
    minutes: Minutes = field(default_factory=dict)


COUNTS: dict[tuple[int, int, int, str], Count] = {}
LOCK = threading.Lock()


def checkout_minute(line: bytes, instant: Instant) -> tuple[int, bool] | None:
    """The minute a recorded checkout ended in and whether it failed; None for any other line."""
    try:
        row = json.loads(line)
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(row, dict) or row.get("type") != "checkout":
        return None
    if row.get("outcome") not in ("COMMITTED", "ERROR"):
        return None
    ended = instant(row.get("finished_at") or row.get("started_at"))
    return (int(ended.timestamp()) // MINUTE, row["outcome"] == "ERROR") if ended else None


def whole_lines(handle: int, start: int, size: int) -> Iterator[tuple[list[bytes], int]]:
    """The file's whole lines from ``start`` to ``size``, a chunk at a time, each with the offset
    after it. A last line still being written is left for the next read, and a line longer than
    a chunk, which no worker writes, ends the reading."""
    while start < size:
        data = os.pread(handle, min(CHUNK, size - start), start)
        end = data.rfind(b"\n")
        if end < 0:
            return
        start += end + 1
        yield data[:end].split(b"\n"), start


def head_digest(handle: int, length: int) -> bytes:
    return hashlib.sha256(os.pread(handle, min(HEAD_BYTES, length), 0)).digest()


def first_count(handle: int, size: int) -> Count:
    """A new count, starting at the first whole line of the file's last ``FIRST_BYTES``."""
    start = max(0, size - FIRST_BYTES)
    if start:
        start += os.pread(handle, CHUNK, start).find(b"\n") + 1
    return Count(offset=start)


def advance(count: Count, handle: int, size: int, oldest: int, instant: Instant) -> None:
    """Counts what was appended since the last read, and forgets the minutes before ``oldest``."""
    # A first read that starts inside the file starts inside a minute: that one is not whole.
    cut = count.offset > 0 and not count.head
    partial: int | None = None
    for lines, offset in whole_lines(handle, count.offset, size):
        for found in (checkout_minute(line, instant) for line in lines):
            if found is None:
                continue
            minute, failed = found
            if cut and partial is None:
                partial = minute
            before = count.minutes.get(minute, (0, 0))
            count.minutes[minute] = (before[0] + failed, before[1] + 1)
        count.offset = offset
    count.minutes = {
        minute: total
        for minute, total in count.minutes.items()
        if minute >= oldest and minute != partial
    }
    count.head = head_digest(handle, count.offset)


def order_minutes(folder: int, name: str, oldest: int, instant: Instant) -> Minutes:
    """The checkouts one events file records, by minute, from the minute ``oldest`` on. Empty
    before the worker created the file.

    Raises:
        Refused: The file is a link, not a regular file or unreadable.
    """
    try:
        handle = os.open(name, PARTICIPANT_FILE_FLAGS, dir_fd=folder)
    except FileNotFoundError:
        return {}
    except OSError:
        raise Refused from None
    try:
        status = os.fstat(handle)
        if not stat.S_ISREG(status.st_mode):
            raise Refused
        if status.st_nlink > 1:  # 0: replaced since it was opened, no link
            raise Linked
        place = os.fstat(folder)
        identity = (place.st_dev, place.st_ino, status.st_ino, name)
        with LOCK:
            # Read again here: a poll that waited would hold an older size than the count's.
            size = os.fstat(handle).st_size
            count = COUNTS.get(identity)
            if (
                count is None
                or count.offset > size
                or head_digest(handle, count.offset) != count.head
            ):
                count = first_count(handle, size)
            advance(count, handle, size, oldest, instant)
            if len(COUNTS) >= MAX_FILES and identity not in COUNTS:
                COUNTS.clear()
            COUNTS[identity] = count
            return dict(count.minutes)
    except OSError:
        raise Refused from None
    finally:
        os.close(handle)


def add_minutes(counts: list[Minutes]) -> Minutes:
    """Several files' counts as one: a service launched twice wrote two."""
    total: Minutes = {}
    for minutes in counts:
        for minute, (failed, ended) in minutes.items():
            before = total.get(minute, (0, 0))
            total[minute] = (before[0] + failed, before[1] + ended)
    return total
