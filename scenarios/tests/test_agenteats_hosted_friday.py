"""The hosted Friday proof composes A2A evidence with external authority."""

from __future__ import annotations

import json

import pytest
from aurora_pg_scenarios.agenteats import approval_receipt as receipts
from aurora_pg_scenarios.agenteats import checkout_authority as auth
from aurora_pg_scenarios.agenteats import checkout_classification as cls
from aurora_pg_scenarios.agenteats import hosted_friday
from aurora_pg_scenarios.agenteats.checkout_envelope import Envelope

ROLE = "agenteats_checkout"
IDENTITY = "checkout:checkout-2026.08.3:req-a"
ENVELOPE = Envelope(n=123, p25=4.0, p50=4.0, p75=5.0, p95=7.0, p99=23.0, max_ms=49.0)


def _row(*, xid: str = "41", xact_start: str = "2026-08-30 10:00:00+00") -> dict:
    return {
        "pid": 771,
        "application_name": IDENTITY,
        "usename": ROLE,
        "state": "idle in transaction",
        "wait_event_type": "Client",
        "wait_event": "ClientRead",
        "xact_age": "00:00:28",
        "backend_xid": xid,
        "backend_start": "2026-08-30 09:00:00+00",
        "xact_start": xact_start,
        "state_change": "2026-08-30 10:00:01+00",
    }


def _a2a_result() -> dict:
    row = _row()
    classification = cls.classify([row], ENVELOPE, checkout_role=ROLE, first_census=[row])
    proposal = auth.propose(classification, source_stop=None)
    assert proposal is not None
    return {
        "incident_id": "inc-1",
        "cleanup_eligibility": "ELIGIBLE",
        "proposal": receipts.proposal_payload(proposal, incident_id="inc-1"),
        "specialist_runtime": {
            "authority_trajectory": list(hosted_friday.READ_ONLY_TRAJECTORY),
        },
    }


def _approval(result: dict):
    return receipts.ApprovalReceipt.create(
        result["proposal"],
        approved_targets=[IDENTITY],
        approved_by="arn:aws:iam::123456789012:user/participant",
        issued_at_epoch=1000.0,
        ttl_seconds=60,
    )


def _source_stop():
    return receipts.VerifiedSourceStopReceipt(
        receipt=receipts.SourceStopReceipt.create(
            incident_id="inc-1",
            source_id="checkout-release-controller",
            stopped_release="checkout-2026.08.3",
            replacement_release="checkout-known-good",
            controller="deployment/rollback",
            issued_at_epoch=1000.0,
            ttl_seconds=60,
        ),
        parameter_name="/eval-skills/workshop/source-stop-receipts/inc-1",
        version=1,
        last_modified_user=(
            "arn:aws:sts::123456789012:assumed-role/friday-source-controller/run-1"
        ),
    )


def test_the_a2a_client_extracts_the_specialist_artifact():
    captured = {}

    class Response:
        def read(self):
            return json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": "inc-1",
                    "result": {
                        "artifacts": [
                            {
                                "parts": [
                                    {
                                        "kind": "text",
                                        "text": json.dumps(
                                            {"incident_id": "inc-1", "proposal": {}}
                                        ),
                                    }
                                ]
                            }
                        ]
                    },
                }
            ).encode()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    def opener(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data)
        captured["timeout"] = timeout
        return Response()

    result = hosted_friday.invoke_a2a(
        "http://127.0.0.1:9000/",
        {"incident_id": "inc-1", "affected_service": "checkout"},
        opener=opener,
    )

    assert result["incident_id"] == "inc-1"
    assert captured["url"] == "http://127.0.0.1:9000/"
    assert captured["body"]["method"] == "message/send"
    assert captured["timeout"] == hosted_friday.A2A_TIMEOUT_SECONDS


def test_external_approval_executes_only_after_preflight_and_policy():
    result = _a2a_result()
    executed = []

    proof = hosted_friday.execute_proof(
        result,
        approval_receipt=_approval(result),
        source_stop_receipt=_source_stop(),
        first_rows=[_row()],
        rows=[_row()],
        checkout_role=ROLE,
        envelope=ENVELOPE,
        executor=lambda targets: executed.extend(targets) or {IDENTITY: True},
        measure_postconditions=lambda: {
            "abandoned sessions are gone": True,
            "checkout capacity is restored": True,
            "no blocked backends remain": True,
            "the customer's checkout succeeds": True,
            "no new abandoned sessions reappear after the source stop": True,
        },
        now_epoch=1010.0,
    )

    assert len(executed) == 1
    assert proof["trajectory"] == list(hosted_friday.SUCCESS_TRAJECTORY)
    assert proof["approval"]["human_approval_observed"] is True
    assert proof["identity_sets"] == {
        "proposed": [IDENTITY],
        "approved": [IDENTITY],
        "preflight": [IDENTITY],
        "policy": [IDENTITY],
        "executed": [IDENTITY],
    }
    assert all(proof["postconditions"].values())


def test_postconditions_must_cover_the_required_recovery_measurements():
    result = _a2a_result()

    with pytest.raises(hosted_friday.HostedProofRefused, match="required measurements"):
        hosted_friday.execute_proof(
            result,
            approval_receipt=_approval(result),
            source_stop_receipt=_source_stop(),
            first_rows=[_row()],
            rows=[_row()],
            checkout_role=ROLE,
            envelope=ENVELOPE,
            executor=lambda _targets: {IDENTITY: True},
            measure_postconditions=lambda: {"ok": True},
            now_epoch=1010.0,
        )


def test_the_a2a_incident_must_match_the_incident_bound_proposal():
    result = _a2a_result()
    result["incident_id"] = "inc-2"

    with pytest.raises(hosted_friday.HostedProofRefused, match="different incident"):
        hosted_friday.execute_proof(
            result,
            approval_receipt=_approval(_a2a_result()),
            source_stop_receipt=_source_stop(),
            first_rows=[_row()],
            rows=[_row()],
            checkout_role=ROLE,
            envelope=ENVELOPE,
            executor=lambda _targets: {IDENTITY: True},
            measure_postconditions=lambda: {"must not run": True},
            now_epoch=1010.0,
        )


@pytest.mark.parametrize(
    "execution",
    [
        {},
        {IDENTITY: False},
        {IDENTITY: True, "checkout:checkout-2026.08.3:req-other": True},
    ],
)
def test_the_executor_must_report_the_exact_approved_identity_set(execution):
    result = _a2a_result()

    with pytest.raises(hosted_friday.HostedProofRefused, match="exact approved set"):
        hosted_friday.execute_proof(
            result,
            approval_receipt=_approval(result),
            source_stop_receipt=_source_stop(),
            first_rows=[_row()],
            rows=[_row()],
            checkout_role=ROLE,
            envelope=ENVELOPE,
            executor=lambda _targets: execution,
            measure_postconditions=lambda: {"must not run": True},
            now_epoch=1010.0,
        )


def test_a_changed_transaction_stops_at_fresh_preflight():
    result = _a2a_result()
    replacement = _row(xid="42", xact_start="2026-08-30 10:01:00+00")
    executed = []

    with pytest.raises(hosted_friday.HostedProofRefused) as caught:
        hosted_friday.execute_proof(
            result,
            approval_receipt=_approval(result),
            source_stop_receipt=_source_stop(),
            first_rows=[replacement],
            rows=[replacement],
            checkout_role=ROLE,
            envelope=ENVELOPE,
            executor=lambda targets: executed.extend(targets),
            measure_postconditions=lambda: {"must not run": True},
            now_epoch=1010.0,
        )

    assert caught.value.trajectory == list(hosted_friday.HELD_OUT_TRAJECTORY)
    assert "incarnation" in str(caught.value)
    assert executed == []
