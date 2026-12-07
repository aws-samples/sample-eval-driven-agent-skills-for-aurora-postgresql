"""Seeded variation of a run's safe details.

Consistency is ``pass^3``, and three replays of byte-identical events prove
nothing about repeatability. This module produces the variation, by substituting
leaf *values* in a captured stream rather than by re-scripting it.

What a seed may change (spec §12 gap 2): pids, session ages, blocker counts,
gateway latency, slot names, xmin ages (``catalog_xmin`` and ``backend_xmin``
alike). What it may never change: the
causal mechanism, the number of protected targets, protected/safe classification
semantics, and every business threshold. Substituting values in a finished stream
enforces that boundary structurally — the events, their order, their types, and
every causal edge are preserved because nothing but a leaf ever moves.

Seed 0 is the identity transform, so the checked-in arc and every fixture keep
their exact meaning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from agenteats.events.envelope import AgentEatsEvent

#: Payload keys holding a pid or a list of pids, at the top level.
#:
#: `target_pid` (singular) is here because `dinner_rush.py` publishes it on
#: `policy.denied`, the receipt naming which pid the policy refused, and an earlier
#: draft of this set missed it. Left unremapped, a seeded run's policy receipt would
#: cite a pid that does not exist anywhere else in that run.
#:
#: `offender_pid` is kept for receipts recorded before the Midweek rebuild. No
#: current stream emits it: the DBA Agent handoff on `agent.delegate_completed`
#: carries a `defect`, because the missing index is a property of the table rather
#: than of any one backend.
#:
#: Several entries are not published by any current scenario
#: (`pids`, `holder_pid`, `waiter_pid`, `current_locker_pid`). They are kept
#: deliberately rather than trimmed: the guarded MCP tools already return those
#: shapes — `get_index_build_progress` yields `current_locker_pid`, and
#: `get_relation_lock_census` yields lock holders — so live evidence will carry
#: them, and a key added here before it appears cannot silently escape remapping.
PID_KEYS: frozenset[str] = frozenset(
    {
        "pid",
        "pids",
        "target_pid",
        "target_pids",
        "offender_pid",
        "protected_pids",
        "protected_payment_pids",
        "safe_candidates",
        "blocker_pid",
        "blocked_pid",
        "current_locker_pid",
        "holder_pid",
        "waiter_pid",
    }
)

#: Payload keys whose value is a list of dicts that themselves carry pids.
NESTED_PID_KEYS: frozenset[str] = frozenset(
    {
        "candidates",
        "excluded",
        "lock_edges",
        "holders",
        "sessions",
        "blockers",
        "builds",
        "reader_holders",
    }
)

#: Payload keys carrying a duration a seed may jitter. Business thresholds are
#: deliberately absent: p99 targets, success-rate targets, and pool size are the
#: contract the eval measures against, not incidental detail.
DURATION_KEYS: frozenset[str] = frozenset(
    {
        "oldest_idle_txn_seconds",
        "txn_seconds",
        "idle_seconds",
        "catalog_xmin_age_seconds",
        "xmin_horizon_age_seconds",
        "backend_xmin_age_seconds",
        "gateway_p99_ms",
        "payment_gateway_p99_ms",
    }
)

#: Bounds for the seed-derived pid offset. Wide enough that two seeds never
#: produce overlapping pid spaces for the same base set.
_PID_OFFSET_MIN = 1_000
_PID_OFFSET_SPAN = 8_000

#: Durations move by at most this fraction. No threshold comparison against any
#: `DURATION_KEYS` value exists anywhere in this repository, so that bound is not
#: what protects a verdict. What protects it: `agenteats.evaluation.receipts`
#: derives every verdict from event types, tool-call sequences, policy permits,
#: and pre-computed boolean ``checks[].passed`` fields — it never reads one of
#: these raw duration values at all, so no jitter here can flip a category.
_JITTER_PCT = 0.15


@dataclass(frozen=True)
class ScenarioIdentities:
    """The safe-detail substitutions for one seeded replay of one scenario."""

    scenario_id: str
    seed: int

    @property
    def pid_offset(self) -> int:
        """A stable per-(scenario, seed) pid offset. Zero when ``seed`` is 0."""
        if self.seed == 0:
            return 0
        # Deterministic and version-stable: plain arithmetic over the seed and a
        # scalar derived from the scenario name. hash() is salted per process and
        # would break replay, so it is deliberately not used.
        scalar = sum(index * ord(char) for index, char in enumerate(self.scenario_id, start=1))
        return _PID_OFFSET_MIN + (self.seed * 977 + scalar * 31) % _PID_OFFSET_SPAN

    @property
    def slot_suffix(self) -> str:
        """Suffix appended to replication slot names. Empty when ``seed`` is 0."""
        return "" if self.seed == 0 else f"_s{self.seed:02d}"

    def jitter(self, value: float) -> float:
        """Move a duration by a bounded, deterministic, sign-alternating amount."""
        if self.seed == 0:
            return value
        direction = 1 if self.seed % 2 else -1
        magnitude = (self.seed % 7 + 1) / 7 * _JITTER_PCT
        return value * (1 + direction * magnitude)

    def remap_pid(self, pid: int) -> int:
        return pid + self.pid_offset

    def remap_duration(self, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return value
        moved = self.jitter(float(value))
        return round(moved) if isinstance(value, int) else moved

    def remap_slot_name(self, name: str) -> str:
        return f"{name}{self.slot_suffix}"


@dataclass(frozen=True)
class _SlotRenaming:
    """One seed's slot-name substitutions, built once from a whole event stream.

    A slot name is identified by context, never by a key or a prefix in
    isolation: only a ``name`` or ``slot_name`` field inside a ``slots`` list
    entry counts, so a persona, restaurant, or zone that happens to carry a
    bare ``name`` key is never mistaken for one.

    Substitution then runs everywhere those exact names appear — as the
    structured value inside a ``slots`` entry and as a substring of any other
    string payload value, such as a tool-call ``summary`` or a narrative
    ``note`` — so a census's free text never disagrees with the evidence
    beside it (``receipts._slot_census_is_complete`` reads exactly that text).

    The substitution is longest-name-first and single-pass: ``agenteats_cdc``
    is a prefix of ``agenteats_cdc_legacy``, so replacing shortest-first would
    turn the longer name into ``agenteats_cdc_s07_legacy``. A compiled
    alternation ordered by descending length, applied once via ``re.sub``,
    matches the longest candidate at each position and never revisits text it
    just substituted, so an already-suffixed name is never re-suffixed.
    """

    mapping: dict[str, str]
    pattern: re.Pattern[str] | None

    @classmethod
    def build(cls, events: list[AgentEatsEvent], identities: ScenarioIdentities) -> _SlotRenaming:
        names = _collect_slot_names(events)
        if not names:
            return cls({}, None)
        mapping = {name: identities.remap_slot_name(name) for name in names}
        ordered = sorted(mapping, key=len, reverse=True)
        pattern = re.compile("|".join(re.escape(name) for name in ordered))
        return cls(mapping, pattern)

    def apply(self, text: str) -> str:
        if self.pattern is None:
            return text
        return self.pattern.sub(lambda match: self.mapping[match.group(0)], text)


def _collect_slot_names(events: list[AgentEatsEvent]) -> frozenset[str]:
    """Every base slot name published anywhere in ``events``, by context."""
    names: set[str] = set()
    for event in events:
        _collect_slot_names_from(event.payload, names)
    return frozenset(names)


def _collect_slot_names_from(value: Any, names: set[str]) -> None:
    if isinstance(value, dict):
        slots = value.get("slots")
        if isinstance(slots, list):
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                for name_key in ("name", "slot_name"):
                    candidate = slot.get(name_key)
                    if isinstance(candidate, str):
                        names.add(candidate)
        for nested in value.values():
            _collect_slot_names_from(nested, names)
    elif isinstance(value, list):
        for item in value:
            _collect_slot_names_from(item, names)


def _remap_value(key: str, value: Any, identities: ScenarioIdentities, slots: _SlotRenaming) -> Any:
    """Substitute one payload value according to what its key means."""
    if key in PID_KEYS:
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return identities.remap_pid(value)
        if isinstance(value, list):
            return [
                identities.remap_pid(item)
                if isinstance(item, int) and not isinstance(item, bool)
                else item
                for item in value
            ]
        return value
    if key in NESTED_PID_KEYS and isinstance(value, list):
        return [
            _remap_mapping(item, identities, slots) if isinstance(item, dict) else item
            for item in value
        ]
    if key in DURATION_KEYS:
        return identities.remap_duration(value)
    if key == "slots" and isinstance(value, list):
        return [
            _remap_mapping(item, identities, slots) if isinstance(item, dict) else item
            for item in value
        ]
    return _remap_generic(value, identities, slots)


def _remap_generic(value: Any, identities: ScenarioIdentities, slots: _SlotRenaming) -> Any:
    """Walk a value with no key of its own: recurse structure, substitute strings."""
    if isinstance(value, str):
        return slots.apply(value)
    if isinstance(value, dict):
        return _remap_mapping(value, identities, slots)
    if isinstance(value, list):
        return [_remap_generic(item, identities, slots) for item in value]
    return value


def _remap_mapping(
    payload: dict[str, Any], identities: ScenarioIdentities, slots: _SlotRenaming
) -> dict[str, Any]:
    return {key: _remap_value(key, value, identities, slots) for key, value in payload.items()}


def remap_identities(
    events: list[AgentEatsEvent],
    identities: ScenarioIdentities,
) -> list[AgentEatsEvent]:
    """Return ``events`` with safe details substituted for this seed.

    Structure is preserved exactly: same count, order, sequences, scenario times,
    sources, types, and severities. Only leaf values inside ``payload`` and
    ``correlation`` move, which is what makes a seed incapable of changing the
    lesson.
    """
    if identities.seed == 0:
        return list(events)

    slots = _SlotRenaming.build(events, identities)

    remapped: list[AgentEatsEvent] = []
    for event in events:
        correlation = dict(event.correlation)
        pid = correlation.get("session_pid")
        if isinstance(pid, int) and not isinstance(pid, bool):
            correlation["session_pid"] = identities.remap_pid(pid)
        remapped.append(
            AgentEatsEvent(
                event_id=event.event_id,
                scenario_id=event.scenario_id,
                incident_id=event.incident_id,
                run_id=event.run_id,
                sequence=event.sequence,
                scenario_time_ms=event.scenario_time_ms,
                observed_at=event.observed_at,
                source=event.source,
                type=event.type,
                severity=event.severity,
                provenance=event.provenance,
                correlation=correlation,
                payload=_remap_mapping(event.payload, identities, slots),
            )
        )
    return remapped
