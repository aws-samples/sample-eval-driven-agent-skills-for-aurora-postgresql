"""Recovery must preserve the effects outside the transaction it repairs."""

import copy
import time

import pytest
from workshop_backend.week_proof import (
    HOLDER_KINDS,
    InvalidProof,
    checkout_proof,
    horizon_proof,
    kitchen_proof,
    settlement_proof,
)


def obligation():
    return {
        "merchant_id": "merchant-a",
        "period_id": "friday",
        "chunk_id": "chunk-a",
        "amount_minor": 1250,
        "currency": "USD",
    }


def settlement():
    return {
        "obligations": [obligation()],
        "payments": [{**obligation(), "provider_receipt_id": "provider-a", "status": "paid"}],
        "completions": [
            {**obligation(), "provider_receipt_id": "provider-a", "checkpoint_id": "checkpoint-a"}
        ],
    }


def kitchen():
    return {
        "orders": [{"order_id": "order-a", "event_id": "event-a"}],
        "acknowledgements": [
            {"order_id": "order-a", "event_id": "event-a", "kitchen_receipt_id": "kitchen-a"}
        ],
    }


def test_exact_checkout_reconciliation():
    observed = {
        "accepted_order_ids": ["accepted"],
        "failed_order_ids": ["timed-out"],
        "committed_order_ids": ["accepted"],
    }
    assert checkout_proof(observed)["passed"]
    observed["committed_order_ids"].append("timed-out")
    assert not checkout_proof(observed)["passed"]
    assert checkout_proof(observed)["ambiguous"] == ["timed-out"]


@pytest.mark.parametrize("ids", [[], ["a", "a"], [None], "a"])
def test_empty_or_malformed_checkout_does_not_pass(ids):
    with pytest.raises(InvalidProof):
        checkout_proof(
            {"accepted_order_ids": ids, "failed_order_ids": [], "committed_order_ids": ids}
        )


def test_repeated_read_of_one_provider_receipt_is_not_a_second_payment():
    observed = settlement()
    observed["payments"].append(copy.deepcopy(observed["payments"][0]))
    result = settlement_proof(observed)
    assert result["passed"] and result["effective_payments"] == 1


def test_database_rollback_does_not_hide_a_duplicate_provider_payment():
    observed = settlement()
    observed["payments"].append({**observed["payments"][0], "provider_receipt_id": "retry"})
    assert not settlement_proof(observed)["passed"]
    assert settlement_proof(observed)["duplicate"] == [["merchant-a", "friday", "chunk-a"]]


@pytest.mark.parametrize(
    "change",
    [
        {"status": "unknown"},
        {"status": "declined"},
        {"currency": "GBP"},
        {"amount_minor": 1251},
        {"period_id": "previous-friday"},
        {"merchant_id": "another-merchant"},
    ],
)
def test_incomplete_or_wrong_payment_cannot_establish_recovery(change):
    observed = settlement()
    observed["payments"][0].update(change)
    assert not settlement_proof(observed)["passed"]


@pytest.mark.parametrize("value", [True, 12.5, "1250", 0, -1])
def test_money_is_never_coerced(value):
    observed = settlement()
    observed["payments"][0]["amount_minor"] = value
    with pytest.raises(InvalidProof):
        settlement_proof(observed)


def test_conflicting_provider_receipt_is_invalid():
    observed = settlement()
    observed["payments"].append({**observed["payments"][0], "amount_minor": 99})
    with pytest.raises(InvalidProof):
        settlement_proof(observed)


@pytest.mark.parametrize(
    "completions",
    [None, [], [{**obligation(), "provider_receipt_id": "wrong", "checkpoint_id": "checkpoint-a"}]],
)
def test_aurora_must_identify_the_actual_provider_payment(completions):
    observed = settlement()
    observed["completions"] = completions
    if completions is None:
        with pytest.raises(InvalidProof):
            settlement_proof(observed)
    else:
        assert not settlement_proof(observed)["passed"]


def test_repeated_aurora_completion_is_not_a_repeated_provider_read():
    observed = settlement()
    observed["completions"] *= 2
    with pytest.raises(InvalidProof):
        settlement_proof(observed)


def test_redelivery_with_same_kitchen_receipt_is_idempotent():
    observed = kitchen()
    observed["acknowledgements"].append(copy.deepcopy(observed["acknowledgements"][0]))
    assert kitchen_proof(observed)["passed"]
    assert kitchen_proof(observed)["effective_acknowledgements"] == 1


def test_advancing_slot_without_kitchen_receipt_is_not_recovery():
    observed = kitchen()
    observed.update(confirmed_flush_lsn="1/ABCDEF", slot_advancing=True, acknowledgements=[])
    assert not kitchen_proof(observed)["passed"]


@pytest.mark.parametrize("change", [{"event_id": "wrong-event"}, {"order_id": "wrong-order"}])
def test_kitchen_identity_must_match_committed_order(change):
    observed = kitchen()
    observed["acknowledgements"][0].update(change)
    assert not kitchen_proof(observed)["passed"]


def test_second_effective_kitchen_ticket_fails():
    observed = kitchen()
    observed["acknowledgements"].append(
        {**observed["acknowledgements"][0], "kitchen_receipt_id": "second-ticket"}
    )
    assert not kitchen_proof(observed)["passed"]


@pytest.mark.parametrize(
    "check,key", [(settlement_proof, "obligations"), (kitchen_proof, "orders")]
)
def test_no_obligations_is_not_vacuous_success(check, key):
    with pytest.raises(InvalidProof):
        check({key: []})


def horizon(**changes):
    observed = {
        "holder_released": True,
        "vacuum_ran": True,
        "dead_tuples_reclaimed": True,
        "holder_kind": "idle_backend",
    }
    observed.update(changes)
    return observed


def test_released_vacuumed_and_reclaimed_idle_backend_passes():
    assert horizon_proof(horizon()) == {"passed": True, "failures": []}


def test_the_holder_kinds_are_the_five_the_contract_names():
    assert HOLDER_KINDS == frozenset(
        {"idle_backend", "active_backend", "prepared_transaction", "replication_slot", "unknown"}
    )


@pytest.mark.parametrize(
    "changes,failure",
    [
        ({"holder_released": False}, "holder_released: false"),
        ({"vacuum_ran": False}, "vacuum_ran: false"),
        ({"dead_tuples_reclaimed": False}, "dead_tuples_reclaimed: false"),
        ({"holder_released": None}, "holder_released: unknown"),
        ({"vacuum_ran": None}, "vacuum_ran: unknown"),
        ({"dead_tuples_reclaimed": None}, "dead_tuples_reclaimed: unknown"),
        ({"holder_kind": "unknown"}, "holder_kind: unknown"),
        (
            {"holder_kind": "active_backend"},
            "holder_kind: active_backend is not released by its owner",
        ),
        (
            {"holder_kind": "prepared_transaction"},
            "holder_kind: prepared_transaction is not released by its owner",
        ),
        (
            {"holder_kind": "replication_slot"},
            "holder_kind: replication_slot is not released by its owner",
        ),
    ],
)
def test_each_missing_step_fails_with_its_reason(changes, failure):
    result = horizon_proof(horizon(**changes))
    assert result == {"passed": False, "failures": [failure]}


def test_a_released_flag_without_a_vacuum_is_not_reclamation():
    result = horizon_proof(horizon(vacuum_ran=False, dead_tuples_reclaimed=False))
    assert not result["passed"]
    assert result["failures"] == ["vacuum_ran: false", "dead_tuples_reclaimed: false"]


@pytest.mark.parametrize(
    "key", ["holder_released", "vacuum_ran", "dead_tuples_reclaimed", "holder_kind"]
)
def test_a_missing_key_is_invalid(key):
    observed = horizon()
    del observed[key]
    with pytest.raises(InvalidProof):
        horizon_proof(observed)


@pytest.mark.parametrize(
    "changes",
    [
        {"holder_released": "true"},
        {"vacuum_ran": 1},
        {"dead_tuples_reclaimed": 0.5},
        {"holder_kind": None},
        {"holder_kind": "idle-in-transaction-backend"},
        {"holder_kind": ["idle_backend"]},
    ],
)
def test_a_wrong_type_or_kind_is_invalid(changes):
    with pytest.raises(InvalidProof):
        horizon_proof(horizon(**changes))


@pytest.mark.parametrize("observation", [None, [], "horizon", 1])
def test_a_horizon_that_is_not_an_object_is_invalid(observation):
    with pytest.raises(InvalidProof):
        horizon_proof(observation)


def _order(order_id, event_id):
    return {"order_id": order_id, "event_id": event_id}


def _ack(order_id, event_id, receipt_id):
    return {"order_id": order_id, "event_id": event_id, "kitchen_receipt_id": receipt_id}


def _verdict(passed, orders, effective, **lists):
    empty = {"missing": [], "duplicate": [], "mismatched": [], "unexpected": []}
    return {
        "passed": passed,
        "orders": orders,
        "effective_acknowledgements": effective,
        **empty,
        **lists,
    }


DISTINCT_IDENTITIES = "Committed orders must have distinct order and event identities."
BAD_IDENTITY = "An observation has a missing or invalid identity."

#: Results recorded from the function before its duplicate test became a set lookup.
KITCHEN_EDGE_CASES = {
    "clean ledger": (
        [_order("o1", "e1"), _order("o2", "e2")],
        [_ack("o1", "e1", "r1"), _ack("o2", "e2", "r2")],
        _verdict(True, 2, 2),
    ),
    "event identity repeated": (
        [_order("o1", "e1"), _order("o2", "e1")],
        [],
        (InvalidProof, DISTINCT_IDENTITIES),
    ),
    "order identity repeated": (
        [_order("o1", "e1"), _order("o1", "e2")],
        [],
        (InvalidProof, DISTINCT_IDENTITIES),
    ),
    "both repeated": (
        [_order("o1", "e1"), _order("o1", "e1")],
        [],
        (InvalidProof, DISTINCT_IDENTITIES),
    ),
    "repeat comes before a bad row": (
        [_order("o1", "e1"), _order("o2", "e1"), _order("", "e3")],
        [],
        (InvalidProof, DISTINCT_IDENTITIES),
    ),
    "bad row comes before a repeat": (
        [_order("o1", "e1"), _order("", "e3"), _order("o2", "e1")],
        [],
        (InvalidProof, BAD_IDENTITY),
    ),
    "event identities that differ by a space are distinct": (
        [_order("o1", "e1"), _order("o2", " e1")],
        [],
        _verdict(False, 2, 0, missing=["o1", "o2"]),
    ),
    "acknowledgement for an unknown order": (
        [_order("o1", "e1")],
        [_ack("o1", "e1", "r1"), _ack("ox", "e9", "r2")],
        _verdict(False, 1, 2, unexpected=["ox"]),
    ),
    "acknowledgement with the wrong event": (
        [_order("o1", "e1")],
        [_ack("o1", "e2", "r1")],
        _verdict(False, 1, 1, mismatched=["o1"]),
    ),
    "acknowledgement carries another order's event": (
        [_order("o1", "e1"), _order("o2", "e2")],
        [_ack("o1", "e1", "r1"), _ack("o2", "e1", "r2")],
        _verdict(False, 2, 2, mismatched=["o2"]),
    ),
    "missing acknowledgement": (
        [_order("o1", "e1"), _order("o2", "e2")],
        [_ack("o1", "e1", "r1")],
        _verdict(False, 2, 1, missing=["o2"]),
    ),
    "order acknowledged twice": (
        [_order("o1", "e1")],
        [_ack("o1", "e1", "r1"), _ack("o1", "e1", "r2")],
        _verdict(False, 1, 2, duplicate=["o1"]),
    ),
}


@pytest.mark.parametrize("name", KITCHEN_EDGE_CASES)
def test_kitchen_proof_edge_cases_keep_their_results(name):
    orders, acknowledgements, expected = KITCHEN_EDGE_CASES[name]
    observed = {"orders": orders, "acknowledgements": acknowledgements}
    if isinstance(expected, tuple):
        error, message = expected
        with pytest.raises(error) as raised:
            kitchen_proof(observed)
        assert str(raised.value) == message
    else:
        assert kitchen_proof(observed) == expected


def test_kitchen_proof_scales_to_a_long_run():
    """A long Sunday run holds tens of thousands of orders; the check has a 30 s limit."""
    count = 60_000
    observed = {
        "orders": [_order(f"order-{n}", f"event-{n}") for n in range(count)],
        "acknowledgements": [
            _ack(f"order-{n}", f"event-{n}", f"receipt-{n}") for n in range(count)
        ],
    }
    started = time.monotonic()
    result = kitchen_proof(observed)
    elapsed = time.monotonic() - started
    assert result == _verdict(True, count, count)
    assert elapsed < 5, f"kitchen_proof took {elapsed:.1f} s for {count} orders"
