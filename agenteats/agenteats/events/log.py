"""The append-only event log.

``docs/04`` §Replay stores events append-only by ``(run_id, sequence)``, and a
surface renders ``reduce(events where scenario_time_ms <= t)``. Two consequences
shape this module:

* **The log owns ``sequence`` and ``event_id``.** A producer that assigned its
  own sequence would eventually assign a duplicate or skip one, and the total
  order is what replay, the Trajectory evaluator, and the scrubber all rely on.
* **There is no update or delete.** Replay is a projection over captured events,
  never a rewind. Reset starts a new ``run_id``; it does not rewrite history.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from agenteats.events.envelope import AgentEatsEvent


def _utc_now() -> str:
    """Wall-clock arrival time as an ISO-8601 instant with a ``Z`` suffix."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EventLog:
    """An ordered, append-only store of events, partitioned by ``run_id``.

    ``clock`` is injectable so tests get a deterministic ``observed_at``. It
    stamps *arrival* time only — ``scenario_time_ms`` is the scenario clock and
    is always supplied by the caller, because that is the axis replay scrubs.
    """

    def __init__(self, clock: Callable[[], str] | None = None):
        self._clock = clock or _utc_now
        self._runs: dict[str, list[AgentEatsEvent]] = {}

    def record(
        self,
        *,
        scenario_id: str,
        incident_id: str,
        run_id: str,
        scenario_time_ms: int,
        source: str,
        type: str,
        severity: str,
        provenance: str = "replay",
        correlation: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AgentEatsEvent:
        """Append one event to ``run_id`` and return it with its sequence set."""
        run = self._runs.setdefault(run_id, [])
        event = AgentEatsEvent(
            event_id=f"evt_{run_id}_{len(run):06d}",
            scenario_id=scenario_id,
            incident_id=incident_id,
            run_id=run_id,
            sequence=len(run),
            scenario_time_ms=scenario_time_ms,
            observed_at=self._clock(),
            source=source,
            type=type,
            severity=severity,
            provenance=provenance,
            correlation=dict(correlation or {}),
            payload=dict(payload or {}),
        )
        # Constructing the event validates it, so an invalid event raises before
        # the append and never consumes a sequence number. A hole in the sequence
        # is indistinguishable from a dropped event.
        run.append(event)
        return event

    def events(self, run_id: str) -> list[AgentEatsEvent]:
        """Every event recorded for ``run_id``, in sequence order.

        Returns a copy: the log is append-only, so a reader must not be able to
        mutate history. An unknown run is empty rather than an error — the UI
        mounts before any run exists.
        """
        return list(self._runs.get(run_id, ()))

    def up_to(self, run_id: str, scenario_time_ms: int) -> list[AgentEatsEvent]:
        """The replay prefix: events at or before ``scenario_time_ms``.

        This is the ``stateAt(t)`` input from ``docs/04`` §Replay. The bound is
        inclusive so scrubbing to the instant the fault fired shows that event —
        ``docs/00`` §10 requires stopping at exactly that moment.
        """
        return [e for e in self._runs.get(run_id, ()) if e.scenario_time_ms <= scenario_time_ms]
