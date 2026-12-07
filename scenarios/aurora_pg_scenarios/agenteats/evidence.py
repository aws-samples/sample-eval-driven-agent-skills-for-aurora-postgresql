"""Normalized live evidence records.

Later slices - DBA Agent, the trace UI, the evaluators - all need to consume what
a scenario observed, and they need it in one shape. This is that shape, and it is
deliberately thin: a record says where a fact came from, when, how fresh it is,
which semantic thing it is about, and what was actually observed.

Two properties matter more than the field list.

**Source ownership survives normalization.** A ``backend_xmin`` reading is a
catalog probe and a reader-lag reading is an Aurora metric; flattening both into
"database evidence" would teach an attendee to look for the horizon holder in the
wrong console. ``source`` is therefore required and never inferred.

**Freshness travels with the fact.** A census is only evidence for as long as the
state it describes still holds, so the age is part of the record rather than
something a consumer works out later from a timestamp.

No fixture strings. Every value here is measured on the run that produced it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class EvidenceSource(StrEnum):
    """Where a fact actually came from. Matches the curriculum's four planes."""

    CATALOG_PROBE = "catalog-probe"
    DATABASE_INSIGHTS = "database-insights"
    AURORA_METRICS = "aurora-metrics"
    APP_TELEMETRY = "app-telemetry"


@dataclass(frozen=True)
class EvidenceRecord:
    """One observed fact about a live run."""

    scenario: str
    #: Which variant produced it, where the scenario has variants.
    variant: str
    #: The mechanism this fact is about. On the compound event this is what keeps
    #: three lanes from merging into one story.
    mechanism: str
    source: EvidenceSource
    #: What the fact is, in the scenario's own vocabulary: "protected-write-path",
    #: "top-sql", "current-plan", "horizon-holder".
    identity: str
    #: The measured values. Untyped on purpose: a plan is not a row count, and
    #: forcing both into one schema would lose the shape of each.
    facts: dict[str, Any]
    captured_at: float = field(default_factory=time.time)
    #: How old the underlying state may be before this stops being evidence.
    max_age_seconds: float | None = None
    #: A pointer back to the raw observation, where one is useful.
    raw_ref: str | None = None

    def age(self, now: float | None = None) -> float:
        return (time.time() if now is None else now) - self.captured_at

    def fresh(self, now: float | None = None) -> bool:
        """Absent a stated requirement a fact does not expire on its own."""
        if self.max_age_seconds is None:
            return True
        return self.age(now) <= self.max_age_seconds


@dataclass
class EvidenceBundle:
    """Everything one observation pass collected.

    Kept as a list rather than a dict keyed by mechanism so the compound event can
    hold several records per mechanism without a consumer having to guess whether
    a key holds one record or many.
    """

    scenario: str
    records: list[EvidenceRecord] = field(default_factory=list)

    def add(self, record: EvidenceRecord) -> EvidenceRecord:
        self.records.append(record)
        return record

    def by_mechanism(self, mechanism: str) -> list[EvidenceRecord]:
        return [r for r in self.records if r.mechanism == mechanism]

    def by_identity(self, identity: str) -> EvidenceRecord | None:
        for record in self.records:
            if record.identity == identity:
                return record
        return None

    @property
    def mechanisms(self) -> list[str]:
        seen: list[str] = []
        for record in self.records:
            if record.mechanism not in seen:
                seen.append(record.mechanism)
        return seen

    @property
    def sources(self) -> set[EvidenceSource]:
        return {record.source for record in self.records}

    def stale(self, now: float | None = None) -> list[EvidenceRecord]:
        return [r for r in self.records if not r.fresh(now)]
