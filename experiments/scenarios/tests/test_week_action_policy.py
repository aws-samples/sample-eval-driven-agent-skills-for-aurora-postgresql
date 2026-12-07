"""The actual Cedar engine enforces protected, permitted and unknown ownership."""

import copy
import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

path = Path(__file__).parents[1] / "live-week/action_policy.py"
spec = importlib.util.spec_from_file_location("week_action_policy", path)
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def observation():
    binding = {
        "run_id": "friday-current",
        "worker_id": "settlement-current",
        "backend_pid": 3456,
        "backend_start": "2026-09-17T11:00:00+00:00",
        "transaction_id": "12345",
        "role": "settlement-role",
    }
    return {
        "observed_at": datetime.now(UTC).isoformat(),
        "database": binding,
        "registry": {
            "binding": copy.deepcopy(binding),
            "version": 1,
            "owner": "settlement",
            "lifecycle": "active",
            "interruption": "checkpoint",
        },
    }


def test_protected_owner_checkpoint_allowed_but_termination_denied():
    observed = observation()
    assert policy.decide("checkpoint", observed["database"], observed)["allowed"]
    assert not policy.decide("terminate", observed["database"], observed)["allowed"]


def test_permitted_eta_termination_requires_its_current_registry():
    observed = observation()
    observed["registry"].update(owner="eta", interruption="permitted")
    assert policy.decide("terminate", observed["database"], observed)["allowed"]
    observed["registry"]["owner"] = "settlement"
    assert not policy.decide("terminate", observed["database"], observed)["allowed"]


@pytest.mark.parametrize("field", policy.BINDING_FIELDS)
def test_changed_database_identity_denies_checkpoint(field):
    observed = observation()
    expected = copy.deepcopy(observed["database"])
    observed["database"][field] = 3457 if field == "backend_pid" else "changed"
    assert not policy.decide("checkpoint", expected, observed)["allowed"]


@pytest.mark.parametrize("age", [-1, 4, 300])
def test_stale_and_future_observations_are_denied(age):
    observed = observation()
    now = datetime.now(UTC)
    observed["observed_at"] = (now - timedelta(seconds=age)).isoformat()
    assert not policy.decide("checkpoint", observed["database"], observed, now=now)["allowed"]


@pytest.mark.parametrize("owner", ["unknown", "", "psql", "settlement-service"])
def test_application_name_or_unknown_owner_cannot_authorize(owner):
    observed = observation()
    observed["registry"]["owner"] = owner
    assert not policy.decide("checkpoint", observed["database"], observed)["allowed"]


def test_no_slot_retirement_without_implemented_backfill_contract():
    observed = observation()
    observed["registry"].update(owner="orders_cdc", lifecycle="retired", interruption="permitted")
    assert not policy.decide("retire_slot", observed["database"], observed)["allowed"]


def test_denied_decision_prevents_dispatch():
    observed = observation()
    calls, retained = [], []
    result = policy.execute_authorized(
        "terminate",
        observed["database"],
        observe=lambda: observed,
        retain=retained.append,
        dispatch=lambda *args: calls.append(args),
    )
    assert result["status"] == "ESCALATED" and not calls and len(retained) == 1


def test_response_loss_is_uncertain_and_never_retried():
    observed = observation()
    calls = []

    def dispatch(*args):
        calls.append(args)
        raise TimeoutError("response lost")

    result = policy.execute_authorized(
        "checkpoint",
        observed["database"],
        observe=lambda: observed,
        retain=lambda _: None,
        dispatch=dispatch,
    )
    assert result["status"] == "UNCERTAIN" and len(calls) == 1


@pytest.mark.parametrize(
    "action,owner", [("resume_consumer", "orders_cdc"), ("resume_kitchen", "kitchen")]
)
def test_delivery_resumption_uses_actual_process_and_resource_identity(action, owner):
    binding = {
        "run_id": "week-current",
        "worker_id": "current-worker",
        "process_id": 42,
        "process_start": "777777",
        "resource_id": owner,
        "resource_generation": "unique-stream",
    }
    observed = {
        "observed_at": datetime.now(UTC).isoformat(),
        "process": copy.deepcopy(binding),
        "registry": {
            "binding": copy.deepcopy(binding),
            "version": 1,
            "owner": owner,
            "lifecycle": "active",
            "interruption": "resume",
        },
    }
    assert policy.decide(action, binding, observed)["allowed"]
    for field in policy.PROCESS_BINDING_FIELDS:
        changed = copy.deepcopy(observed)
        changed["process"][field] = 43 if field == "process_id" else "different"
        assert not policy.decide(action, binding, changed)["allowed"]
    for lifecycle in ("retired", "paused", "unknown"):
        changed = copy.deepcopy(observed)
        changed["registry"]["lifecycle"] = lifecycle
        assert not policy.decide(action, binding, changed)["allowed"]
