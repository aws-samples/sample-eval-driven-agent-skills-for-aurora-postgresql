"""What was true at the moment ``prepare`` failed.

Why this exists
---------------

One ``prepare`` failed once, and the only evidence that survived was a truncated
``CONTEXT: PL/pgSQL function inline_code_block line 3 at SQL statement`` - because the
diagnostic was piped through ``tail -1``, which threw away the actual error and kept the
context line. Nine attempts to reproduce it across two configurations did not.

A one-in-N reset failure is exactly the kind that becomes painful with two hundred
participants, and the wrong response is a blind retry: that converts a diagnosable fault into
an intermittent slowdown nobody ever explains. So instead of guessing, the next occurrence
captures what a diagnosis needs:

* the full PostgreSQL error, never truncated
* which phase it was in, and which statement inside the restore block
* what else was connected, and whether any of it was the workshop's own
* what was waiting on what
* whether the session release had completed before the restore started

The restore is one ``DO`` block, so the server reports a *line number* inside it rather than a
statement. :func:`statement_at_line` maps that back to the SQL, which is the difference between
"line 3 failed" and "the ``TRUNCATE checkout_attempts`` failed".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

#: Everything still connected, with enough about each session to tell the workshop's own
#: machinery from a participant's psql window and from the ambient application traffic.
ACTIVITY_SQL = """
    SELECT pid,
           application_name,
           usename,
           state,
           wait_event_type,
           wait_event,
           (now() - xact_start)::text AS xact_age,
           (now() - state_change)::text AS state_age,
           left(coalesce(query, ''), 160) AS query
      FROM pg_stat_activity
     WHERE pid <> pg_backend_pid()
       AND backend_type = 'client backend'
     ORDER BY xact_start NULLS LAST
""".strip()

#: What was waiting on what. ``pg_blocking_pids`` is the direct answer, and it is cheap enough
#: to ask unconditionally at failure time.
BLOCKING_SQL = """
    SELECT a.pid,
           a.application_name,
           pg_blocking_pids(a.pid) AS blocked_by,
           a.wait_event_type,
           a.wait_event,
           left(coalesce(a.query, ''), 160) AS query
      FROM pg_stat_activity a
     WHERE cardinality(pg_blocking_pids(a.pid)) > 0
""".strip()

#: Locks held on the relations the restore touches, which is where a truncate would queue.
LOCKS_SQL = """
    SELECT l.pid,
           l.mode,
           l.granted,
           c.relname,
           a.application_name
      FROM pg_locks l
      JOIN pg_class c ON c.oid = l.relation
      JOIN pg_namespace n ON n.oid = c.relnamespace
      LEFT JOIN pg_stat_activity a ON a.pid = l.pid
     WHERE n.nspname = 'agenteats'
     ORDER BY l.granted, c.relname
""".strip()

_LINE_IN_BLOCK = re.compile(r"inline_code_block line (\d+)")


def reported_line(error: str) -> int | None:
    """The line number PostgreSQL reported inside the anonymous block, if it gave one."""
    match = _LINE_IN_BLOCK.search(error or "")
    return int(match.group(1)) if match else None


def statement_at_line(block: str, line: int | None) -> str | None:
    """The statement on ``line`` of a ``DO`` block.

    The server counts from the line after ``DO $tag$``, so line 1 is ``BEGIN``. Returns ``None``
    rather than a guess when the line is outside the block: a wrong statement in a failure report
    is worse than an absent one, because somebody will act on it.
    """
    if not block or not line or line < 1:
        return None
    lines = block.splitlines()
    # Drop the `DO $tag$` opener, which the server does not count.
    body = lines[1:] if lines and lines[0].lstrip().upper().startswith("DO ") else lines
    if line > len(body):
        return None
    return body[line - 1].strip() or None


#: Connections that are always there and are nobody's fault.
#:
#: The RDS Data API front-ends every statement over a pooled JDBC connection, so an idle cluster
#: reachable through it shows several of these. They are infrastructure, not a participant's stray
#: session, and counting them as foreign made the failure report claim contention on every run.
KNOWN_INFRASTRUCTURE: tuple[str, ...] = (
    "PostgreSQL JDBC Driver",
    "rdsadmin",
    "pg_cron",
)


def _is_known_infrastructure(application_name: str) -> bool:
    name = application_name.strip()
    if name.startswith("agenteats:"):
        return True
    return any(name.startswith(known) for known in KNOWN_INFRASTRUCTURE)


@dataclass
class PrepareFailure:
    """Everything worth knowing about one failed reset."""

    phase: str
    error: str
    elapsed_s: float
    statement: str | None = None
    reported_line: int | None = None
    release_completed: bool = False
    sessions: list[dict[str, Any]] = field(default_factory=list)
    blocking: list[dict[str, Any]] = field(default_factory=list)
    locks: list[dict[str, Any]] = field(default_factory=list)
    collection_error: str | None = None

    @property
    def foreign_sessions(self) -> list[dict[str, Any]]:
        """Connections that are neither the workshop's own nor known infrastructure.

        The distinction the report has to make: the workshop's ambient traffic contending with a
        truncate is a design problem, and a participant's forgotten ``psql`` holding a lock is a
        different one with a different fix.

        Measured against the live cluster, a naive version of this listed seven foreign sessions on
        a perfectly idle database - every one of them the RDS Data API's own JDBC connection pool.
        A diagnostic that cries wolf on every failure is worse than none, because the one time it is
        right nobody reads it.
        """
        return [
            session
            for session in self.sessions
            if not _is_known_infrastructure(str(session.get("application_name") or ""))
        ]

    def facts(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "error": self.error,
            "elapsed_s": round(self.elapsed_s, 2),
            "statement": self.statement,
            "reported_line": self.reported_line,
            "release_completed": self.release_completed,
            "session_count": len(self.sessions),
            "foreign_session_count": len(self.foreign_sessions),
            "sessions": self.sessions,
            "blocking": self.blocking,
            "locks": [lock for lock in self.locks if not lock.get("granted")] or self.locks,
            "collection_error": self.collection_error,
        }

    def summary(self) -> str:
        """One paragraph an operator can act on."""
        if self.statement:
            where = self.statement
        elif self.reported_line:
            where = f"line {self.reported_line} of the restore block"
        else:
            where = self.phase
        parts = [f"prepare failed in {self.phase} after {self.elapsed_s:.1f}s at {where}"]
        if self.blocking:
            waiters = ", ".join(
                f"{row.get('application_name') or row.get('pid')} blocked by {row.get('blocked_by')}"
                for row in self.blocking[:3]
            )
            parts.append(f"lock waits present: {waiters}")
        workshop = [
            session
            for session in self.sessions
            if str(session.get("application_name") or "").startswith("agenteats:")
        ]
        if workshop:
            names = ", ".join(
                sorted({str(session.get("application_name")) for session in workshop})[:4]
            )
            parts.append(f"workshop sessions still connected: {names}")
        if self.foreign_sessions:
            names = ", ".join(
                str(session.get("application_name") or f"pid {session.get('pid')}")
                for session in self.foreign_sessions[:3]
            )
            parts.append(f"unrecognised connections: {names}")
        if not self.release_completed:
            parts.append("the session release had NOT completed")
        parts.append(f"error: {self.error}")
        return ". ".join(parts)


def collect(
    runner: Any,
    *,
    phase: str,
    error: str,
    elapsed_s: float,
    block: str = "",
    released: bool = False,
) -> PrepareFailure:
    """Gather the failure context. Never raises.

    A diagnostic that can fail while diagnosing tells you nothing twice, so a collection error is
    recorded on the report instead of replacing it.
    """
    line = reported_line(error)
    failure = PrepareFailure(
        phase=phase,
        error=error,
        elapsed_s=elapsed_s,
        statement=statement_at_line(block, line),
        reported_line=line,
        release_completed=released,
    )
    for attribute, sql in (
        ("sessions", ACTIVITY_SQL),
        ("blocking", BLOCKING_SQL),
        ("locks", LOCKS_SQL),
    ):
        try:
            setattr(failure, attribute, [dict(row) for row in runner.execute(sql)])
        except Exception as exc:
            failure.collection_error = f"{attribute}: {type(exc).__name__}: {exc}"[:200]
    return failure
