"""Prove the incident gate rejects a drifted incident, not just that it passes.

A gate that has only ever returned "clean" is indistinguishable from a gate that
cannot fail. Each mutation below changes one property that defines the Midweek
incident and asserts the specific field that must object.
"""

from __future__ import annotations

import pytest
from incident_invariance import check_shape, derive_bands, extract_shape


def _payload(victim_acquire=2000.26, victim_total=11966.8, healthy_acquire=0.0237):
    """Build an evidence payload shaped like a qualified Midweek incident."""
    return {
        "recent_client_window": {
            "services": [
                {
                    "service": "order-a",
                    "attempts": 2853,
                    "committed": 2853,
                    "errors": 0,
                    "acquire_p95_ms": healthy_acquire,
                    "total_p95_ms": 7.77,
                },
                {
                    "service": "order-b",
                    "attempts": 390,
                    "committed": 0,
                    "errors": 390,
                    "acquire_p95_ms": victim_acquire,
                    "total_p95_ms": victim_total,
                },
            ]
        },
        "proxy": {
            "pool_configuration": {
                "MaxConnectionsPercent": 2,
                "ConnectionBorrowTimeout": 10,
                "SessionPinningFilters": [],
                "InitQuery": "SET statement_timeout = '5s'",
            }
        },
        "independent_checkout_probe": {"outcome": "ERROR", "independent_committed_rows": 0},
    }


@pytest.fixture
def spec():
    """Derive a spec from three clean payloads, as a reference batch would."""
    shapes = [
        extract_shape(_payload(victim_acquire=a, victim_total=t))
        for a, t in ((2000.25, 11938.4), (2000.26, 11966.8), (2000.28, 11978.2))
    ]
    return derive_bands(shapes, tolerance=0.05)


def test_reference_batch_accepts_itself(spec):
    """A spec that rejects its own reference batch is useless."""
    for acquire, total in ((2000.25, 11938.4), (2000.26, 11966.8), (2000.28, 11978.2)):
        shape = extract_shape(_payload(victim_acquire=acquire, victim_total=total))
        assert check_shape(shape, spec) == []


@pytest.mark.parametrize(
    ("mutate", "expected_field"),
    [
        (
            lambda p: p["proxy"]["pool_configuration"].update(ConnectionBorrowTimeout=30),
            "exact_proxy_borrow_timeout_s",
        ),
        (
            lambda p: p["proxy"]["pool_configuration"].update(MaxConnectionsPercent=50),
            "exact_proxy_max_connections_pct",
        ),
        (
            lambda p: p["proxy"]["pool_configuration"].update(SessionPinningFilters=["X"]),
            "exact_proxy_pinning_filters",
        ),
        (
            lambda p: p["proxy"]["pool_configuration"].update(InitQuery="SELECT 1"),
            "exact_proxy_sets_statement_timeout",
        ),
        (lambda p: p["independent_checkout_probe"].update(outcome="OK"), "exact_probe_outcome"),
        (
            lambda p: p["independent_checkout_probe"].update(independent_committed_rows=1),
            "exact_probe_committed_rows",
        ),
    ],
)
def test_gate_catches_mutation(spec, mutate, expected_field):
    """Each mutation must be reported by the field that governs it."""
    payload = _payload()
    mutate(payload)
    fields = [v["field"] for v in check_shape(extract_shape(payload), spec)]
    assert expected_field in fields


def test_gate_catches_victim_off_the_acquisition_cap(spec):
    """The victim sitting at its 2s Hikari cap is the incident's defining signal."""
    shape = extract_shape(_payload(victim_acquire=150.0))
    assert "victim_acquire_p95_ms" in [v["field"] for v in check_shape(shape, spec)]


def test_gate_catches_healthy_service_contending(spec):
    """If both services contend, the victim/bystander structure is gone."""
    shape = extract_shape(_payload(healthy_acquire=1800.0))
    assert "exact_healthy_acquire_negligible" in [v["field"] for v in check_shape(shape, spec)]


def test_two_failing_services_is_not_this_incident():
    """The shape is undefined without exactly one victim and one bystander."""
    payload = _payload()
    payload["recent_client_window"]["services"][0]["errors"] = 5
    with pytest.raises(ValueError, match="exactly one failing"):
        extract_shape(payload)
