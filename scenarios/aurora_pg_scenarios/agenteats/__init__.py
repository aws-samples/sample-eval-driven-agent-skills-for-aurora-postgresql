"""AgentEats live scenario runtime.

The three AgentEats incidents run against the participant's own Aurora
PostgreSQL cluster: real rows, real sessions, real locks, real plans. This
package owns the parts that are the same for all three - the lifecycle, the scale
model, the schema, deterministic bulk generation, readiness, ownership, cleanup,
preflight and calibration - and each event package supplies its own injection,
readiness assertions and postconditions on top.

The one rule the whole package is arranged around: determinism moves from the
*outputs* to the *inputs*. The scenario definition, the dataset seed, the workload
shape and the expected invariants are fixed. Everything measured - PIDs, latency,
plans, dead tuples, lag, row counts - is whatever the live cluster does, and is
never coerced back to a fixture value.
"""

from __future__ import annotations

from aurora_pg_scenarios.agenteats.lifecycle import (
    ACTIVE_PHASES,
    FAILURE_PHASES,
    RECOVERY_ACTION,
    LifecycleError,
    NotReadyError,
    Phase,
    ScenarioRun,
)
from aurora_pg_scenarios.agenteats.readiness import (
    CheckResult,
    ReadinessCheck,
    ReadinessReport,
    evaluate_once,
    wait_for_readiness,
)
from aurora_pg_scenarios.agenteats.scale import (
    PROFILES,
    ScaleProfile,
    get_profile,
    profile_names,
)

__all__ = [
    "ACTIVE_PHASES",
    "FAILURE_PHASES",
    "PROFILES",
    "RECOVERY_ACTION",
    "CheckResult",
    "LifecycleError",
    "NotReadyError",
    "Phase",
    "ReadinessCheck",
    "ReadinessReport",
    "ScaleProfile",
    "ScenarioRun",
    "evaluate_once",
    "get_profile",
    "profile_names",
    "wait_for_readiness",
]
