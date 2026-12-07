"""The frozen event vocabulary.

Every value set here comes from ``docs/04-TELEMETRY-EVENT-CONTRACT.md``. It is
deliberately a closed set: an event whose ``source`` or ``type`` is not in the
contract is an event some surface will silently fail to route, which shows up
much later as a missing receipt or a gap in replay rather than as an error.
"""

from __future__ import annotations

# ``docs/04`` §Envelope — the stream producers.
SOURCES: frozenset[str] = frozenset(
    {
        "scenario-engine",
        "app",
        "cloudwatch",
        "postgres",
        "devops-agent",
        "dba-agent",
        "agentcore",
        # A controlled mutation must be attributed to the execution boundary,
        # never to the investigator or the orchestrator that proposed it.
        "executor",
    }
)

# ``docs/04`` §Envelope. IncidentBanner and the map's incident layer key off
# these, so the set stays closed.
SEVERITIES: frozenset[str] = frozenset({"info", "warn", "critical"})

#: Whether an evidence event was read live from the participant's Aurora writer
#: or replayed from the captured incident. Two values, closed set: a third would
#: let a surface be ambiguous about the one thing it must never be ambiguous
#: about.
PROVENANCE: frozenset[str] = frozenset({"live", "replay"})

# ``docs/04`` §Event families. Kept as separate named sets rather than one flat
# list because surfaces subscribe by family: CITY wants GEO + BUSINESS, EVIDENCE
# wants AGENT + DB, EVAL wants EVAL + POLICY.

SCENARIO_EVENTS: frozenset[str] = frozenset(
    {
        "scenario.ready",
        "scenario.fault_fired",
        "scenario.baseline_started",
        # Two additions to docs/04. The state machine in docs/01 §5 has eight
        # states, but docs/04 names a scenario.* event for only six: nothing
        # reaches BASELINE_FAILED or SKILL_AUTHORING. A state no event explains is
        # a state the reducer has to infer, which breaks the rule that every
        # user-visible transition is explained by one or more events — so the
        # contract gains the two events instead of the UI gaining a guess.
        # scenario.baseline_failed is emitted when the baseline eval run
        # completes with a failing verdict; scenario.skill_authoring_started when
        # FIX WITH A SKILL opens the Skill Lab.
        "scenario.baseline_failed",
        "scenario.skill_authoring_started",
        "scenario.skill_run_started",
        "scenario.recovery_started",
        "scenario.verified",
        "scenario.reset",
    }
)

BUSINESS_EVENTS: frozenset[str] = frozenset(
    {
        "business.checkout_sample",
        "business.revenue_risk_sample",
        "business.order_state_changed",
        "business.customer_impact",
        "business.customer_pulse",
        "app.gateway_latency_sample",
        "app.retry_rate_sample",
        "app.feature_flag_changed",
        # Two additions to docs/04, for the same reason as the two scenario.*
        # events below: docs/02 §Scenario 3 makes stale reads served off a
        # lagging reader (a replica-visibility effect on the read path, not
        # a vacuum-retention effect) and the promo path's own p99 into eval
        # gates ("stale reads = 0", "promo p99 < 300 ms"), and
        # docs/04 §Business/application names no type that can carry either.
        # An evaluator gate with no event behind it is a receipt with nothing
        # behind it — and folding the number into an unrelated payload (a db.*
        # snapshot, or checkout_sample, whose
        # latest value the reducer treats as *the* checkout path) is how one
        # surface starts contradicting another. app.path_latency_sample is
        # keyed by `path` so any additional business path costs zero new types.
        "app.stale_read_sample",
        "app.path_latency_sample",
    }
)

GEO_EVENTS: frozenset[str] = frozenset(
    {
        "geo.order_created",
        "geo.courier_position",
        "geo.route_eta_changed",
        "geo.hotspot_changed",
        "geo.zone_blast_radius_changed",
    }
)

DB_EVENTS: frozenset[str] = frozenset(
    {
        "db.metric_sample",
        "db.dbload_sample",
        "db.wait_event_sample",
        "db.top_sql_sample",
        "db.index_usage_sample",
        "db.plan_sample",
        "db.activity_snapshot",
        "db.lock_snapshot",
        "db.safe_candidate_set",
        "db.replication_snapshot",
        "db.index_progress_snapshot",
        "db.invalid_index_detected",
    }
)

AGENT_EVENTS: frozenset[str] = frozenset(
    {
        "agent.investigation_started",
        "agent.hypothesis_updated",
        "agent.tool_call_started",
        "agent.tool_call_completed",
        "agent.delegate_started",
        "agent.delegate_completed",
        "agent.mitigation_proposed",
        "agent.validation_completed",
    }
)

POLICY_EVENTS: frozenset[str] = frozenset(
    {
        "approval.requested",
        "approval.granted",
        "approval.denied",
        "policy.evaluated",
        "policy.denied",
        "policy.permitted",
    }
)

EVAL_EVENTS: frozenset[str] = frozenset(
    {
        "eval.run_started",
        "eval.category_result",
        "eval.run_completed",
        "eval.consistency_updated",
        "eval.regression_detected",
    }
)

EVENT_TYPES: frozenset[str] = (
    SCENARIO_EVENTS
    | BUSINESS_EVENTS
    | GEO_EVENTS
    | DB_EVENTS
    | AGENT_EVENTS
    | POLICY_EVENTS
    | EVAL_EVENTS
)
