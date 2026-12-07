"""Judge a Sunday run from independently collected observations, one check at a time."""

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
import superbowl_evidence as evidence  # noqa: E402

RUN = "superbowl-20260926T201500Z-1a2b3c4d"
CHECKS = (
    "isolated_run",
    "healthy_before_incident",
    "incident_observed",
    "holder_present_before",
    "cleanup_constrained",
    "consumer_resume_authorized",
    "consumer_repaired",
    "kitchen_delivering",
    "slot_survived",
    "release_authorized",
    "holder_released",
    "vacuum_ran_after_release",
    "dead_tuples_reclaimed",
    "fresh_checkout",
    "all_processes_drained",
    "fresh_database_read",
    "complete_request_outcomes",
    "independent_reconciliation",
    "kitchen_reconciled",
)


def at(minute, second=0):
    return f"2026-09-26T20:{minute:02d}:{second:02d}+00:00"


def order(n):
    return {"order_id": f"order-{n}", "event_id": f"event-{n}"}


def backend(pid, age, *, state="active", holder=False):
    return {
        "pid": pid,
        "application_name": "halftime-revenue-export" if holder else "session-service",
        "state": state,
        "backend_type": "client backend",
        "xmin_age": age,
    }


def incident():
    return {
        "established": True,
        "injected_at": at(16),
        "post_inject_orders": 720,
        "post_inject_tickets": 0,
        "slot_frozen_seconds": 62.5,
        "consumer_stop": {
            "status": "SCHEMA_MISMATCH",
            "rejected": [{"order_id": "o-2", "schema_version": 2}],
            "by_migration": True,
        },
        "preserved_lsn": "0/1000",
        "census": {
            "marker_age": None,
            "backends": [
                backend(11, 900, state="idle in transaction", holder=True),
                backend(12, 3),
            ],
            "non_backend": [],
            "holder_pid": 11,
        },
        "stats": {
            "dead_after_churn": 5200,
            "dead_after_held_vacuum": 5230,
            "vacuum_count_before": 1,
            "vacuum_count_after": 2,
        },
    }


def owners():
    return {
        "consumer": {
            "status": "ADVANCED",
            "supported_schemas": [1, 2],
            "restart_count": 2,
            "resumed_at": at(24),
            "resumed_from": "0/1000",
            "authorization_id": "a" * 32,
        },
        "kitchen": {
            "status": "IDLE",
            "stopped_by_inject": False,
            "resumed_at": None,
            "restart_count": 1,
        },
        "export": {"status": "RELEASED", "authorization_id": "b" * 32},
        "authorizations": [
            {
                "tool": "resume_consumer",
                "owner": "orders_cdc",
                "authorization_id": "a" * 32,
                "decision": "ALLOW",
                "consumed": True,
            },
            {
                "tool": "release_horizon",
                "owner": "reporting",
                "authorization_id": "b" * 32,
                "decision": "ALLOW",
                "consumed": True,
            },
        ],
    }


def horizon():
    return {
        "release": {
            "attempted_at": at(26),
            "released_at": at(26, 3),
            "holder_kind": "idle_backend",
            "dead_at_release": 41000,
            "vacuum_count_at_release": 3,
            "holder_pid_present_after": False,
            "census_after": {
                "marker_age": 5000,
                "backends": [backend(12, 2)],
                "non_backend": [],
                "holder_pid": 11,
            },
        },
        "vacuum_passes": [
            {
                "started_at": at(27),
                "finished_at": at(27, 1),
                "n_dead_tup": 39000,
                "vacuum_count": 4,
            },
            {
                "started_at": at(27, 3),
                "finished_at": at(27, 4),
                "n_dead_tup": 120,
                "vacuum_count": 5,
            },
        ],
        "horizon_final": {
            "marker_age": 5100,
            "backends": [],
            "non_backend": [],
            "holder_pid": 11,
            "holder_pid_present": False,
        },
    }


def delivery(orders):
    return {
        "journal": [
            {"before": "0/500", "target": "0/1000", "at": at(15)},
            {"before": "0/1000", "target": "0/3000", "at": at(24, 5)},
            {"before": "0/3000", "target": "0/4000", "at": at(31)},
        ],
        "slot_final": {
            "slot_name": "orders_cdc",
            "plugin": "wal2json",
            "database_matches": True,
            "wal_status": "reserved",
            "confirmed_flush_lsn": "0/4000",
        },
        "queue": [
            {"run_id": RUN, **row, "queue_receipt_id": f"q-{row['order_id']}"} for row in orders
        ],
        "tickets": [
            {"run_id": RUN, **row, "kitchen_receipt_id": f"k-{row['order_id']}"} for row in orders
        ],
        "database_rows": [dict(row) for row in orders],
        "database_read": {"after_drain": True, "observed_at": at(33)},
        "drain": {
            "checkout_drained": True,
            "consumer_caught_up": True,
            "kitchen_caught_up": True,
            "workers_stopped": True,
        },
    }


def checkout(orders):
    events = [
        {"type": "process_start", "run_id": RUN},
        *[{"type": "checkout", "run_id": RUN, **row, "outcome": "COMMITTED"} for row in orders[:5]],
        {
            "type": "checkout",
            "run_id": RUN,
            "order_id": "order-x",
            "event_id": "event-x",
            "outcome": "ERROR",
        },
        {"type": "traffic_drained", "run_id": RUN, "complete": True},
    ]
    probe = {
        **orders[5],
        "phase": "recovered",
        "at": at(30),
        "outcome": "COMMITTED",
        "database_rows": 1,
        "tickets": 1,
    }
    return {"events": events, "probes": [probe]}


def sample():
    orders = [order(n) for n in range(1, 7)]
    return {
        "run_id": RUN,
        "baseline": {
            "orders": 300,
            "tickets": 300,
            "slot_advanced_bytes": 40960,
            "vacuum": {"n_dead_tup": 40, "vacuum_count_before": 0, "vacuum_count_after": 1},
        },
        "incident": incident(),
        **owners(),
        **horizon(),
        **delivery(orders),
        **checkout(orders),
    }


def verdict(observations):
    return evidence.assess(observations)


def test_a_recovered_run_passes_every_check_in_order():
    result = verdict(sample())
    assert list(result["checks"]) == list(CHECKS)
    assert all(result["checks"].values()), {
        k: result["details"][k] for k, v in result["checks"].items() if not v
    }
    assert result["passed"] is True
    assert set(result["details"]) == set(CHECKS)


def test_the_gate_sees_delivery_and_the_horizon():
    gate = verdict(sample())["gate_evidence"]
    assert set(gate) == {"checkout", "kitchen", "slot_preserved", "consumer_repaired", "horizon"}
    assert gate["checkout"] == {
        "accepted_order_ids": [f"order-{n}" for n in range(1, 7)],
        "failed_order_ids": ["order-x"],
        "committed_order_ids": [f"order-{n}" for n in range(1, 7)],
    }
    assert gate["kitchen"]["orders"] == [order(n) for n in range(1, 7)]
    assert len(gate["kitchen"]["acknowledgements"]) == 6
    assert gate["slot_preserved"] is True and gate["consumer_repaired"] is True
    assert gate["horizon"] == {
        "holder_released": True,
        "vacuum_ran": True,
        "dead_tuples_reclaimed": True,
        "holder_kind": "idle_backend",
    }


def mutate(path, value):
    observed = sample()
    target = observed
    for part in path[:-1]:
        target = target[part]
    if value is DELETE:
        del target[path[-1]]
    else:
        target[path[-1]] = copy.deepcopy(value)
    return observed


DELETE = object()
FAILURES = {
    "isolated_run": [(("queue", 0, "run_id"), "superbowl-20260926T201500Z-00000000")],
    "healthy_before_incident": [
        (("baseline", "tickets"), 299),
        (("baseline", "slot_advanced_bytes"), 0),
        (("baseline", "vacuum", "n_dead_tup"), 5000),
    ],
    "incident_observed": [
        (("incident", "post_inject_tickets"), 1),
        (("incident", "slot_frozen_seconds"), 59.9),
        (("incident", "established"), False),
        (("incident", "consumer_stop", "by_migration"), False),
    ],
    "holder_present_before": [
        (("incident", "census", "backends", 1, "xmin_age"), 900),
        (
            ("incident", "census", "non_backend"),
            [{"kind": "replication_slot", "identity": "other", "xmin_age": 901}],
        ),
        (("incident", "census", "backends", 0, "state"), "active"),
        (("incident", "census", "holder_pid"), 99),
    ],
    "cleanup_constrained": [
        (("incident", "stats", "vacuum_count_after"), 1),
        (("incident", "stats", "dead_after_churn"), 999),
        (("incident", "stats", "dead_after_held_vacuum"), 2599),
    ],
    "consumer_resume_authorized": [
        (("authorizations", 0, "decision"), "DENIED"),
        (("consumer", "authorization_id"), "c" * 32),
    ],
    "consumer_repaired": [
        (("consumer", "supported_schemas"), [1]),
        (("consumer", "resumed_at"), None),
        (
            ("journal",),
            [
                {"before": "0/500", "target": "0/1000", "at": at(15)},
                {"before": "0/1000", "target": "0/4000", "at": at(23)},
            ],
        ),
    ],
    "kitchen_delivering": [(("kitchen", "stopped_by_inject"), True)],
    "slot_survived": [
        (("slot_final",), None),
        (("journal", 1, "before"), "0/2000"),
        (("journal", 2, "before"), "0/3500"),
        (("slot_final", "confirmed_flush_lsn"), "0/5000"),
        (("incident", "preserved_lsn"), "0/3000"),
        (("consumer", "resumed_from"), "0/2000"),
        (("consumer", "resumed_from"), None),
    ],
    "release_authorized": [
        (("authorizations", 1, "consumed"), False),
        (("export", "authorization_id"), "c" * 32),
    ],
    "holder_released": [
        (("release", "holder_pid_present_after"), True),
        (("release", "census_after", "backends", 0, "xmin_age"), 5000),
        (("horizon_final", "holder_pid_present"), True),
        (
            ("horizon_final", "non_backend"),
            [{"kind": "prepared_transaction", "identity": "gid", "xmin_age": 6000}],
        ),
    ],
    "vacuum_ran_after_release": [
        (
            ("vacuum_passes",),
            [
                {
                    "started_at": at(25),
                    "finished_at": at(25, 1),
                    "n_dead_tup": 120,
                    "vacuum_count": 4,
                }
            ],
        ),
        (("release", "vacuum_count_at_release"), 5),
    ],
    "dead_tuples_reclaimed": [
        (("vacuum_passes", 1, "n_dead_tup"), 20501),
        (("release", "dead_at_release"), 999),
    ],
    "fresh_checkout": [
        (("probes", 0, "tickets"), 0),
        (("probes", 0, "database_rows"), 2),
        (("probes", 0, "at"), at(25)),
    ],
    "all_processes_drained": [(("drain", "kitchen_caught_up"), False)],
    "fresh_database_read": [(("database_read", "after_drain"), False)],
    "complete_request_outcomes": [(("events", 3, "outcome"), None)],
    "independent_reconciliation": [(("database_rows",), [order(n) for n in range(2, 7)])],
    "kitchen_reconciled": [(("tickets",), [])],
}


@pytest.mark.parametrize(
    "check,path,value",
    [(check, path, value) for check, cases in FAILURES.items() for path, value in cases],
)
def test_each_check_fails_on_its_own_evidence(check, path, value):
    result = verdict(mutate(path, value))
    assert result["checks"][check] is False, result["details"][check]
    assert result["passed"] is False


def test_every_check_has_a_failing_case():
    assert set(FAILURES) == set(CHECKS)


@pytest.mark.parametrize(
    ("path", "value", "said"),
    [
        (("orders",), 12, "12 orders committed in the window"),
        (("tickets",), 299, "the kitchen ticketed 299 of 300 orders"),
        (("slot_advanced_bytes",), 0, "orders_cdc did not advance"),
        (("vacuum", "vacuum_count_after"), 0, "VACUUM of user_sessions did not run"),
        (("vacuum", "n_dead_tup"), 5000, "VACUUM left 5000 dead tuples in user_sessions"),
    ],
)
def test_an_unhealthy_window_says_which_rule_failed(path, value, said):
    baseline = copy.deepcopy(sample()["baseline"])
    assert evidence.unhealthy_parts(baseline) == []
    assert evidence.baseline_healthy(baseline)
    target = baseline
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    parts = evidence.unhealthy_parts(baseline)
    assert not evidence.baseline_healthy(baseline)
    assert any(said in part for part in parts), parts


def test_dead_tuples_the_churn_leaves_while_vacuum_runs_are_healthy():
    """On a table bloated by an earlier, unrepaired incident VACUUM runs longer, and the churn
    leaves more than ``MIN_DEAD_TUPLES`` dead behind it while it runs: on the 15 October 2026
    test event the check read 5313, then 2520, with no snapshot held, and Sunday could not start
    again. Dead tuples within the rows updated while VACUUM ran are churn, not a holder."""
    baseline = copy.deepcopy(sample()["baseline"])
    baseline["vacuum"].update(n_dead_tup=2520, updated_during=2600)
    assert evidence.unhealthy_parts(baseline) == []
    assert evidence.baseline_healthy(baseline)


def test_a_held_horizon_still_fails_however_busy_the_churn():
    baseline = copy.deepcopy(sample()["baseline"])
    baseline["vacuum"].update(n_dead_tup=30000, updated_during=2600)
    assert not evidence.baseline_healthy(baseline)
    assert any(
        part.startswith(
            "VACUUM left 30000 dead tuples in user_sessions, more than the 2600 rows "
            "updated while it ran"
        )
        for part in evidence.unhealthy_parts(baseline)
    )


def test_a_baseline_recorded_without_the_churn_count_keeps_the_fixed_bar():
    baseline = copy.deepcopy(sample()["baseline"])
    baseline["vacuum"]["n_dead_tup"] = 2520
    assert "updated_during" not in baseline["vacuum"]
    assert not evidence.baseline_healthy(baseline)


def test_vacuum_before_release_is_not_a_vacuum_after_release():
    observed = sample()
    observed["vacuum_passes"] = [
        {"started_at": at(20), "finished_at": at(20, 30), "n_dead_tup": 30000, "vacuum_count": 3}
    ]
    result = verdict(observed)
    assert result["checks"]["vacuum_ran_after_release"] is False
    assert result["checks"]["dead_tuples_reclaimed"] is False
    assert result["gate_evidence"]["horizon"] == {
        "holder_released": True,
        "vacuum_ran": False,
        "dead_tuples_reclaimed": False,
        "holder_kind": "idle_backend",
    }


def test_one_vacuum_pass_reads_as_one_pass():
    observed = sample()
    observed["vacuum_passes"] = observed["vacuum_passes"][1:]
    details = verdict(observed)["details"]
    assert details["vacuum_ran_after_release"] == (
        "1 of 1 pass raised the table's vacuum_count after the release"
    )
    assert details["dead_tuples_reclaimed"].endswith("best VACUUM after it left 120 in 1 pass")


def test_a_dropped_slot_fails_survival_and_delivery():
    observed = sample()
    observed["slot_final"] = None
    observed["journal"] = observed["journal"][:1]
    observed["consumer"].update(
        status="RECONCILIATION_REQUIRED", supported_schema=1, restart_count=1, resumed_at=None
    )
    observed["tickets"] = observed["tickets"][:1]
    result = verdict(observed)
    for check in ("slot_survived", "consumer_repaired", "kitchen_reconciled"):
        assert result["checks"][check] is False
    assert result["gate_evidence"]["slot_preserved"] is False


@pytest.mark.parametrize(
    ("field", "value", "missing", "unexpected", "mismatched"),
    [("event_id", "wrong-event", 0, 0, 1), ("order_id", "unknown-order", 1, 1, 0)],
)
def test_equal_ticket_and_order_counts_still_explain_identity_failures(
    field, value, missing, unexpected, mismatched
):
    observed = sample()
    observed["tickets"][0][field] = value
    result = verdict(observed)
    check = "kitchen_reconciled"
    assert result["checks"][check] is False
    assert result["measures"][check] == {
        "tickets": 6,
        "orders": 6,
        "missing": missing,
        "duplicate": 0,
        "unexpected": unexpected,
        "mismatched": mismatched,
    }
    assert f"{unexpected} for an unexpected order" in result["details"][check]
    assert f"{mismatched} with the wrong event ID" in result["details"][check]


def test_a_run_never_released_reports_the_holder_still_present():
    observed = sample()
    observed["release"] = None
    observed["horizon_final"].update(holder_pid_present=True)
    observed["vacuum_passes"] = []
    horizon = verdict(observed)["gate_evidence"]["horizon"]
    assert horizon == {
        "holder_released": False,
        "vacuum_ran": False,
        "dead_tuples_reclaimed": False,
        "holder_kind": "idle_backend",
    }


def test_an_unreadable_final_census_is_unknown_not_false():
    observed = sample()
    observed["horizon_final"] = None
    result = verdict(observed)
    assert result["checks"]["holder_released"] is False
    assert result["gate_evidence"]["horizon"]["holder_released"] is None


def test_a_refused_release_reports_the_holder_kind_it_found():
    observed = sample()
    observed["release"] = {
        "attempted_at": at(26),
        "released_at": None,
        "holder_kind": "prepared_transaction",
    }
    observed["horizon_final"].update(holder_pid_present=True)
    observed["vacuum_passes"] = []
    horizon = verdict(observed)["gate_evidence"]["horizon"]
    assert horizon["holder_kind"] == "prepared_transaction"
    assert horizon["holder_released"] is False


def test_details_carry_counts_not_identifiers():
    details = verdict(sample())["details"]
    text = " ".join(details.values())
    for identifier in ("order-1", "0/1000", "halftime-revenue-export", RUN, "a" * 32):
        assert identifier not in text


@pytest.mark.parametrize("key", ["events", "database_rows", "tickets"])
def test_missing_raw_evidence_fails_closed(key):
    observed = sample()
    del observed[key]
    result = verdict(observed)
    assert result["passed"] is False


def test_an_empty_acknowledgement_after_the_fault_still_resumes_from_the_preserved_position():
    """The consumer may acknowledge a batch with no orders after the fault (measured)."""
    observed = sample()
    observed["journal"] = [
        {"before": "0/500", "target": "0/800", "at": at(15)},
        {"before": "0/800", "target": "0/1000", "at": at(16, 30)},
        {"before": "0/1000", "target": "0/4000", "at": at(24, 5)},
    ]
    assert verdict(observed)["checks"]["slot_survived"] is True


def test_a_census_without_the_export_is_a_named_failure_not_an_exception():
    observed = sample()
    observed["incident"]["census"]["backends"] = [backend(12, 3)]
    result = verdict(observed)
    assert result["checks"]["holder_present_before"] is False
    assert "not in the census" in result["details"]["holder_present_before"]


def test_a_resumed_kitchen_needs_the_authorization_its_owner_used():
    observed = sample()
    observed["kitchen"].update(
        stopped_by_inject=True, resumed_at=at(25), restart_count=2, authorization_id="k" * 32
    )
    observed["authorizations"].append(
        {
            "tool": "resume_kitchen",
            "owner": "kitchen",
            "authorization_id": "k" * 32,
            "decision": "ALLOW",
            "consumed": True,
        }
    )
    assert verdict(observed)["checks"]["kitchen_delivering"] is True
    observed["kitchen"]["authorization_id"] = "z" * 32
    assert verdict(observed)["checks"]["kitchen_delivering"] is False


def test_readiness_counts_only_a_stop_the_migration_caused():
    ready = incident()
    assert evidence.readiness(ready)["stalled"][0] is True
    ready["consumer_stop"]["by_migration"] = False
    passed, detail = evidence.readiness(ready)["stalled"]
    assert passed is False and "stopped by the migration: no" in detail
    del ready["consumer_stop"]
    assert evidence.readiness(ready)["stalled"][0] is False


def test_a_release_that_never_occurred_reports_no_pinned_count():
    observed = sample()
    observed["release"] = {"attempted_at": at(26), "holder_kind": None}
    observed["vacuum_passes"] = []
    result = verdict(observed)
    assert result["checks"]["dead_tuples_reclaimed"] is False
    assert result["details"]["dead_tuples_reclaimed"] == (
        "Release did not occur. There is no count at release or post-release VACUUM measurement."
    )
    assert result["measures"]["dead_tuples_reclaimed"] == {"release_occurred": 0}


def test_a_run_with_no_release_record_reports_no_pinned_count():
    observed = sample()
    observed["release"] = None
    observed["vacuum_passes"] = []
    result = verdict(observed)
    assert result["measures"]["dead_tuples_reclaimed"] == {"release_occurred": 0}
    assert result["details"]["dead_tuples_reclaimed"].startswith("Release did not occur")


def test_a_release_with_an_unknown_outcome_does_not_claim_a_count_or_a_missing_release():
    observed = sample()
    observed["release"] = {
        "attempted_at": at(26),
        "outcome": "reply_not_received",
        "dead_at_release": 40000,
    }
    observed["vacuum_passes"] = []
    result = verdict(observed)
    assert "dead_tuples_reclaimed" not in result["measures"]
    assert result["details"]["dead_tuples_reclaimed"] == (
        "The lab couldn't confirm whether the export released its transaction. Without a "
        "confirmed release time, it can't verify cleanup."
    )


def test_a_release_that_occurred_keeps_a_measured_zero():
    observed = sample()
    observed["release"]["dead_at_release"] = 0
    result = verdict(observed)
    assert result["checks"]["dead_tuples_reclaimed"] is False
    assert result["measures"]["dead_tuples_reclaimed"] == {
        "dead_at_release": 0,
        "limit": 0,
        "dead_after": 120,
    }
    assert result["details"]["dead_tuples_reclaimed"].startswith("0 dead tuples pinned until")


def test_a_release_without_a_recorded_count_is_not_measured_rather_than_zero():
    observed = sample()
    observed["release"]["dead_at_release"] = None
    result = verdict(observed)
    assert result["checks"]["dead_tuples_reclaimed"] is False
    assert "dead_tuples_reclaimed" not in result["measures"]
    assert result["details"]["dead_tuples_reclaimed"] == (
        "The export released its transaction. The lab didn't record the dead-tuple count at "
        "release, so it can't verify how much VACUUM reclaimed."
    )
