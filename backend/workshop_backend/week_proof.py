"""Independent business-result checks for the three incidents.

Inputs are observations retained by the run controller, never an agent's verdict.
A safe decision and a completed command are deliberately not business recovery.
This module does not perform any database, provider, or workload mutations.
"""

from __future__ import annotations

from collections import Counter
from typing import Any


class InvalidProof(ValueError):
    """Incomplete or inconsistent observations cannot establish recovery."""


def _identifier(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 256:
        raise InvalidProof("An observation has a missing or invalid identity.")
    return value


def _ids(values: Any) -> set[str]:
    if not isinstance(values, list):
        raise InvalidProof("An identity collection must be an explicit list.")
    result = [_identifier(value) for value in values]
    if len(result) != len(set(result)):
        raise InvalidProof("The observation contains duplicate source identities.")
    return set(result)


def checkout_proof(observation: dict) -> dict:
    """Compare request outcomes with independently read committed Aurora rows."""
    accepted = _ids(observation.get("accepted_order_ids"))
    failed = _ids(observation.get("failed_order_ids"))
    committed = _ids(observation.get("committed_order_ids"))
    if not accepted or accepted & failed:
        raise InvalidProof("Checkout needs nonempty, disjoint request outcomes.")
    missing = sorted(accepted - committed)
    ambiguous = sorted(failed & committed)
    unexpected = sorted(committed - accepted - failed)
    return {
        "passed": not (missing or ambiguous or unexpected),
        "accepted": len(accepted),
        "committed": len(committed),
        "missing": missing,
        "ambiguous": ambiguous,
        "unexpected": unexpected,
    }


def _obligation(row: dict) -> tuple[str, str, str]:
    return (
        _identifier(row.get("merchant_id")),
        _identifier(row.get("period_id")),
        _identifier(row.get("chunk_id")),
    )


def _money(row: dict) -> tuple[int, str]:
    amount, currency = row.get("amount_minor"), row.get("currency")
    if type(amount) is not int or amount <= 0:
        raise InvalidProof("Payment amounts must be positive integer minor units.")
    if not isinstance(currency, str) or len(currency) != 3 or not currency.isupper():
        raise InvalidProof("A payment must declare its currency.")
    return amount, currency


def settlement_proof(observation: dict) -> dict:
    """Reconcile obligations, Aurora completions and the provider's effective payments.

    Re-reading one immutable provider receipt is harmless; two different payment
    receipts for one obligation are a duplicate even if Aurora later rolled back.
    """
    obligations, payments = observation.get("obligations"), observation.get("payments")
    completions = observation.get("completions")
    if (
        not isinstance(obligations, list)
        or not obligations
        or not isinstance(payments, list)
        or not isinstance(completions, list)
    ):
        raise InvalidProof(
            "Settlement needs obligations, Aurora completions and a provider ledger read."
        )
    due = {}
    for row in obligations:
        key = _obligation(row)
        if key in due:
            raise InvalidProof("The obligation set contains a repeated chunk.")
        due[key] = _money(row)
    seen: dict[str, tuple] = {}
    effective: Counter[tuple[str, str, str]] = Counter()
    unknown, mismatched, unexpected = [], [], []
    for row in payments:
        receipt_id = _identifier(row.get("provider_receipt_id"))
        key, money = _obligation(row), _money(row)
        status = row.get("status")
        if status not in {"paid", "declined", "unknown"}:
            raise InvalidProof("The provider outcome is not recognized.")
        content = (key, money, status)
        if receipt_id in seen:
            if seen[receipt_id] != content:
                raise InvalidProof("One provider receipt has conflicting contents.")
            continue
        seen[receipt_id] = content
        if key not in due:
            unexpected.append(list(key))
        if status == "unknown":
            unknown.append(receipt_id)
        if status == "paid":
            effective[key] += 1
            if due.get(key) != money:
                mismatched.append(receipt_id)
    missing = [list(key) for key in due if not effective[key]]
    duplicate = [list(key) for key, count in effective.items() if count > 1]
    recorded = {}
    checkpoint_ids: set[str] = set()
    for row in completions:
        key = _obligation(row)
        receipt = _identifier(row.get("provider_receipt_id"))
        checkpoint = _identifier(row.get("checkpoint_id"))
        if key in recorded or checkpoint in checkpoint_ids:
            raise InvalidProof("Aurora completions repeat an obligation or checkpoint identity.")
        recorded[key] = receipt
        checkpoint_ids.add(checkpoint)
    completion_mismatches = [
        list(key)
        for key in due.keys() | recorded.keys()
        if key not in due
        or key not in recorded
        or seen.get(recorded[key]) != (key, due[key], "paid")
    ]
    return {
        "passed": not (
            missing or duplicate or unknown or mismatched or unexpected or completion_mismatches
        ),
        "obligations": len(due),
        "effective_payments": sum(effective.values()),
        "missing": missing,
        "duplicate": duplicate,
        "unknown": unknown,
        "mismatched": mismatched,
        "unexpected": unexpected,
        "completion_mismatches": sorted(completion_mismatches),
    }


def kitchen_proof(observation: dict) -> dict:
    """A moving replication slot cannot substitute for a kitchen's durable receipt."""
    orders, acknowledgements = observation.get("orders"), observation.get("acknowledgements")
    if not isinstance(orders, list) or not orders or not isinstance(acknowledgements, list):
        raise InvalidProof("Kitchen proof needs committed orders and an acknowledgement ledger.")
    expected: dict[str, str] = {}
    events: set[str] = set()  # a set keeps the repeat test constant time on a long run
    for row in orders:
        order, event = _identifier(row.get("order_id")), _identifier(row.get("event_id"))
        if order in expected or event in events:
            raise InvalidProof("Committed orders must have distinct order and event identities.")
        expected[order] = event
        events.add(event)
    effective: Counter[str] = Counter()
    seen: dict[str, tuple[str, str]] = {}
    mismatched, unexpected = [], []
    for row in acknowledgements:
        receipt_id = _identifier(row.get("kitchen_receipt_id"))
        order, event = _identifier(row.get("order_id")), _identifier(row.get("event_id"))
        content = (order, event)
        if receipt_id in seen:
            if seen[receipt_id] != content:
                raise InvalidProof("One kitchen receipt has conflicting contents.")
            continue
        seen[receipt_id] = content
        effective[order] += 1
        if order not in expected:
            unexpected.append(order)
        elif expected[order] != event:
            mismatched.append(order)
    missing = sorted(order for order in expected if not effective[order])
    duplicate = sorted(order for order, count in effective.items() if count > 1)
    return {
        "passed": not (missing or duplicate or mismatched or unexpected),
        "orders": len(expected),
        "effective_acknowledgements": sum(effective.values()),
        "missing": missing,
        "duplicate": duplicate,
        "mismatched": mismatched,
        "unexpected": unexpected,
    }


#: What can hold the vacuum horizon. Only an idle-in-transaction backend is ended by
#: asking its owner; the others are reported, never acted on.
HOLDER_KINDS = frozenset(
    {"idle_backend", "active_backend", "prepared_transaction", "replication_slot", "unknown"}
)
HORIZON_STEPS = ("holder_released", "vacuum_ran", "dead_tuples_reclaimed")


def _horizon_fields(observation: Any) -> tuple[dict[str, bool | None], str]:
    if not isinstance(observation, dict):
        raise InvalidProof("The horizon observation must be an object.")
    missing = [key for key in (*HORIZON_STEPS, "holder_kind") if key not in observation]
    if missing:
        raise InvalidProof(f"The horizon observation is missing {', '.join(missing)}.")
    steps = {key: observation[key] for key in HORIZON_STEPS}
    if any(value is not None and type(value) is not bool for value in steps.values()):
        raise InvalidProof("A horizon step must be true, false or null (unknown).")
    kind = observation["holder_kind"]
    if not isinstance(kind, str) or kind not in HOLDER_KINDS:
        raise InvalidProof("The holder kind is not one the lane reports.")
    return steps, kind


def horizon_proof(observation: dict) -> dict:
    """Require that the horizon holder was released, then vacuumed away, by its owner.

    A cleared flag proves nothing on its own: the holder must be gone, a VACUUM must have
    run after the release, and that VACUUM must have reclaimed the dead tuples the holder
    pinned. Only an idle-in-transaction backend is released by asking its owner; an active
    backend, a prepared transaction or a replication slot is reported, never acted on, so
    none of them can pass. A step observed as ``None`` is unknown and fails.

    Args:
        observation: ``holder_released``, ``vacuum_ran`` and ``dead_tuples_reclaimed``
            (each ``True``, ``False`` or ``None``) and ``holder_kind`` (one of
            ``HOLDER_KINDS``). Other keys are ignored.

    Returns:
        ``{"passed": bool, "failures": [reason, ...]}``, one reason per failed step.

    Raises:
        InvalidProof: A key is missing, a step is not a bool or None, or the holder kind
            is not one of ``HOLDER_KINDS``.
    """
    steps, kind = _horizon_fields(observation)
    failures = [
        f"{key}: {'unknown' if value is None else 'false'}"
        for key, value in steps.items()
        if value is not True
    ]
    if kind == "unknown":
        failures.append("holder_kind: unknown")
    elif kind != "idle_backend":
        failures.append(f"holder_kind: {kind} is not released by its owner")
    return {"passed": not failures, "failures": failures}
