"""Live evidence must refuse incomplete repairs independently of authored gates."""

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
from midweek_evidence import SERVICES, assess  # noqa: E402


def sample():
    def at(second):
        return f"2026-09-24T21:{3 + second // 60:02}:{second % 60:02}+00:00"

    events, services, ledger = {}, {}, []
    for service in SERVICES:
        rows = [
            {
                "type": "process_start",
                "run_id": "owned-run",
                "service": service,
                "process_id": service,
                "version": 0,
                "timestamp": "2026-09-24T21:00:00Z",
            },
            {
                "type": "config_ack",
                "service": service,
                "version": 2,
                "redundant_set": False,
                "timestamp": at(90),
            },
            {"type": "soft_eviction", "service": service, "version": 2, "timestamp": at(91)},
        ]
        for i in range(1000):
            order = f"{service}-{i}"
            rows.append(
                {
                    "type": "checkout",
                    "service": service,
                    "order_id": order,
                    "outcome": "COMMITTED",
                    "version": 2,
                    "redundant_set": False,
                    "started_at": at(121),
                    "finished_at": at(122),
                }
            )
            ledger.append({"order_id": order, "run_id": "owned-run"})
        for i in range(1000):
            order = f"baseline-{service}-{i}"
            rows.append(
                {
                    "type": "checkout",
                    "service": service,
                    "order_id": order,
                    "outcome": "COMMITTED",
                    "version": 0,
                    "redundant_set": False,
                    "started_at": "2026-09-24T21:00:20Z",
                    "finished_at": "2026-09-24T21:00:21Z",
                }
            )
            ledger.append({"order_id": order, "run_id": "owned-run"})
        if service == SERVICES[1]:
            rows.extend(
                {
                    "type": "checkout",
                    "service": service,
                    "order_id": f"failed-{i}",
                    "outcome": "ERROR",
                    "version": 1,
                    "redundant_set": False,
                    "started_at": at(10),
                    "finished_at": at(12),
                }
                for i in range(40)
            )
        rows.append(
            {
                "type": "traffic_drained",
                "run_id": "owned-run",
                "service": service,
                "process_id": service,
                "complete": True,
                "timestamp": at(99) if service == SERVICES[0] else at(200),
            }
        )
        services[service] = {
            "run_id": "owned-run",
            "saved_version": 2,
            "saved_redundant_set": False,
            "config_version": 2,
            "redundant_set": False,
            "process_id": service,
        }
        events[service] = rows
    events[SERVICES[0]].extend(
        [
            {
                "type": "process_start",
                "run_id": "owned-run",
                "service": SERVICES[0],
                "process_id": "restarted-a",
                "version": 2,
                "timestamp": at(100),
            },
            {
                "type": "traffic_drained",
                "run_id": "owned-run",
                "service": SERVICES[0],
                "process_id": "restarted-a",
                "complete": True,
                "timestamp": at(220),
            },
        ]
    )
    services[SERVICES[0]]["process_id"] = "restarted-a"
    ledger.append({"order_id": "restart-order", "run_id": "owned-run"})
    return {
        "run_id": "owned-run",
        "recovery_version": 2,
        "events": events,
        "services": services,
        "database_rows": ledger,
        "database_read": {"run_id": "owned-run", "after_drain": True, "observed_at": at(240)},
        "restart": {
            "old_process_id": SERVICES[0],
            "new_process_id": "restarted-a",
            "saved_config_unchanged": True,
        },
        "recovery_window": {"started_at": at(120), "finished_at": at(180)},
        "baseline_window": {
            "started_at": "2026-09-24T21:00:10Z",
            "finished_at": "2026-09-24T21:01:10Z",
        },
        "incident": {
            "run_id": "owned-run",
            "started_at": at(1),
            "finished_at": at(80),
            "pinning_samples": [{"timestamp": at(60), "value": 10}],
            "probe": {
                "run_id": "owned-run",
                "outcome": "ERROR",
                "started_at": at(20),
                "database_order_ids": [],
            },
        },
        "probes": [
            {
                "order_id": "restart-order",
                "phase": "restart",
                "outcome": "COMMITTED",
                "version": 2,
                "started_at": at(101),
            }
        ],
    }


def test_complete_run_requires_exact_independent_ledger():
    result = assess(sample())
    assert result["passed"] is True
    assert result["reconciliation"]["accepted"] == 4001


@pytest.mark.parametrize(
    "missing",
    [
        "one_service",
        "evict_too_early",
        "no_restart",
        "changed_saved_config",
        "restart_probe_too_early",
        "undrained_process",
        "missing_database_row",
        "ambiguous_commit",
        "unexpected_commit",
        "duplicate_request",
        "stale_database_read",
        "wrong_run",
        "no_pinning_sample",
        "stale_pinning_sample",
        "no_incident",
        "short_window",
        "wrong_version",
    ],
)
def test_incomplete_run_cannot_be_recovered(missing):
    data = copy.deepcopy(sample())
    a, b = SERVICES
    if missing == "one_service":
        data["services"][b]["saved_version"] = 1
    elif missing == "evict_too_early":
        next(r for r in data["events"][a] if r["type"] == "soft_eviction")["timestamp"] = (
            "2026-09-24T21:00:01Z"
        )
    elif missing == "no_restart":
        data["restart"]["new_process_id"] = a
    elif missing == "changed_saved_config":
        data["restart"]["saved_config_unchanged"] = False
    elif missing == "restart_probe_too_early":
        data["probes"][0]["started_at"] = "2026-09-24T21:00:00Z"
    elif missing == "undrained_process":
        data["events"][a][-1]["complete"] = False
    elif missing == "missing_database_row":
        data["database_rows"].pop()
    elif missing == "ambiguous_commit":
        data["database_rows"].append({"order_id": "failed-0", "run_id": "owned-run"})
    elif missing == "unexpected_commit":
        data["database_rows"].append({"order_id": "unknown", "run_id": "owned-run"})
    elif missing == "duplicate_request":
        data["probes"].append(data["probes"][0])
    elif missing == "stale_database_read":
        data["database_read"]["after_drain"] = False
    elif missing == "wrong_run":
        data["database_rows"][0]["run_id"] = "another-run"
    elif missing == "no_pinning_sample":
        data["incident"]["pinning_samples"] = []
    elif missing == "stale_pinning_sample":
        data["incident"]["pinning_samples"][0]["timestamp"] = "2026-09-23T21:01:00Z"
    elif missing == "no_incident":
        data["events"][b] = [r for r in data["events"][b] if r.get("outcome") != "ERROR"]
    elif missing == "short_window":
        data["recovery_window"]["finished_at"] = "2026-09-24T21:02:30Z"
    elif missing == "wrong_version":
        next(r for r in data["events"][a] if r["type"] == "checkout")["version"] = 1
    assert assess(data)["passed"] is False


@pytest.mark.parametrize("mutation", ["read_before_drain", "restart_after_window"])
def test_recovery_requires_causal_observation_order(mutation):
    data = sample()
    if mutation == "read_before_drain":
        data["database_read"]["observed_at"] = "2026-09-24T21:00:00Z"
    else:
        data["events"][SERVICES[0]][-2]["timestamp"] = "2026-09-24T21:10:00Z"
    assert assess(data)["passed"] is False


def test_every_check_carries_the_data_it_computed():
    result = assess(sample())
    assert list(result["details"]) == list(result["checks"])
    assert len(result["checks"]) == 14
    assert all(isinstance(text, str) and text for text in result["details"].values())
    details = result["details"]
    assert details["independent_reconciliation"] == (
        "4001 of 4001 accepted orders committed; 0 missing, 0 ambiguous, 0 unexpected"
    )
    assert details["recovery_window"] == (
        "60 s window after recycling and restart; menu-app-service 1000 of 1000 committed, "
        "checkout-service 1000 of 1000 committed"
    )
    assert details["incident_observed"] == (
        "40 of 40 checkout-service requests failed; 1 positive pinning samples; probe ERROR with 0 rows"
    )
    assert details["all_processes_drained"] == "3 of 3 started processes drained"
    assert details["both_services_acknowledged"] == (
        "version 2 acknowledged by menu-app-service, checkout-service"
    )


@pytest.mark.parametrize(
    ("missing", "check", "detail"),
    [
        (
            "missing_database_row",
            "independent_reconciliation",
            "4000 of 4001 accepted orders committed; 1 missing, 0 ambiguous, 0 unexpected",
        ),
        ("undrained_process", "all_processes_drained", "2 of 3 started processes drained"),
        ("wrong_run", "ledger_scope", "4000 of 4001 Aurora rows belong to this run"),
    ],
)
def test_a_failing_check_says_what_it_counted(missing, check, detail):
    data = copy.deepcopy(sample())
    if missing == "missing_database_row":
        data["database_rows"].pop()
    elif missing == "undrained_process":
        data["events"][SERVICES[0]][-1]["complete"] = False
    else:
        data["database_rows"][0]["run_id"] = "another-run"
    result = assess(data)
    assert result["checks"][check] is False
    assert result["details"][check] == detail


def test_an_invalid_reconciliation_reports_its_reason():
    data = copy.deepcopy(sample())
    for rows in data["events"].values():
        for row in rows:
            if row.get("outcome") == "COMMITTED":
                row["outcome"] = "ERROR"
    data["probes"] = []
    result = assess(data)
    assert result["checks"]["independent_reconciliation"] is False
    assert result["details"]["independent_reconciliation"] == (
        "Checkout needs nonempty, disjoint request outcomes."
    )


def _first(data, service, kind):
    return next(r for r in data["events"][service] if r["type"] == kind)


#: Each defect and exactly the checks it must fail, so a defect cannot pass the suite
#: because some other check happened to fail for an unrelated reason.
DEFECTS = {
    "one_service": (
        lambda d: d["services"][SERVICES[1]].update(saved_version=1),
        {"saved_configuration"},
    ),
    "evict_too_early": (
        lambda d: _first(d, SERVICES[0], "soft_eviction").update(timestamp="2026-09-24T21:00:01Z"),
        {"acknowledged_before_recycling"},
    ),
    "no_restart": (
        lambda d: d["restart"].update(new_process_id=SERVICES[0]),
        {"restart_persistence"},
    ),
    "undrained_process": (
        lambda d: d["events"][SERVICES[0]][-1].update(complete=False),
        {"all_processes_drained"},
    ),
    "stale_database_read": (
        lambda d: d["database_read"].update(after_drain=False),
        {"fresh_database_read"},
    ),
    "restart_after_window": (
        lambda d: d["events"][SERVICES[0]][-2].update(timestamp="2026-09-24T21:10:00Z"),
        {"recovery_window", "restart_checkout"},
    ),
    "foreign_process": (
        lambda d: d["events"][SERVICES[0]][0].update(run_id="another-run"),
        {"isolated_run"},
    ),
    "foreign_checkout": (
        lambda d: _first(d, SERVICES[1], "checkout").update(service=SERVICES[0]),
        {"isolated_run", "recovery_window"},
    ),
    "extra_service": (
        lambda d: d["services"].update(other={}),
        {"isolated_run"},
    ),
    "unacknowledged_b": (
        lambda d: d["events"].update(
            {SERVICES[1]: [r for r in d["events"][SERVICES[1]] if r["type"] != "config_ack"]}
        ),
        {"both_services_acknowledged", "acknowledged_before_recycling"},
    ),
    "short_baseline": (
        lambda d: d["baseline_window"].update(finished_at="2026-09-24T21:00:30Z"),
        {"healthy_before_release"},
    ),
    "incident_probe_committed": (
        lambda d: d["incident"]["probe"].update(outcome="COMMITTED"),
        {"incident_observed"},
    ),
    "wrong_version": (
        lambda d: _first(d, SERVICES[0], "checkout").update(version=1),
        {"recovery_window"},
    ),
    "wrong_run": (
        lambda d: d["database_rows"][0].update(run_id="another-run"),
        {"ledger_scope"},
    ),
    "incomplete_outcome": (
        lambda d: d["probes"].append(
            {
                "order_id": "manual-1",
                "phase": "manual",
                "outcome": "TIMEOUT",
                "started_at": "2026-09-24T21:05:00Z",
            }
        ),
        {"complete_request_outcomes"},
    ),
    "missing_database_row": (
        lambda d: d["database_rows"].pop(),
        {"independent_reconciliation"},
    ),
}


@pytest.mark.parametrize("defect", sorted(DEFECTS))
def test_each_defect_fails_exactly_its_own_checks(defect):
    data = copy.deepcopy(sample())
    mutate, expected = DEFECTS[defect]
    mutate(data)
    result = assess(data)
    assert {name for name, passed in result["checks"].items() if not passed} == expected


#: UUID-shaped identifiers as MidweekWorker and CheckoutProbe produce them; two end in an
#: all-decimal group, which reads as a 12-digit account ID.
OLD_A = "3f2a9c1e-7b4d-4e21-9a0c-274619038512"
NEW_A = "5e8d1c2b-0a9f-4c3e-8d7b-123456789012"
PROCESS_B = "c0ffee00-1111-4222-8333-abcdefabcdef"
RESTART_ORDER = "9b1d2e3f-4a5b-4c6d-8e7f-000000000042"


def uuid_sample():
    text = json.dumps(sample())
    for old, new in (
        ('"restarted-a"', f'"{NEW_A}"'),
        ('"restart-order"', f'"{RESTART_ORDER}"'),
    ):
        text = text.replace(old, new)
    data = json.loads(text)
    a, b = SERVICES
    for service, process in ((a, OLD_A), (b, PROCESS_B)):
        for row in data["events"][service]:
            if row.get("process_id") == service:
                row["process_id"] = process
        if data["services"][service]["process_id"] == service:
            data["services"][service]["process_id"] = process
    data["restart"]["old_process_id"] = OLD_A
    return data


def test_uuid_shaped_processes_still_assess_as_recovered():
    assert assess(uuid_sample())["passed"] is True


def test_details_carry_no_process_or_order_identifier():
    details = assess(uuid_sample())["details"]
    for identifier in (OLD_A, NEW_A, PROCESS_B, RESTART_ORDER, "274619038512", "123456789012"):
        assert all(identifier not in text for text in details.values()), identifier


def test_uuid_shaped_runs_produce_a_receipt_the_validator_accepts(tmp_path):
    import lane

    result = assess(uuid_sample())
    section = lane.mechanical_section(result["checks"], result["details"])
    assert [c["detail"] for c in section["checks"]] == list(result["details"].values())
    run = "midweek-20260926T201500Z-0a1b2c3d"
    (tmp_path / "01-midweek-munch/live" / run).mkdir(parents=True)
    lane.write_receipt(
        tmp_path,
        scenario="midweek",
        run_id=run,
        source_revision="0" * 40,
        started_at="2026-09-26T20:15:00Z",
        finished_at="2026-09-26T20:31:07Z",
        mechanical=section,
        participant_gate={"sha256": "a" * 64, "passed": True, "unchanged": True, "error": None},
        authorizations=[],
        scope="Participant-operated synthetic checkout workload.",
    )


def test_a_retried_healthy_minute_is_named_on_the_receipt():
    """A second healthy minute never hides the first: the check's detail says what it saw."""
    data = sample()
    first = assess(data)["details"]["healthy_before_release"]
    assert "second minute" not in first
    data["earlier_baseline_window"] = {
        "started_at": "2026-09-24T20:58:00Z",
        "finished_at": "2026-09-24T20:59:00Z",
    }
    result = assess(data)
    detail = result["details"]["healthy_before_release"]
    assert detail.endswith("; a second minute: the first had 0 of 0 committed")
    assert result["checks"]["healthy_before_release"] is True
