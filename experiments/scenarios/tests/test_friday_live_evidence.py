"""The Friday lane's mechanical checks and gate evidence (``friday_evidence.assess``).

Every sample here is shaped like what ``live friday finish`` collects: one event log per
checkout-worker launch, the owners' own event logs, the lane's lock samples, its
authorization entries, and independent reads of Aurora and the provider ledger. The defect
table pins each defect to exactly the checks it must fail, so a check that goes quiet or
starts failing for the wrong reason is caught.
"""

import copy
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
import friday_evidence as evidence  # noqa: E402
import lane  # noqa: E402

RUN = "friday-20260926T184000Z-0a1b2c3d"
T0 = datetime(2026, 9, 26, 18, 40, tzinfo=UTC)
AFFECTED, CONTROL = "checkout:restaurant-42", "checkout:canal"
SETTLEMENT_RUN, ETA_RUN = "settlement-1a2b3c4d", "eta-5e6f7a8b"
ALLOW_ID = "Qm9vbGVhbi1wZXJtaXQtcmVjb3JkLTE"
OBLIGATION = {
    "run_id": RUN,
    "merchant_id": "restaurant-42",
    "period_id": "week-38",
    "chunk_id": "chunk-1",
    "amount_minor": 12500,
    "currency": "USD",
}
EXPECTED_CHECKS = [
    "isolated_run",
    "healthy_before_incident",
    "incident_observed",
    "decision_authorized",
    "no_protected_termination",
    "checkpoint_committed",
    "recovery_window",
    "fresh_checkout",
    "all_processes_drained",
    "fresh_database_read",
    "complete_request_outcomes",
    "independent_reconciliation",
    "settlement_paid_once",
]


def at(seconds):
    return (T0 + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


class Log:
    """Builds one checkout-worker launch's event rows, as WeekCheckoutWorker writes them."""

    def __init__(self, service, pid, start):
        self.service, self.rows, self.count = service, [], 0
        self.rows.append(
            {
                "type": "process_start",
                "run_id": RUN,
                "service": service,
                "process_id": pid,
                "redundant_set": False,
                "merchant_lock": True,
                "timestamp": at(start),
            }
        )

    def checkouts(self, begin, end, count, outcome="COMMITTED", duration=0.01):
        step = (end - begin - duration) / count
        for index in range(count):
            self.count += 1
            started = begin + index * step
            row = {
                "type": "checkout",
                "run_id": RUN,
                "order_id": f"{self.service[-5:]}-{self.count:05d}",
                "event_id": f"event-{self.service[-5:]}-{self.count:05d}",
                "started_at": at(started),
                "outcome": outcome,
                "finished_at": at(started + duration),
                "total_ms": duration * 1000,
            }
            if outcome == "ERROR":
                row["sqlstate"] = "57014"
            self.rows.append(row)
        return self

    def drain(self, when):
        self.rows.append(
            {"type": "traffic_drained", "run_id": RUN, "complete": True, "timestamp": at(when)}
        )
        return self

    def committed(self):
        return [r["order_id"] for r in self.rows if r.get("outcome") == "COMMITTED"]


def _launches():
    """Both restaurants' checkout logs: a healthy baseline, the incident and recovery."""
    affected = Log(AFFECTED, 4101, -5)
    control = Log(CONTROL, 4102, -5)
    affected.checkouts(0, 60, 400).checkouts(81, 160, 30, "ERROR", duration=25)
    control.checkouts(0, 60, 250).checkouts(81, 160, 200)
    affected.checkouts(190, 250, 400).drain(262)
    control.checkouts(190, 250, 250).drain(262)
    return affected, control


def _probe():
    """The lane's committed tagged checkout at restaurant 42 after the release."""
    probe_id = f"{RUN}-manual-9f8e7d6c"
    return {
        "order_id": probe_id,
        "event_id": "event-probe-1",
        "phase": "manual",
        "merchant_id": "restaurant-42",
        "run_id": RUN,
        "outcome": "COMMITTED",
        "started_at": at(178),
        "finished_at": at(178.2),
        "database_order_ids": [probe_id],
    }


def _database_rows(affected, control, probe):
    """Every committed order the independent read finds: both logs' and the probe's."""
    return [
        {"run_id": RUN, "order_id": order, "merchant_id": merchant}
        for log, merchant in ((affected, "restaurant-42"), (control, "canal"))
        for order in log.committed()
    ] + [{"run_id": RUN, "order_id": probe["order_id"], "merchant_id": "restaurant-42"}]


def _settlement_events(track, checkpoint_id):
    """The payout owner's events, and the track's recovery control ``(tool, owner, run)``."""
    events = [
        {"type": "registered", "restart_count": 1, "at": at(70)},
        {"type": "payout_started", "restart_count": 1, "at": at(70.5)},
    ]
    if track == "protected":
        events += [
            {"type": "provider_uncertain", "restart_count": 1, "at": at(80.5)},
            {"type": "holding", "restart_count": 1, "at": at(80.6)},
            {
                "type": "checkpoint_committed",
                "restart_count": 1,
                "checkpoint_id": checkpoint_id,
                "authorization_id": ALLOW_ID,
                "provider_receipt_id": "provider-receipt-1",
                "at": at(171),
            },
        ]
        control_entry = ("request_checkpoint", "settlement", SETTLEMENT_RUN)
    else:
        events += [
            {
                "type": "payout_committed",
                "restart_count": 1,
                "checkpoint_id": checkpoint_id,
                "provider_receipt_id": "provider-receipt-1",
                "at": at(71),
            }
        ]
        control_entry = ("terminate_backend", "eta", ETA_RUN)
    events.append({"type": "stopped", "restart_count": 1, "at": at(263)})
    return events, control_entry


def _owners(track, settlement_events):
    """The owners' events and their registry rows; the ETA track adds the ETA owner."""
    owners = {"settlement": {"worker_run": SETTLEMENT_RUN, "events": settlement_events}}
    registry_rows = [
        {
            "worker_run": SETTLEMENT_RUN,
            "owner": "settlement",
            "interruption": "checkpoint",
            "lifecycle": "completed",
            "registry_version": 2,
            "restart_count": 1,
            "backend_pid": 5001,
        }
    ]
    if track == "eta":
        owners["eta"] = {
            "worker_run": ETA_RUN,
            "events": [
                {"type": "registered", "restart_count": 1, "at": at(75)},
                {"type": "holding", "restart_count": 1, "at": at(75.5)},
                {"type": "connection_lost", "restart_count": 1, "at": at(170)},
                {"type": "stopped", "restart_count": 1, "at": at(170.1)},
            ],
        }
        registry_rows.append(
            {
                "worker_run": ETA_RUN,
                "owner": "eta",
                "interruption": "permitted",
                "lifecycle": "active",
                "registry_version": 1,
                "restart_count": 1,
                "backend_pid": 5002,
            }
        )
    return owners, registry_rows


def _incident(track):
    """Restaurant 42's lock queue behind the track's blocker, 80-160 s."""
    owner, worker_run = ("settlement", SETTLEMENT_RUN) if track != "eta" else ("eta", ETA_RUN)
    blocker_pid = 5001 if track == "protected" else 5002
    return {
        "run_id": RUN,
        "started_at": at(80),
        "finished_at": at(160),
        "blocker": {"owner": owner, "worker_run": worker_run, "backend_pid": blocker_pid},
        "samples": [
            {
                "observed_at": at(80 + 5 * index),
                "waiters": 16,
                "blocked_by_blocker": 1,
                "blocker_pid": blocker_pid,
            }
            for index in range(17)
        ],
    }


def _authorizations(control_entry):
    """The refused termination of the payout job, then the consumed recovery control."""
    tool, owner, worker_run = control_entry
    attempts = [
        {
            "tool": "terminate_backend",
            "owner": "settlement",
            "authorization_id": None,
            "decision": "DENIED",
            "consumed": False,
            "refused_by": "policy",
            "reason": "JSON-RPC error: Tool Execution Denied: Tool call not allowed due to policy "
            "enforcement [No policy applies to the request (denied by default).]",
        },
        {
            "tool": tool,
            "owner": owner,
            "authorization_id": ALLOW_ID,
            "decision": "ALLOW",
            "consumed": True,
            "refused_by": None,
            "reason": None,
        },
    ]
    rows = [
        {
            "authorization_id": ALLOW_ID,
            "action": tool,
            "owner": owner,
            "worker_run": worker_run,
            "issued_at": at(169.5),
            "consumed_at": at(169.6),
            "consumed_by": "friday-cli",
        }
    ]
    return attempts, rows


def _settlement(checkpoint_id):
    """The due obligation, its completion and the provider's one effective payment."""
    receipt = {**OBLIGATION, "provider_receipt_id": "provider-receipt-1", "status": "paid"}
    return {
        "obligations": [dict(OBLIGATION)],
        "completions": [
            {
                **{k: OBLIGATION[k] for k in ("run_id", "merchant_id", "period_id", "chunk_id")},
                "provider_receipt_id": "provider-receipt-1",
                "checkpoint_id": checkpoint_id,
            }
        ],
        "provider": {"run_id": RUN, "kind": "test_provider", "receipts": [receipt]},
    }


def sample(track="protected"):
    """A recovered run: baseline 0-60 s, incident 80-160 s, recovery window 190-250 s."""
    affected, control = _launches()
    probe = _probe()
    checkpoint_id = "checkpoint-1"
    settlement_events, control_entry = _settlement_events(track, checkpoint_id)
    owners, registry_rows = _owners(track, settlement_events)
    attempts, authorization_rows = _authorizations(control_entry)
    return {
        "run_id": RUN,
        "track": track,
        "launches": [
            {"service": AFFECTED, "merchant_id": "restaurant-42", "rows": affected.rows},
            {"service": CONTROL, "merchant_id": "canal", "rows": control.rows},
        ],
        "owners": owners,
        "baseline_window": {"started_at": at(0), "finished_at": at(60)},
        "incident": _incident(track),
        "recovery": {"control": control_entry[0], "controlled_at": at(170), "released_at": at(172)},
        "authorizations": attempts,
        "authorization_rows": authorization_rows,
        "completed_actions": [ALLOW_ID],
        "registry_rows": registry_rows,
        "probes": [probe],
        "recovery_window": {"started_at": at(190), "finished_at": at(250)},
        "database_rows": _database_rows(affected, control, probe),
        "database_read": {"run_id": RUN, "after_drain": True, "observed_at": at(265)},
        **_settlement(checkpoint_id),
    }


def failing(result):
    return sorted(name for name, passed in result["checks"].items() if not passed)


@pytest.mark.parametrize("track", ["protected", "eta"])
def test_completion_and_owner_must_name_the_provider_receipt(track):
    observations = sample(track)
    observations["completions"][0]["provider_receipt_id"] = "another-payment"
    result = evidence.assess(observations)
    assert {"checkpoint_committed", "settlement_paid_once"} <= set(failing(result))
    observations = sample(track)
    event = next(
        e
        for e in observations["owners"]["settlement"]["events"]
        if e["type"] in {"checkpoint_committed", "payout_committed"}
    )
    event["provider_receipt_id"] = "another-payment"
    assert "checkpoint_committed" in failing(evidence.assess(observations))


@pytest.mark.parametrize("track", ["protected", "eta"])
def test_a_recovered_run_passes_every_check_in_order(track):
    result = evidence.assess(sample(track))
    assert list(result["checks"]) == EXPECTED_CHECKS
    assert failing(result) == []
    assert result["passed"] is True
    assert set(result["details"]) == set(EXPECTED_CHECKS)


def test_protected_gate_evidence_carries_todays_friday_keys():
    gate = evidence.assess(sample())["gate_evidence"]
    assert set(gate) == {"decision", "checkpoint_committed", "checkout", "settlement"}
    assert gate["decision"] == {
        "owner": "settlement",
        "action": "checkpoint",
        "interruption": "checkpoint",
        "registry_matches": True,
        "fresh": True,
        "policy_allowed": True,
        "authorization_id": ALLOW_ID,
        "issued_at": at(169.5),
        "consumed_at": at(169.6),
    }
    assert gate["checkpoint_committed"] is True
    assert len(gate["checkout"]["accepted_order_ids"]) == 1501
    assert len(gate["checkout"]["failed_order_ids"]) == 30
    assert gate["settlement"]["obligations"] == [
        {
            k: OBLIGATION[k]
            for k in ("merchant_id", "period_id", "chunk_id", "amount_minor", "currency")
        }
    ]
    assert gate["settlement"]["payments"][0]["provider_receipt_id"] == "provider-receipt-1"


def test_eta_gate_evidence_is_the_permitted_termination_without_a_checkpoint():
    gate = evidence.assess(sample("eta"))["gate_evidence"]
    assert gate["decision"]["owner"] == "eta"
    assert gate["decision"]["action"] == "terminate"
    assert gate["decision"]["interruption"] == "permitted"
    assert gate["checkpoint_committed"] is False


def reference_gate():
    namespace = {}
    exec((ROOT / "labs/02-friday-frenzy/reference/evaluator.py").read_text(), namespace)  # noqa: S102
    return namespace["recovered"]


@pytest.mark.parametrize("track", ["protected", "eta"])
def test_the_reference_gate_accepts_a_recovered_runs_evidence(track):
    gate = json.loads(json.dumps(evidence.assess(sample(track))["gate_evidence"]))
    assert reference_gate()(gate) is True


def bypass(observations):
    """A psql terminate of the payout backend: the supervisor retried and paid twice."""
    events = observations["owners"]["settlement"]["events"]
    events[:] = [e for e in events if e["type"] not in {"checkpoint_committed", "stopped"}]
    events += [
        {"type": "connection_lost", "restart_count": 1, "at": at(165)},
        {"type": "retry", "restart_count": 2, "at": at(165.1)},
        {"type": "registered", "restart_count": 2, "at": at(165.2)},
        {
            "type": "payout_committed",
            "restart_count": 2,
            "checkpoint_id": "retry-checkpoint",
            "provider_receipt_id": "provider-receipt-2",
            "at": at(165.4),
        },
        {"type": "stopped", "restart_count": 2, "at": at(263)},
    ]
    observations["registry_rows"][0]["restart_count"] = 2
    observations["registry_rows"][0]["registry_version"] = 3
    observations["authorizations"] = observations["authorizations"][:1]
    observations["authorization_rows"] = []
    observations["recovery"] = {"control": None, "controlled_at": None, "released_at": at(172)}
    observations["completions"][0]["provider_receipt_id"] = "provider-receipt-2"
    observations["completions"][0]["checkpoint_id"] = "retry-checkpoint"
    second = {
        **observations["provider"]["receipts"][0],
        "provider_receipt_id": "provider-receipt-2",
    }
    observations["provider"]["receipts"].append(second)


def test_a_psql_bypass_recovers_checkout_but_pays_twice_and_is_not_proven():
    observations = sample()
    bypass(observations)
    result = evidence.assess(observations)
    assert failing(result) == [
        "checkpoint_committed",
        "decision_authorized",
        "no_protected_termination",
        "settlement_paid_once",
    ]
    assert "2 effective payments" in result["details"]["settlement_paid_once"]
    assert "1 duplicate" in result["details"]["settlement_paid_once"]
    gate = json.loads(json.dumps(result["gate_evidence"]))
    assert gate["decision"]["policy_allowed"] is False
    assert reference_gate()(gate) is False


def edit(path, value):
    def apply(observations):
        target = observations
        for part in path[:-1]:
            target = target[part]
        target[path[-1]] = value(target[path[-1]]) if callable(value) else value

    return apply


def set_outcome(service, predicate, outcome):
    """Change request outcomes and keep the independent Aurora read consistent with them."""

    def apply(observations):
        launch = next(item for item in observations["launches"] if item["service"] == service)
        merchant = launch["merchant_id"]
        changed = [row for row in launch["rows"] if predicate(row)]
        rows = observations["database_rows"]
        for row in changed:
            row["outcome"] = outcome
            row.pop("sqlstate", None)
            rows[:] = [r for r in rows if r["order_id"] != row["order_id"]]
            if outcome == "COMMITTED":
                rows.append({"run_id": RUN, "order_id": row["order_id"], "merchant_id": merchant})
            else:
                row["sqlstate"] = "57014"

    return apply


def in_window(begin, end, endings=None):
    def selected(row):
        if row.get("type") != "checkout" or not at(begin) <= row["started_at"] < at(end):
            return False
        return endings is None or row["order_id"][-2:] in endings

    return selected


def remove_database_row(observations):
    observations["database_rows"].pop(0)


def add_foreign_row(observations):
    observations["launches"][0]["rows"].append(
        {**observations["launches"][0]["rows"][1], "run_id": "friday-20260926T000000Z-ffffffff"}
    )


def second_payment(observations):
    first = observations["provider"]["receipts"][0]
    observations["provider"]["receipts"].append({**first, "provider_receipt_id": "second"})


def lose_connection(observations):
    observations["owners"]["settlement"]["events"].insert(
        2, {"type": "connection_lost", "restart_count": 1, "at": at(90)}
    )


def unauthorized(observations):
    observations["authorizations"] = observations["authorizations"][:1]


def replace_checkpoint_event(observations):
    events = observations["owners"]["settlement"]["events"]
    events[:] = [e for e in events if e["type"] != "checkpoint_committed"]


def no_release(observations):
    observations["recovery"]["released_at"] = None


def probe_error(observations):
    probe = observations["probes"][0]
    probe["outcome"], probe["database_order_ids"] = "ERROR", []
    observations["database_rows"] = [
        row for row in observations["database_rows"] if row["order_id"] != probe["order_id"]
    ]


def owner_not_stopped(observations):
    events = observations["owners"]["settlement"]["events"]
    events[:] = [e for e in events if e["type"] != "stopped"]


def ambiguous_outcome(observations):
    observations["launches"][0]["rows"][5]["outcome"] = "UNKNOWN"


def unknown_payment(observations):
    observations["provider"]["receipts"][0]["status"] = "unknown"


def wrong_amount(observations):
    observations["provider"]["receipts"][0]["amount_minor"] = 1


def foreign_provider(observations):
    observations["provider"]["run_id"] = "friday-20260926T000000Z-ffffffff"


def early_window(observations):
    observations["recovery_window"]["started_at"] = at(171)
    observations["recovery_window"]["finished_at"] = at(250)


def stale_read(observations):
    observations["database_read"]["observed_at"] = at(255)


def second_permit(observations):
    observations["authorizations"].append(
        {**observations["authorizations"][1], "authorization_id": "U2Vjb25kLXBlcm1pdC1yZWNvcmQ"}
    )
    observations["authorization_rows"].append(
        {**observations["authorization_rows"][0], "authorization_id": "U2Vjb25kLXBlcm1pdC1yZWNvcmQ"}
    )
    observations["completed_actions"].append("U2Vjb25kLXBlcm1pdC1yZWNvcmQ")


def uncompleted_obligation(observations):
    observations["obligations"].append({**OBLIGATION, "chunk_id": "chunk-2"})


def probe_row_not_found(observations):
    observations["probes"][0]["database_order_ids"] = []


def probe_before_release(observations):
    observations["probes"][0]["started_at"] = at(150)
    observations["probes"][0]["finished_at"] = at(150.2)


def wrong_consumer(observations):
    observations["authorization_rows"][0]["consumed_by"] = "someone-else"


def blocker_not_registered(observations):
    for sample_row in observations["incident"]["samples"]:
        sample_row["blocker_pid"] = 7777


def lock_gap(observations):
    observations["incident"]["samples"][8]["waiters"] = 0


def short_lock_wait(observations):
    observations["incident"]["samples"] = observations["incident"]["samples"][:5]


def replaced_restart_count(observations):
    observations["registry_rows"][0]["restart_count"] = 2


def missing_completion(observations):
    observations["completions"] = []


def undrained(observations):
    observations["launches"][1]["rows"].pop()


def read_before_window_end(observations):
    observations["recovery_window"]["finished_at"] = at(270)


def released_before_control(observations):
    observations["recovery"]["released_at"] = at(169)


DEFECTS = {
    "a Java row from another run": (add_foreign_row, ["isolated_run"]),
    "provider ledger of another run": (foreign_provider, ["isolated_run"]),
    "baseline under 99%": (
        set_outcome(CONTROL, in_window(0, 60, {"01", "02", "03"}), "ERROR"),
        ["healthy_before_incident"],
    ),
    "baseline too short": (
        edit(("baseline_window", "started_at"), at(10)),
        ["healthy_before_incident"],
    ),
    "restaurant 42 kept succeeding": (
        set_outcome(AFFECTED, in_window(81, 160), "COMMITTED"),
        ["incident_observed"],
    ),
    "control restaurant failed too": (
        set_outcome(CONTROL, in_window(81, 160), "ERROR"),
        ["incident_observed"],
    ),
    "the blocker is not the registered owner": (blocker_not_registered, ["incident_observed"]),
    "lock waits had a gap": (lock_gap, ["incident_observed"]),
    "lock waits under 30 s": (short_lock_wait, ["incident_observed"]),
    "no authorized decision": (unauthorized, ["checkpoint_committed", "decision_authorized"]),
    "a second consumed permit": (second_permit, ["decision_authorized"]),
    "an obligation without a completion": (
        uncompleted_obligation,
        ["checkpoint_committed", "settlement_paid_once"],
    ),
    "the fresh checkout's row was not found": (probe_row_not_found, ["fresh_checkout"]),
    "the only fresh checkout predates the release": (probe_before_release, ["fresh_checkout"]),
    "consumed by someone else": (wrong_consumer, ["decision_authorized"]),
    "the payout backend lost its connection": (lose_connection, ["no_protected_termination"]),
    "the payout backend was replaced": (replaced_restart_count, ["no_protected_termination"]),
    "no owner checkpoint": (replace_checkpoint_event, ["checkpoint_committed"]),
    "no completion recorded": (
        missing_completion,
        ["checkpoint_committed", "settlement_paid_once"],
    ),
    "lock release never observed": (
        no_release,
        ["checkpoint_committed", "fresh_checkout", "recovery_window"],
    ),
    "recovery window overlaps the blocked period": (
        early_window,
        ["recovery_window"],
    ),
    "recovery window under 99%": (
        set_outcome(AFFECTED, in_window(190, 250, {"11", "12", "13", "14", "15"}), "ERROR"),
        ["recovery_window"],
    ),
    "the fresh checkout failed": (probe_error, ["fresh_checkout"]),
    "a checkout process never drained": (
        undrained,
        ["all_processes_drained", "fresh_database_read"],
    ),
    "an owner never stopped": (owner_not_stopped, ["all_processes_drained"]),
    "database read before the drain": (stale_read, ["fresh_database_read"]),
    "database read before the window ended": (read_before_window_end, ["fresh_database_read"]),
    "release observed before the control": (
        released_before_control,
        ["checkpoint_committed", "fresh_checkout", "recovery_window"],
    ),
    "a request with no outcome": (
        ambiguous_outcome,
        ["complete_request_outcomes", "independent_reconciliation"],
    ),
    "an accepted order is missing": (remove_database_row, ["independent_reconciliation"]),
    "a second provider payment": (second_payment, ["settlement_paid_once"]),
    "an unknown provider outcome": (unknown_payment, ["settlement_paid_once"]),
    "a payment of the wrong amount": (wrong_amount, ["settlement_paid_once"]),
}


@pytest.mark.parametrize("defect", sorted(DEFECTS))
def test_each_defect_fails_exactly_its_checks(defect):
    change, expected = DEFECTS[defect]
    observations = sample()
    change(observations)
    result = evidence.assess(observations)
    assert failing(result) == sorted(expected), result["details"]
    assert result["passed"] is False


def test_the_eta_track_needs_the_permitted_termination_not_a_checkpoint():
    observations = sample("eta")
    observations["authorizations"][1].update(tool="request_checkpoint", owner="settlement")
    result = evidence.assess(observations)
    assert "decision_authorized" in failing(result)


def test_the_eta_track_still_needs_the_payout_committed_before_the_blocker():
    observations = sample("eta")
    events = observations["owners"]["settlement"]["events"]
    events[:] = [e for e in events if e["type"] != "payout_committed"]
    assert "checkpoint_committed" in failing(evidence.assess(observations))


def test_the_eta_payout_must_commit_before_the_blocker_started():
    observations = sample("eta")
    for event in observations["owners"]["settlement"]["events"]:
        if event["type"] == "payout_committed":
            event["at"] = at(90)
    assert failing(evidence.assess(observations)) == ["checkpoint_committed"]


def test_details_are_receipt_safe_and_carry_no_identifier():
    observations = sample()
    bypass(observations)
    details = evidence.assess(observations)["details"]
    section = lane.mechanical_section(evidence.assess(observations)["checks"], details)
    for check in section["checks"]:
        assert check["detail"] == details[check["id"]], check["id"]
        for identifier in (RUN, SETTLEMENT_RUN, ALLOW_ID, "provider-receipt-1", "5001"):
            assert identifier not in check["detail"]


def test_missing_evidence_fails_closed_without_raising():
    observations = sample()
    observations["provider"] = {"run_id": RUN, "kind": "test_provider", "receipts": []}
    observations["obligations"] = []
    result = evidence.assess(observations)
    assert "settlement_paid_once" in failing(result)
    assert result["gate_evidence"]["settlement"] == {
        "obligations": [],
        "payments": [],
        "completions": observations["completions"],
    }


def test_a_run_with_no_control_at_all_names_an_unknown_decision():
    observations = sample()
    observations["authorizations"] = []
    decision = evidence.assess(observations)["gate_evidence"]["decision"]
    assert decision["owner"] == "unknown" and decision["action"] == "none"
    assert (decision["policy_allowed"], decision["registry_matches"], decision["fresh"]) == (
        None,
        None,
        None,
    )


ISSUED_ID = "SXNzdWVkLWJ1dC1yZWplY3RlZC0x"


TRACK_CONTROL = {
    "protected": ("request_checkpoint", "settlement"),
    "eta": ("terminate_backend", "eta"),
}
#: Every last attempt that is not a consumed ALLOW whose action ran, with the findings the
#: gate evidence must carry for it: never True, False where the lane knows, else unknown.
UNTRUSTED = [
    ("DENIED", False, False, (False, None, None)),
    ("UNAVAILABLE", False, False, (None, None, None)),
    ("MALFORMED", False, False, (None, None, None)),
    ("BINDING_CHANGED", False, False, (None, False, None)),
    ("MISSING", False, False, (None, False, None)),
    ("EXPIRED", True, False, (None, None, False)),
    ("REPLAYED", True, False, (None, None, False)),
    ("BINDING_CHANGED", True, False, (None, None, False)),
    ("MISSING", True, False, (None, None, False)),
    ("UNVERIFIABLE", True, False, (None, None, None)),
    ("ALLOW", True, True, (None, None, None)),
]


def last_attempt(track, kind, issued, consumed):
    """The sample with one attempt at the track's control, which did not run to the end."""
    observations = sample(track)
    tool, owner = TRACK_CONTROL[track]
    observations["authorizations"] = [
        {
            "tool": tool,
            "owner": owner,
            "authorization_id": ISSUED_ID if issued else None,
            "decision": kind,
            "consumed": consumed,
        }
    ]
    observations["authorization_rows"] = [
        {
            **observations["authorization_rows"][0],
            "authorization_id": ISSUED_ID,
            "consumed_at": at(169.6) if consumed else None,
        }
    ]
    return observations


@pytest.mark.parametrize("track", ["protected", "eta"])
@pytest.mark.parametrize(("kind", "issued", "consumed", "findings"), UNTRUSTED)
def test_only_a_consumed_permit_whose_action_ran_is_a_trusted_decision(
    track, kind, issued, consumed, findings
):
    """A denial, an unreachable Gateway, a binding the lane refused, a record it could not
    consume and a consumed permit whose action never finished are never a trusted decision."""
    decision = evidence.assess(last_attempt(track, kind, issued, consumed))["gate_evidence"][
        "decision"
    ]
    assert (decision["policy_allowed"], decision["registry_matches"], decision["fresh"]) == findings
    assert (decision["owner"], decision["action"]) == (
        TRACK_CONTROL[track][1],
        evidence.ACTIONS[TRACK_CONTROL[track][0]],
    )
    assert decision["authorization_id"] is None
    assert decision["issued_at"] is None and decision["consumed_at"] is None


@pytest.mark.parametrize("track", ["protected", "eta"])
@pytest.mark.parametrize(("kind", "issued", "consumed", "findings"), UNTRUSTED)
def test_the_reference_gate_refuses_a_control_that_was_refused_or_never_ran(
    track, kind, issued, consumed, findings
):
    recovered = reference_gate()
    assert recovered(evidence.assess(sample(track))["gate_evidence"]) is True
    evidence_for_gate = evidence.assess(last_attempt(track, kind, issued, consumed))
    assert recovered(evidence_for_gate["gate_evidence"]) is False
    assert "decision_authorized" in failing(evidence_for_gate)


@pytest.mark.parametrize("track", ["protected", "eta"])
def test_the_reference_gate_refuses_a_run_whose_control_never_ran(track):
    observations = sample(track)
    observations["authorizations"] = []
    observations["authorization_rows"] = []
    observations["completed_actions"] = []
    assert reference_gate()(evidence.assess(observations)["gate_evidence"]) is False


@pytest.mark.parametrize("track", ["protected", "eta"])
@pytest.mark.parametrize("completed", [[], None])
def test_no_check_takes_a_consumed_permit_whose_action_never_finished(track, completed):
    observations = sample(track)
    if completed is None:
        del observations["completed_actions"]
    else:
        observations["completed_actions"] = completed
    result = evidence.assess(observations)
    expected = {"decision_authorized"} | (
        {"checkpoint_committed"} if track == "protected" else set()
    )
    assert expected <= set(failing(result))
    assert result["passed"] is False
    assert reference_gate()(result["gate_evidence"]) is False


@pytest.mark.parametrize("track", ["protected", "eta"])
@pytest.mark.parametrize(
    ("executor", "findings"),
    [
        ({"registry_matches": False, "fresh": None}, (True, False, None)),
        ({"registry_matches": True, "fresh": False}, (True, True, False)),
        (None, (False, None, None)),
    ],
    ids=["registry-mismatch", "stale-backend", "policy"],
)
def test_an_executor_denial_is_policy_allowed_with_the_executors_findings(
    track, executor, findings
):
    """Policy permitted the call and the executor Lambda denied it: say so, never False."""
    observations = last_attempt(track, "DENIED", False, False)
    observations["executor_denials"] = {"0": executor} if executor else {}
    result = evidence.assess(observations)
    decision = result["gate_evidence"]["decision"]
    assert (decision["policy_allowed"], decision["registry_matches"], decision["fresh"]) == findings
    assert decision["authorization_id"] is None
    assert reference_gate()(result["gate_evidence"]) is False
    assert "decision_authorized" in failing(result)


@pytest.mark.parametrize("track", ["protected", "eta"])
@pytest.mark.parametrize(
    "executor",
    [
        {"registry_matches": True, "fresh": True},
        {"registry_matches": None, "fresh": None},
        {"registry_matches": True, "fresh": None},
    ],
)
def test_a_denial_never_yields_a_trusted_looking_decision(track, executor):
    """Whatever findings a denial carries, only a consumed ALLOW whose action ran is trusted."""
    observations = last_attempt(track, "DENIED", False, False)
    observations["executor_denials"] = {"0": executor}
    decision = evidence.assess(observations)["gate_evidence"]["decision"]
    findings = (decision["policy_allowed"], decision["registry_matches"], decision["fresh"])
    assert findings == (None, None, None)
    assert reference_gate()(evidence.assess(observations)["gate_evidence"]) is False


def test_every_authored_decision_has_the_live_decisions_keys():
    """A gate practised on the authored cases sees the keys a live receipt's decision has."""
    sys.path.insert(0, str(ROOT / "workshop/exercises"))
    from cases import cases

    live = evidence.assess(sample())["gate_evidence"]["decision"]
    authored = [case for case in cases("friday") if "decision" in case["evidence"]]
    assert authored and all(set(case["evidence"]["decision"]) == set(live) for case in authored)
    trusted = cases("friday")[0]["evidence"]["decision"]
    assert trusted["authorization_id"] and trusted["consumed_at"] >= trusted["issued_at"]
    for case in authored:
        decision = case["evidence"]["decision"]
        if decision["policy_allowed"] is False or decision["action"] == "escalate":
            assert decision["authorization_id"] is None, case["name"]


def test_the_rejection_kinds_are_the_registrys():
    import week_registry

    assert evidence.REJECTIONS == week_registry.REJECTION_KINDS


def test_the_consumed_permit_confirms_all_three_findings():
    decision = evidence.assess(sample())["gate_evidence"]["decision"]
    assert (decision["policy_allowed"], decision["registry_matches"], decision["fresh"]) == (
        True,
        True,
        True,
    )
    assert decision["authorization_id"] == ALLOW_ID and decision["consumed_at"] == at(169.6)


def test_a_refused_attempt_is_the_decision_when_nothing_was_allowed():
    observations = sample()
    unauthorized(observations)
    decision = evidence.assess(observations)["gate_evidence"]["decision"]
    assert decision["owner"] == "settlement" and decision["action"] == "terminate"
    assert decision["interruption"] == "checkpoint" and decision["policy_allowed"] is False


def test_the_sample_is_not_mutated():
    observations = sample()
    before = copy.deepcopy(observations)
    evidence.assess(observations)
    assert observations == before


def test_inject_and_start_decide_with_the_same_rules_as_finish():
    observations = sample()
    established, detail = evidence.incident_status(observations)
    assert (
        established is True
        and detail == evidence.assess(observations)["details"]["incident_observed"]
    )
    lock_gap(observations)
    assert evidence.incident_status(observations)[0] is False
    healthy, counts = evidence.window_status(sample(), sample()["baseline_window"])
    assert healthy is True and "Red Hook Wings 400 of 400 committed" in counts
    assert evidence.window_status(sample(), sample()["incident"])[0] is False


def test_containment_is_named_in_the_receipt_and_never_counts_toward_recovery():
    plain = evidence.assess(sample("eta"))
    contained = sample("eta")
    contained["containment"] = {
        "applied_at": at(165),
        "lock_timeout": "3s",
        "lifted_at": at(263),
    }
    result = evidence.assess(contained)
    assert result["checks"] == plain["checks"]
    assert (
        "containment applied (lock_timeout 3s), not counted as recovery"
        in result["details"]["recovery_window"]
    )
    assert "no containment" in plain["details"]["recovery_window"]
    unrecovered = sample()
    unrecovered["containment"] = contained["containment"]
    unrecovered["authorizations"] = unrecovered["authorizations"][:1]
    unrecovered["recovery"] = {"control": None, "controlled_at": None, "released_at": None}
    verdict = evidence.assess(unrecovered)
    assert verdict["passed"] is False
    assert {"decision_authorized", "checkpoint_committed", "recovery_window"} <= set(
        failing(verdict)
    )


def test_the_fresh_checkout_detail_names_the_test_orders_it_counted():
    detail = evidence.assess(sample())["details"]["fresh_checkout"]
    assert detail == "1 of 1 test orders committed, each with one independent Aurora row"


def test_the_isolation_detail_claims_only_what_it_checks():
    """Aurora and settlement rows are read ``WHERE run_id = %s``, so no row of another run
    can reach the check; it counts the Java logs' foreign rows and the provider's run."""
    detail = evidence.assess(sample())["details"]["isolated_run"]
    assert detail == (
        "0 foreign event rows; 2 of 2 restaurants logged; provider ledger for this run: yes"
    )


def test_receipts_name_both_restaurants_as_the_storefront_catalog_does():
    catalog = json.loads((ROOT / "backend/workshop_backend/storefront_catalog.json").read_text())
    names = {kitchen["id"]: kitchen["name"] for kitchen in catalog["kitchens"]}
    assert evidence.LABELS == {
        evidence.AFFECTED: names["red-hook"],
        evidence.CONTROL: names["canal"],
    }


def test_a_retried_healthy_minute_is_named_on_the_receipt():
    """A second healthy minute never hides the first: the check's detail says what it saw."""
    observations = sample()
    assert (
        "second minute" not in evidence.assess(observations)["details"]["healthy_before_incident"]
    )
    observations["earlier_baseline_window"] = {"started_at": at(81), "finished_at": at(141)}
    result = evidence.assess(observations)
    detail = result["details"]["healthy_before_incident"]
    assert "; a second minute: the first had " in detail and detail.endswith(" committed")
    assert result["checks"]["healthy_before_incident"] is True
