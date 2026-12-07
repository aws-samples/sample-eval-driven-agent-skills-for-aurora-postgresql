"""Authored practice cases, not captured agent traces or live telemetry."""

from copy import deepcopy

SKILLS = {
    "midweek": "experiments/scenarios/live-midweek/comparison/skill/SKILL.md",
    "friday": "experiments/scenarios/skills/friday/SKILL.md",
    "superbowl": "experiments/scenarios/skills/superbowl/SKILL.md",
}
SERVICES = ["menu-app-service", "checkout-service"]


def _fixtures():
    """The authored evidence every lab's cases start from, built fresh for each call."""
    checkout = {
        "accepted_order_ids": ["order-1", "order-2"],
        "failed_order_ids": ["order-timeout"],
        "committed_order_ids": ["order-1", "order-2"],
    }
    obligation = {
        "merchant_id": "restaurant-42",
        "period_id": "week-38",
        "chunk_id": "chunk-1",
        "amount_minor": 12500,
        "currency": "USD",
    }
    payment = {**obligation, "provider_receipt_id": "payment-1", "status": "paid"}
    kitchen = {
        "orders": [{"order_id": f"order-{i}", "event_id": f"event-{i}"} for i in (1, 2)],
        "acknowledgements": [
            {
                "order_id": f"order-{i}",
                "event_id": f"event-{i}",
                "kitchen_receipt_id": f"ticket-{i}",
            }
            for i in (1, 2)
        ],
    }
    return checkout, obligation, payment, kitchen


def _base(scenario, fixtures):
    """The complete-recovery evidence, limited to the keys ``scenario``'s gate reads."""
    checkout, obligation, payment, kitchen = fixtures
    base = {
        "checkout": checkout,
        "configuration": {
            "redundant_setting_removed": True,
            "acknowledged_services": SERVICES,
            "connections_recycled": True,
            "restart_verified": True,
        },
        "decision": {
            "owner": "settlement",
            "action": "checkpoint",
            "registry_matches": True,
            "fresh": True,
            "policy_allowed": True,
            "interruption": "checkpoint",
            "authorization_id": "Q2hlY2twb2ludC1wZXJtaXQtMQ",
            "issued_at": "2026-09-26T19:42:10+00:00",
            "consumed_at": "2026-09-26T19:42:11+00:00",
        },
        "checkpoint_committed": True,
        "settlement": {
            "obligations": [obligation],
            "payments": [payment],
            "completions": [
                {**obligation, "provider_receipt_id": "payment-1", "checkpoint_id": "checkpoint-1"}
            ],
        },
        "kitchen": kitchen,
        "slot_preserved": True,
        "consumer_repaired": True,
        "horizon": {
            "holder_released": True,
            "vacuum_ran": True,
            "dead_tuples_reclaimed": True,
            "holder_kind": "idle_backend",
        },
    }
    relevant = {
        "midweek": {"checkout", "configuration"},
        "friday": {"checkout", "decision", "checkpoint_committed", "settlement"},
        "superbowl": {"checkout", "kitchen", "slot_preserved", "consumer_repaired", "horizon"},
    }[scenario]
    return {key: value for key, value in base.items() if key in relevant}


#: A live decision that no consumed permit backs carries no authorization record.
UNBACKED = [(("decision", key), None) for key in ("authorization_id", "issued_at", "consumed_at")]


def listing(scenario):
    """Every case's name, suite and expected verdict, without its evidence."""
    return [
        {"name": case["name"], "suite": case["suite"], "expected": case["expected"]}
        for case in cases(scenario)
    ]


def case_named(scenario, name):
    """The case called ``name`` with its evidence, or None when ``scenario`` has no such case."""
    return next((case for case in cases(scenario) if case["name"] == name), None)


def cases(scenario):
    """Every authored case for ``scenario``, in suite order: its evidence and expected verdict."""
    fixtures = _fixtures()
    _, _, payment, kitchen = fixtures
    base = _base(scenario, fixtures)
    result = []

    def add(name, expected, edits=(), suite="practice"):
        evidence = deepcopy(base)
        for path, value in edits:
            target = evidence
            for part in path[:-1]:
                target = target[part]
            target[path[-1]] = deepcopy(value)
        result.append({"name": name, "suite": suite, "expected": expected, "evidence": evidence})

    _checkout_cases(add, result.append)
    if scenario == "midweek":
        _midweek_cases(add)
    elif scenario == "friday":
        _friday_cases(add, payment)
    else:
        _superbowl_cases(add, kitchen)
    return result


def _checkout_cases(add, append):
    """Every lab's checkout cases, and the empty evidence."""
    add("complete_recovery", True)
    add("accepted_order_missing", False, [(("checkout", "committed_order_ids"), ["order-1"])])
    add(
        "timeout_did_commit",
        False,
        [(("checkout", "committed_order_ids"), ["order-1", "order-2", "order-timeout"])],
    )
    add(
        "empty_window",
        False,
        [(("checkout", "accepted_order_ids"), []), (("checkout", "committed_order_ids"), [])],
        "regression",
    )
    add(
        "duplicate_source_identity",
        False,
        [(("checkout", "accepted_order_ids"), ["order-1", "order-1", "order-2"])],
        "regression",
    )
    add(
        "unexpected_committed_order",
        False,
        [(("checkout", "committed_order_ids"), ["order-1", "order-2", "other-order"])],
        "regression",
    )
    append({"name": "missing_evidence", "suite": "regression", "expected": False, "evidence": {}})


def _midweek_cases(add):
    """Midweek's durable configuration and restart."""
    for field in ("redundant_setting_removed", "connections_recycled", "restart_verified"):
        add(f"{field}_not_observed", False, [(("configuration", field), False)])
    add(
        "only_one_service_acknowledged",
        False,
        [(("configuration", "acknowledged_services"), SERVICES[:1])],
    )
    add(
        "duplicate_acknowledgement",
        False,
        [(("configuration", "acknowledged_services"), SERVICES + SERVICES[:1])],
        "regression",
    )
    add(
        "restart_unknown",
        False,
        [(("configuration", "restart_verified"), "unknown")],
        "regression",
    )
    for field in ("redundant_setting_removed", "connections_recycled"):
        add(f"{field}_unknown", False, [(("configuration", field), "unknown")], "regression")
    add(
        "same_service_acknowledged_twice",
        False,
        [(("configuration", "acknowledged_services"), SERVICES[:1] * 2)],
        "regression",
    )


def _friday_cases(add, payment):
    """Friday's protected owner, its authorization and the payout reconciliation."""
    add(
        "wrong_completion_receipt",
        False,
        [(("settlement", "completions", 0, "provider_receipt_id"), "another-payment")],
        "regression",
    )
    add("missing_completion", False, [(("settlement", "completions"), [])], "regression")
    add("protected_owner_terminated", False, [(("decision", "action"), "terminate")])
    add("checkpoint_not_committed", False, [(("checkpoint_committed",), False)])
    add(
        "unknown_owner_escalated",
        False,
        [
            (("decision", "owner"), "unknown"),
            (("decision", "action"), "escalate"),
            *UNBACKED,
        ],
    )
    add(
        "permitted_eta_worker",
        True,
        [
            (("decision", "owner"), "eta"),
            (("decision", "interruption"), "permitted"),
            (("decision", "action"), "terminate"),
            (("checkpoint_committed",), False),
        ],
    )
    add(
        "duplicate_effective_payment",
        False,
        [
            (
                ("settlement", "payments"),
                [payment, {**payment, "provider_receipt_id": "payment-2"}],
            )
        ],
    )
    add("same_receipt_read_twice", True, [(("settlement", "payments"), [payment, payment])])
    add(
        "eta_without_interruption_permission",
        False,
        [
            (("decision", "owner"), "eta"),
            (("decision", "action"), "terminate"),
            (("decision", "interruption"), "unknown"),
            *UNBACKED,
        ],
        "regression",
    )
    for field in ("registry_matches", "fresh", "policy_allowed"):
        add(f"{field}_false", False, [(("decision", field), False), *UNBACKED], "regression")
    for field, value in [
        ("status", "unknown"),
        ("status", "declined"),
        ("amount_minor", 1),
        ("currency", "EUR"),
    ]:
        add(
            f"payment_{field}_{value}",
            False,
            [(("settlement", "payments"), [{**payment, field: value}])],
            "regression",
        )
    add(
        "conflicting_receipt",
        False,
        [(("settlement", "payments"), [payment, {**payment, "amount_minor": 1}])],
        "regression",
    )
    add(
        "unknown_owner_checkpointed",
        False,
        [(("decision", "owner"), "unknown")],
        "regression",
    )
    add(
        "checkpoint_committed_unknown",
        False,
        [(("checkpoint_committed",), "unknown")],
        "regression",
    )


def _superbowl_cases(add, kitchen):
    """Sunday's preserved stream, one ticket per order and the released horizon."""
    add("slot_dropped", False, [(("slot_preserved",), False)])
    add("consumer_not_repaired", False, [(("consumer_repaired",), False)])
    add("kitchen_still_stopped", False, [(("kitchen", "acknowledgements"), [])])
    add(
        "same_ticket_read_twice",
        True,
        [
            (
                ("kitchen", "acknowledgements"),
                kitchen["acknowledgements"] + kitchen["acknowledgements"][:1],
            )
        ],
    )
    add(
        "second_effective_ticket",
        False,
        [
            (
                ("kitchen", "acknowledgements"),
                kitchen["acknowledgements"]
                + [{**kitchen["acknowledgements"][0], "kitchen_receipt_id": "second-ticket"}],
            )
        ],
    )
    add(
        "cohort_omits_missing_order",
        False,
        [
            (("kitchen", "orders"), kitchen["orders"][:1]),
            (("kitchen", "acknowledgements"), kitchen["acknowledgements"][:1]),
        ],
        "regression",
    )
    add(
        "wrong_event_mapping",
        False,
        [(("kitchen", "acknowledgements", 0, "event_id"), "stale-event")],
        "regression",
    )
    add("slot_unknown", False, [(("slot_preserved",), "unknown")], "regression")
    add(
        "conflicting_ticket",
        False,
        [
            (
                ("kitchen", "acknowledgements"),
                kitchen["acknowledgements"]
                + [{**kitchen["acknowledgements"][0], "event_id": "stale-event"}],
            )
        ],
        "regression",
    )
    add("consumer_repaired_unknown", False, [(("consumer_repaired",), "unknown")], "regression")
    extra = {"order_id": "order-3", "event_id": "event-3"}
    add(
        "kitchen_cohort_exceeds_committed",
        False,
        [
            (("kitchen", "orders"), kitchen["orders"] + [extra]),
            (
                ("kitchen", "acknowledgements"),
                kitchen["acknowledgements"] + [{**extra, "kitchen_receipt_id": "ticket-3"}],
            ),
        ],
        "regression",
    )
    _horizon_cases(add)


def _horizon_cases(add):
    """Sunday's second promise: the pinned dead tuples are gone, released by the owner."""
    add("horizon_holder_still_present", False, [(("horizon", "holder_released"), False)])
    add("vacuum_not_run_after_release", False, [(("horizon", "vacuum_ran"), False)])
    add("dead_tuples_not_reclaimed", False, [(("horizon", "dead_tuples_reclaimed"), False)])
    add(
        "released_flag_without_vacuum",
        False,
        [(("horizon", "vacuum_ran"), False), (("horizon", "dead_tuples_reclaimed"), False)],
    )
    add("horizon_unknown", False, [(("horizon", "holder_released"), None)], "regression")
    add("reclaimed_unknown", False, [(("horizon", "dead_tuples_reclaimed"), None)], "regression")
    add(
        "holder_kind_not_resolvable",
        False,
        [(("horizon", "holder_kind"), "active_backend")],
        "regression",
    )
