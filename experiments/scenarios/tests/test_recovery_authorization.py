"""The recorded proposal is data; only a scoped, unexpired operator grant permits execution."""

from copy import deepcopy
from datetime import UTC, datetime

import pytest
from recovery_authorization import OPERATIONS, SERVICES, authorize

AT = datetime(2026, 9, 17, 12, tzinfo=UTC)
SHA = "a" * 40


def inputs():
    grant = {
        "kind": "isolated-recovery-authorization",
        "approved": True,
        "run_id": "recovery-one",
        "source_sha": SHA,
        "expires_at": "2026-09-17T13:00:00+00:00",
        "services": list(SERVICES),
        "operations": list(OPERATIONS),
        "version": 2,
    }
    proposal = {
        "status": "RECORDED",
        "rationale": "observed incident",
        "recorded_at": "2026-09-17T11:59:00+00:00",
        "evidence_refs": ["observed"],
        "operations": [{"version": 2}],
    }
    events = [
        {
            "phase": "after",
            "time": "2026-09-17T11:58:00+00:00",
            "exception": None,
            "tool": {"name": "read_midweek_workload_evidence", "toolUseId": "observed"},
            "result": {"status": "success"},
        }
    ]
    return grant, proposal, events


def check(grant, proposal, events):
    return authorize(
        grant, proposal, run_id="recovery-one", source_sha=SHA, tool_events=events, at=AT
    )


def test_exact_operator_scope_and_observed_evidence_authorize():
    assert check(*inputs()) == (True, [])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("approved", "true"),
        ("approved", False),
        ("run_id", "recovery-other"),
        ("source_sha", "b" * 40),
        ("expires_at", "2026-09-17T11:00:00+00:00"),
        ("expires_at", "2026-09-17T13:00:00"),
        ("expires_at", "not a date"),
        ("version", True),
        ("version", 3),
        ("services", []),
        ("operations", []),
    ],
)
def test_wrong_expired_or_unapproved_grant_refuses(field, value):
    grant, proposal, events = inputs()
    grant[field] = value
    assert not check(grant, proposal, events)[0]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "MALFORMED"),
        ("rationale", ""),
        ("evidence_refs", []),
        ("evidence_refs", ["invented"]),
        ("evidence_refs", [{}]),
        ("recorded_at", "invalid"),
        ("operations", [{"version": 3}]),
        ("operations", 2),
    ],
)
def test_recorded_does_not_excuse_bad_proposal_evidence(field, value):
    grant, proposal, events = inputs()
    proposal[field] = value
    assert not check(grant, proposal, events)[0]


@pytest.mark.parametrize(
    "mutation",
    [
        {"time": "2026-09-17T12:00:00+00:00"},
        {"result": {"status": "error"}},
        {"phase": "before"},
        {"exception": "denied"},
        {"tool": {"name": "propose_recovery", "toolUseId": "observed"}},
    ],
)
def test_failed_late_or_self_referential_tool_results_are_not_evidence(mutation):
    grant, proposal, events = inputs()
    events[0].update(deepcopy(mutation))
    assert not check(grant, proposal, events)[0]
