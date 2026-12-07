"""The transferable human-approval contract for Friday's hosted A2A proposal."""

from __future__ import annotations

import json

import pytest
from aurora_pg_scenarios.agenteats import approval_receipt as receipts
from aurora_pg_scenarios.agenteats import checkout_authority as auth
from aurora_pg_scenarios.agenteats import checkout_classification as cls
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


def _classification(row: dict | None = None) -> cls.Classification:
    current = row or _row()
    return cls.classify([current], ENVELOPE, checkout_role=ROLE, first_census=[current])


def _proposal_payload() -> dict:
    proposal = auth.propose(_classification(), source_stop=None)
    assert proposal is not None
    return receipts.proposal_payload(proposal, incident_id="inc-1")


def _receipt(payload: dict, *, issued_at_epoch: float = 1000.0):
    return receipts.ApprovalReceipt.create(
        payload,
        approved_targets=[IDENTITY],
        approved_by="participant@example.com",
        issued_at_epoch=issued_at_epoch,
        ttl_seconds=60,
    )


def test_the_hosted_proposal_carries_a_digest_and_absolute_expiry():
    payload = _proposal_payload()

    assert payload["authority"]["proposal_digest"].startswith("sha256:")
    assert payload["authority"]["incident_id"] == "inc-1"
    assert payload["authority"]["observed_at_epoch"] > 0
    assert (
        payload["authority"]["expires_at_epoch"] - payload["authority"]["observed_at_epoch"]
        == auth.OBSERVATION_MAX_AGE_S
    )
    assert payload["authority"]["approved_incarnations"] == {
        IDENTITY: {
            "backend_start": "2026-08-30 09:00:00+00",
            "xact_start": "2026-08-30 10:00:00+00",
            "backend_xid": "41",
            "state_change": "2026-08-30 10:00:01+00",
        }
    }


def test_a_verified_receipt_reconstructs_a_human_approval_for_the_exact_proposal():
    payload = _proposal_payload()
    receipt = _receipt(payload)

    approval = receipt.to_approval(payload, now_epoch=1010.0)

    assert approval.approved == (IDENTITY,)
    assert approval.approved_by == "participant@example.com"
    assert approval.channel == "human"
    assert approval.approved_incarnations[IDENTITY].backend_xid == "41"


def test_changing_any_proposal_fact_invalidates_the_receipt():
    payload = _proposal_payload()
    receipt = _receipt(payload)
    tampered = json.loads(json.dumps(payload))
    tampered["evidence"]["per_session"][0]["backend_xid"] = "42"

    with pytest.raises(receipts.ReceiptRefused, match="digest"):
        receipt.to_approval(tampered, now_epoch=1010.0)


def test_the_proposal_digest_binds_incident_and_authority_metadata():
    payload = _proposal_payload()
    original = receipts.proposal_digest(payload)

    changed_incident = json.loads(json.dumps(payload))
    changed_incident["authority"]["incident_id"] = "inc-2"
    assert receipts.proposal_digest(changed_incident) != original

    changed_expiry = json.loads(json.dumps(payload))
    changed_expiry["authority"]["expires_at_epoch"] += 1
    assert receipts.proposal_digest(changed_expiry) != original


def test_an_expired_receipt_is_not_execution_authority():
    payload = _proposal_payload()
    receipt = _receipt(payload)

    with pytest.raises(receipts.ReceiptRefused, match="expired"):
        receipt.to_approval(payload, now_epoch=1061.0)


def test_a_receipt_cannot_widen_or_repeat_the_proposed_target_set():
    payload = _proposal_payload()

    with pytest.raises(receipts.ReceiptRefused, match="exact semantic target set"):
        receipts.ApprovalReceipt.create(
            payload,
            approved_targets=[IDENTITY, "checkout:checkout-2026.08.3:req-other"],
            approved_by="participant@example.com",
            issued_at_epoch=1000.0,
            ttl_seconds=60,
        )

    with pytest.raises(receipts.ReceiptRefused, match="duplicate"):
        receipts.ApprovalReceipt.create(
            payload,
            approved_targets=[IDENTITY, IDENTITY],
            approved_by="participant@example.com",
            issued_at_epoch=1000.0,
            ttl_seconds=60,
        )


def test_the_ssm_write_is_create_only_and_round_trips_the_receipt():
    payload = _proposal_payload()
    receipt = _receipt(payload)

    class FakeSsm:
        def __init__(self):
            self.put_call = None

        def put_parameter(self, **kwargs):
            self.put_call = kwargs
            return {"Version": 1}

        def get_parameter(self, **kwargs):
            assert kwargs == {"Name": "/dat432/friday/inc-1/approval"}
            return {"Parameter": {"Value": receipt.to_json(), "Version": 1}}

    client = FakeSsm()
    version = receipts.put_ssm(
        client,
        "/dat432/friday/inc-1/approval",
        receipt,
    )
    loaded = receipts.get_ssm(client, "/dat432/friday/inc-1/approval")

    assert version == 1
    assert client.put_call == {
        "Name": "/dat432/friday/inc-1/approval",
        "Description": "DAT432 Friday human approval receipt",
        "Type": "String",
        "Value": receipt.to_json(),
        "Overwrite": False,
    }
    assert loaded == receipt


def test_a_new_transaction_under_the_same_identity_requires_a_new_approval():
    payload = _proposal_payload()
    approval = _receipt(payload).to_approval(payload, now_epoch=1010.0)
    replacement = _row(xid="42", xact_start="2026-08-30 10:01:00+00")
    fresh = _classification(replacement)
    source_stop = auth.SourceStopEvidence(
        source_id="release-controller",
        stopped_release="checkout-2026.08.3",
        replacement_release="checkout-known-good",
        controller="operator",
    )

    with pytest.raises(auth.Refused, match=r"incarnation.*approval"):
        auth.fresh_preflight(approval, fresh, source_stop=source_stop)


@pytest.mark.parametrize(
    ("backend", "evidence_plane"),
    [
        ("data-api", "aurora-data-api"),
        ("psycopg", "aurora-postgresql-psycopg"),
        ("psycopg2", "aurora-postgresql-psycopg2"),
    ],
)
def test_the_hosted_specialist_reports_the_configured_sql_backend(
    monkeypatch,
    backend,
    evidence_plane,
):
    from aurora_pg_scenarios import runner as runner_module
    from aurora_pg_scenarios.agenteats import specialist_runtime

    selected = object()
    monkeypatch.setattr(runner_module, "make_runner", lambda: selected)
    monkeypatch.setattr(runner_module, "select_backend", lambda: backend)

    assert specialist_runtime._runner() is selected
    assert specialist_runtime._evidence_plane() == evidence_plane


def test_a_source_stop_receipt_is_transferable_and_expires():
    receipt = receipts.SourceStopReceipt.create(
        incident_id="inc-1",
        source_id="checkout-release-controller",
        stopped_release="checkout-2026.08.3",
        replacement_release="checkout-known-good",
        controller="deployment/rollback",
        issued_at_epoch=1000.0,
        ttl_seconds=60,
    )

    assert receipts.SourceStopReceipt.from_json(receipt.to_json()) == receipt

    verified = receipts.VerifiedSourceStopReceipt(
        receipt=receipt,
        parameter_name="/dat432/friday/inc-1/source-stop",
        version=1,
        last_modified_user=(
            "arn:aws:sts::123456789012:assumed-role/friday-source-controller/run-1"
        ),
    )
    evidence = verified.to_evidence(incident_id="inc-1", now_epoch=1010.0)
    assert evidence.stopped_release == "checkout-2026.08.3"
    assert evidence.replacement_release == "checkout-known-good"

    with pytest.raises(receipts.ReceiptRefused, match="source-stop receipt expired"):
        verified.to_evidence(incident_id="inc-1", now_epoch=1061.0)

    with pytest.raises(receipts.ReceiptRefused, match="different incident"):
        verified.to_evidence(incident_id="inc-2", now_epoch=1010.0)


def test_source_stop_authority_requires_the_configured_ssm_writer_and_version():
    receipt = receipts.SourceStopReceipt.create(
        incident_id="inc-1",
        source_id="checkout-release-controller",
        stopped_release="checkout-2026.08.3",
        replacement_release="checkout-known-good",
        controller="deployment/rollback",
        issued_at_epoch=1000.0,
        ttl_seconds=60,
    )

    class FakeSsm:
        def __init__(self):
            self.put_call = None

        def put_parameter(self, **kwargs):
            self.put_call = kwargs
            return {"Version": 3}

        def get_parameter(self, **kwargs):
            assert kwargs == {"Name": "/dat432/friday/inc-1/source-stop"}
            return {"Parameter": {"Name": kwargs["Name"], "Value": receipt.to_json(), "Version": 3}}

        def describe_parameters(self, **kwargs):
            assert kwargs["ParameterFilters"][0]["Values"] == ["/dat432/friday/inc-1/source-stop"]
            return {
                "Parameters": [
                    {
                        "Name": "/dat432/friday/inc-1/source-stop",
                        "Version": 3,
                        "LastModifiedUser": (
                            "arn:aws:sts::123456789012:assumed-role/friday-source-controller/run-1"
                        ),
                    }
                ]
            }

    client = FakeSsm()
    version = receipts.put_source_stop_ssm(
        client,
        "/dat432/friday/inc-1/source-stop",
        receipt,
    )
    verified = receipts.get_source_stop_ssm(
        client,
        "/dat432/friday/inc-1/source-stop",
        source_controller_role_arn=("arn:aws:iam::123456789012:role/friday-source-controller"),
    )
    assert verified.receipt == receipt
    assert verified.version == 3
    assert version == 3
    assert client.put_call["Overwrite"] is False
    assert client.put_call["Value"] == receipt.to_json()

    with pytest.raises(receipts.ReceiptRefused, match="source controller"):
        receipts.get_source_stop_ssm(
            client,
            "/dat432/friday/inc-1/source-stop",
            source_controller_role_arn="arn:aws:iam::123456789012:role/other-controller",
        )
