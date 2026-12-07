"""Fail closed when a live Midweek receipt could report a misleading success."""

import ast
import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "experiments/scenarios/live-midweek/checks.py"
spec = importlib.util.spec_from_file_location("midweek_v2_receipt_checks", SOURCE)
assert spec is not None and spec.loader is not None
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)

#: The menu app first, then the checkout: the tests below change ``[1]``, the checkout.
IN_ORDER = ("menu-app-service", "checkout-service")


def window():
    return [
        {
            "service": name,
            "attempts": 2400,
            "committed": 2400,
            "errors": 0,
            "versions": [2],
            "incomplete_tail_lines": 0,
        }
        for name in IN_ORDER
    ]


def pinning():
    return {
        "metric": {
            "Metric": {
                "MetricName": "DatabaseConnectionsCurrentlySessionPinned",
                "Dimensions": [
                    {"Name": "ProxyName", "Value": "dedicated-test-proxy"},
                    {"Name": "TargetRole", "Value": "READWRITE"},
                    {"Name": "TargetGroup", "Value": "default"},
                ],
            },
            "Stat": "Sum",
            "Period": 60,
        },
        "datapoints": [{"timestamp": "2026-09-16T12:02:00+00:00", "value": 10}],
    }


def test_recent_healthy_window_passes():
    checks.healthy_window(window(), 2)


@pytest.mark.parametrize(
    "change",
    [
        {"attempts": 400, "committed": 0, "errors": 400, "succeeded": 100000},
        {"attempts": 2400, "committed": 2390, "errors": 0},
        {"versions": [1, 2]},
        {"incomplete_tail_lines": 1},
        {"service": "menu-app-service"},
    ],
)
def test_cumulative_success_mixed_version_or_incomplete_receipt_cannot_pass(change):
    services = window()
    services[1].update(change)
    with pytest.raises(RuntimeError):
        checks.healthy_window(services, 2)


@pytest.mark.parametrize("defect", ["missing", "stale", "future", "reader", "average", "zero"])
def test_missing_or_wrong_metric_does_not_establish_pinning(defect):
    series = pinning()
    if defect == "missing":
        series["datapoints"] = []
    elif defect == "stale":
        series["datapoints"][0]["timestamp"] = "2026-09-16T11:59:00+00:00"
    elif defect == "future":
        series["datapoints"][0]["timestamp"] = "2026-09-16T12:05:00+00:00"
    elif defect == "reader":
        series["metric"]["Metric"]["Dimensions"][1]["Value"] = "READONLY"
    elif defect == "average":
        series["metric"]["Stat"] = "Average"
    else:
        series["datapoints"][0]["value"] = 0
    with pytest.raises(RuntimeError):
        checks.positive_writer_pinning(
            series, "2026-09-16T12:01:00+00:00", "2026-09-16T12:03:00+00:00"
        )


def test_fresh_writer_pinning_is_accepted():
    assert (
        checks.positive_writer_pinning(
            pinning(), "2026-09-16T12:01:00+00:00", "2026-09-16T12:03:00+00:00"
        )[0]["value"]
        == 10
    )


def test_two_acks_from_one_service_do_not_authorize_eviction():
    state = {
        "service": "menu-app-service",
        "config_version": 2,
        "redundant_set": False,
        "run_id": "current",
    }
    with pytest.raises(RuntimeError):
        checks.recovery_acknowledgements([state, copy.deepcopy(state)], 2, "current")


@pytest.mark.parametrize(
    "field,value", [("config_version", 1), ("redundant_set", True), ("run_id", "previous")]
)
def test_stale_or_incorrect_ack_does_not_authorize_eviction(field, value):
    states = [
        {"service": name, "config_version": 2, "redundant_set": False, "run_id": "current"}
        for name in IN_ORDER
    ]
    states[1][field] = value
    with pytest.raises(RuntimeError):
        checks.recovery_acknowledgements(states, 2, "current")


def test_success_and_failed_request_are_independently_reconciled():
    result = checks.order_reconciliation({"accepted"}, {"timed-out"}, {"accepted"})
    assert result["exact_set_equality"]
    assert not result["error_ids_committed"]


def test_missing_order_and_ambiguous_timeout_are_exposed():
    result = checks.order_reconciliation({"reported-success"}, {"timed-out"}, {"timed-out"})
    assert result["missing_from_database"] == ["reported-success"]
    assert result["error_ids_committed"] == ["timed-out"]
    assert not result["exact_set_equality"]


@pytest.mark.parametrize(
    "cycles,expected_error",
    [
        ([{"number": 1, "run_id": "a"}, {"number": 1, "run_id": "b"}], "distinct receipt"),
        ([{"number": 1, "run_id": "a"}, {"number": 2, "run_id": "a"}], "reused a run identity"),
    ],
)
def test_offline_auditor_rejects_reused_trial_receipts(tmp_path, cycles, expected_error):
    (tmp_path / "protocol.json").write_text(json.dumps({"scheduled_cycles": 2}))
    (tmp_path / "summary.json").write_text(json.dumps({"status": "PASS", "cycles": cycles}))
    result = subprocess.run(  # noqa: S603 - fixed local auditor and pytest-owned directory
        [sys.executable, str(SOURCE.with_name("audit_receipts.py")), str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert expected_error in result.stderr


def test_continued_answer_preserves_both_fragments_without_reasoning_or_steering():
    messages = [
        {"role": "assistant", "content": [{"text": "I will inspect the database."}]},
        {"role": "user", "content": [{"toolResult": {"status": "success"}}]},
        {
            "role": "assistant",
            "content": [
                {"reasoningContent": {"text": "not answer text"}},
                {"text": "The evidence sh"},
            ],
        },
        {"role": "user", "content": [{"text": "Continue exactly where you left off."}]},
        {"role": "assistant", "content": [{"text": "ows pinning."}]},
    ]
    fragments = checks.terminal_answer_fragments(messages)
    assert "".join(fragment["text"] for fragment in fragments) == "The evidence shows pinning."
    assert [fragment["message_index"] for fragment in fragments] == [2, 4]


def test_embedded_runner_programs_are_valid_before_any_aws_invocation():
    """Outer Python syntax does not catch incorrectly escaped remote programs."""
    programs = 0
    for path in SOURCE.parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value.startswith("\nimport "):
                    compile(node.value, f"{path.name}:remote-program", "exec")
                    programs += 1
    assert programs >= 5


def test_a_completed_shutdown_matches_its_actual_process():
    identity = {"run_id": "run", "service": "a", "process_id": "process"}
    result = checks.graceful_processes(
        [
            {"type": "process_start", **identity},
            {"type": "traffic_drained", "complete": True, **identity},
        ]
    )
    assert result == {"started_processes": 1, "completed_drains": 1}


@pytest.mark.parametrize("defect", ["missing", "incomplete", "wrong_process", "duplicate"])
def test_absent_incomplete_or_reused_shutdown_proof_cannot_pass(defect):
    identity = {"run_id": "run", "service": "a", "process_id": "process"}
    start = {"type": "process_start", **identity}
    drain = {"type": "traffic_drained", "complete": True, **identity}
    events = [start, drain]
    if defect == "missing":
        events.pop()
    elif defect == "incomplete":
        drain["complete"] = False
    elif defect == "wrong_process":
        drain["process_id"] = "another-process"
    else:
        events.append(drain.copy())
    with pytest.raises(RuntimeError):
        checks.graceful_processes(events)
