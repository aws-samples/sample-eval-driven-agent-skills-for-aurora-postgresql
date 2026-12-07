"""The normalized event envelope.

One ordered event stream drives every AgentEats surface, replay, and the eval
harness (``docs/04-TELEMETRY-EVENT-CONTRACT.md`` §Principle). This module is the
wire contract for a single event on that stream.

Field names are **snake_case on the wire**, matching ``docs/04`` §Envelope and
the convention already used between this repository's FastAPI models and
``dashboard/src/lib/types.ts``. The build package's
``starter/frontend/events.ts`` sketches the same envelope in camelCase; that
starter file is treated as intent, not as the literal contract, because a
camelCase client over a snake_case server needs a translation layer at the
boundary and a field silently dropped there is a wrong receipt on The Pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agenteats.events.vocabulary import EVENT_TYPES, PROVENANCE, SEVERITIES, SOURCES


@dataclass(frozen=True)
class AgentEatsEvent:
    """One event on the incident stream.

    Ordered by ``(run_id, sequence)``. ``scenario_time_ms`` is the replay axis:
    a surface renders ``reduce(events where scenario_time_ms <= t)``.
    """

    event_id: str
    scenario_id: str
    incident_id: str
    run_id: str
    sequence: int
    scenario_time_ms: int
    observed_at: str
    source: str
    type: str
    severity: str
    provenance: str = "replay"
    correlation: dict[str, Any] = field(default_factory=dict)
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.source not in SOURCES:
            raise ValueError(
                f"unknown event source {self.source!r}; "
                f"docs/04 fixes the producers to {sorted(SOURCES)}"
            )
        if self.severity not in SEVERITIES:
            raise ValueError(
                f"unknown event severity {self.severity!r}; "
                f"docs/04 fixes severity to {sorted(SEVERITIES)}"
            )
        if self.type not in EVENT_TYPES:
            raise ValueError(
                f"unknown event type {self.type!r}; add it to a family in "
                "agenteats.events.vocabulary only if docs/04 defines it"
            )
        if self.provenance not in PROVENANCE:
            raise ValueError(
                f"unknown event provenance {self.provenance!r}; "
                f"an evidence event is either {sorted(PROVENANCE)}"
            )
        if self.sequence < 0:
            raise ValueError(f"sequence must be >= 0, got {self.sequence}")
        if self.scenario_time_ms < 0:
            raise ValueError(f"scenario_time_ms must be >= 0, got {self.scenario_time_ms}")

    def to_dict(self) -> dict[str, Any]:
        """Serialize to the ``docs/04`` envelope, key for key."""
        return {
            "event_id": self.event_id,
            "scenario_id": self.scenario_id,
            "incident_id": self.incident_id,
            "run_id": self.run_id,
            "sequence": self.sequence,
            "scenario_time_ms": self.scenario_time_ms,
            "observed_at": self.observed_at,
            "source": self.source,
            "type": self.type,
            "severity": self.severity,
            "provenance": self.provenance,
            "correlation": dict(self.correlation),
            "payload": dict(self.payload),
        }
