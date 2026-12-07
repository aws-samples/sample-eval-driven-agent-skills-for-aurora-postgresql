"""Transfer a Friday proposal through an immutable, expiring human approval receipt."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

from aurora_pg_scenarios.agenteats import checkout_authority as auth

RECEIPT_VERSION = 1
DESCRIPTION = "DAT432 Friday human approval receipt"
SOURCE_STOP_DESCRIPTION = "DAT432 Friday source-stop receipt"


class ReceiptRefused(ValueError):
    """The receipt cannot authorize this exact proposal."""


def _proposal_facts(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key != "authority"}


def _proposal_without_digest(payload: dict[str, Any]) -> dict[str, Any]:
    canonical = dict(payload)
    authority = dict(canonical.get("authority") or {})
    authority.pop("proposal_digest", None)
    if authority:
        canonical["authority"] = authority
    else:
        canonical.pop("authority", None)
    return canonical


def proposal_digest(payload: dict[str, Any]) -> str:
    """Digest the proposal and authority envelope, excluding only the digest itself."""
    encoded = json.dumps(
        _proposal_without_digest(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _incarnations(payload: dict[str, Any]) -> dict[str, auth.ApprovedIncarnation]:
    target_set = {str(value) for value in payload.get("semantic_targets", [])}
    found: dict[str, auth.ApprovedIncarnation] = {}
    for item in payload.get("evidence", {}).get("per_session", []):
        identity = str(item.get("semantic_identity") or "")
        if identity in target_set:
            found[identity] = auth.ApprovedIncarnation.from_facts(item)
    if set(found) != target_set:
        missing = sorted(target_set - set(found))
        raise ReceiptRefused(
            "the proposal does not carry one backend and transaction incarnation for every "
            f"semantic target (missing {missing})"
        )
    if any(not all(incarnation.facts().values()) for incarnation in found.values()):
        raise ReceiptRefused(
            "the proposal carries an incomplete backend or transaction incarnation"
        )
    return found


def proposal_payload(proposal: auth.Proposal, *, incident_id: str) -> dict[str, Any]:
    """Add the digest, absolute freshness bound, and reviewed incarnations to a proposal."""
    if not incident_id.strip():
        raise ReceiptRefused("the hosted proposal must be bound to an incident")
    payload = proposal.facts()
    incarnations = _incarnations(payload)
    payload["authority"] = {
        "version": RECEIPT_VERSION,
        "incident_id": incident_id.strip(),
        "observed_at_epoch": proposal.observed_at_epoch,
        "expires_at_epoch": proposal.observed_at_epoch + auth.OBSERVATION_MAX_AGE_S,
        "approved_incarnations": {
            identity: incarnation.facts() for identity, incarnation in sorted(incarnations.items())
        },
    }
    payload["authority"]["proposal_digest"] = proposal_digest(payload)
    return payload


@dataclass(frozen=True)
class ApprovalReceipt:
    """One external human grant, bound to one exact proposal and its observed work."""

    version: int
    incident_id: str
    proposal_digest: str
    approved_targets: tuple[str, ...]
    approved_incarnations: dict[str, auth.ApprovedIncarnation]
    approved_by: str
    issued_at_epoch: float
    expires_at_epoch: float
    channel: str = "human"

    @classmethod
    def create(
        cls,
        proposal: dict[str, Any],
        *,
        approved_targets: list[str],
        approved_by: str,
        issued_at_epoch: float,
        ttl_seconds: float,
    ) -> ApprovalReceipt:
        if not approved_by.strip():
            raise ReceiptRefused("approved_by must identify the human approver")
        if ttl_seconds <= 0:
            raise ReceiptRefused("the approval receipt ttl must be positive")
        if len(set(approved_targets)) != len(approved_targets):
            raise ReceiptRefused("the approval receipt contains a duplicate semantic target")
        proposed = tuple(str(value) for value in proposal.get("semantic_targets", []))
        if set(approved_targets) != set(proposed):
            raise ReceiptRefused(
                "the approval receipt must name the exact semantic target set in the proposal"
            )
        authority = proposal.get("authority") or {}
        incident_id = str(authority.get("incident_id") or "")
        if not incident_id:
            raise ReceiptRefused("the proposal authority is not bound to an incident")
        expected_digest = proposal_digest(proposal)
        if authority.get("proposal_digest") != expected_digest:
            raise ReceiptRefused("the proposal authority digest does not match its facts")
        proposal_expires = float(authority.get("expires_at_epoch") or 0)
        if issued_at_epoch > proposal_expires:
            raise ReceiptRefused("the proposal expired before approval was issued")
        incarnations = _incarnations(proposal)
        return cls(
            version=RECEIPT_VERSION,
            incident_id=incident_id,
            proposal_digest=expected_digest,
            approved_targets=tuple(approved_targets),
            approved_incarnations=incarnations,
            approved_by=approved_by.strip(),
            issued_at_epoch=float(issued_at_epoch),
            expires_at_epoch=min(float(issued_at_epoch) + ttl_seconds, proposal_expires),
        )

    def verify(self, proposal: dict[str, Any], *, now_epoch: float) -> None:
        if self.version != RECEIPT_VERSION or self.channel != "human":
            raise ReceiptRefused("the approval receipt version or channel is unsupported")
        if now_epoch > self.expires_at_epoch:
            raise ReceiptRefused("the human approval receipt expired")
        authority = proposal.get("authority") or {}
        if self.incident_id != str(authority.get("incident_id") or ""):
            raise ReceiptRefused("the approval receipt belongs to a different incident")
        digest = proposal_digest(proposal)
        if self.proposal_digest != digest or authority.get("proposal_digest") != digest:
            raise ReceiptRefused("the approval receipt proposal digest does not match")
        if now_epoch > float(authority.get("expires_at_epoch") or 0):
            raise ReceiptRefused("the hosted proposal expired")
        proposed = tuple(str(value) for value in proposal.get("semantic_targets", []))
        if set(self.approved_targets) != set(proposed):
            raise ReceiptRefused("the receipt no longer names the exact semantic target set")
        if self.approved_incarnations != _incarnations(proposal):
            raise ReceiptRefused("the receipt does not bind the proposal's exact incarnations")

    def to_approval(
        self,
        proposal: dict[str, Any],
        *,
        now_epoch: float,
    ) -> auth.Approval:
        self.verify(proposal, now_epoch=now_epoch)
        return auth.Approval(
            proposal=auth.Proposal.from_facts(_proposal_facts(proposal)),
            approved=self.approved_targets,
            approved_by=self.approved_by,
            channel=self.channel,
            approved_incarnations=dict(self.approved_incarnations),
        )

    def to_json(self) -> str:
        return json.dumps(
            {
                "version": self.version,
                "incident_id": self.incident_id,
                "proposal_digest": self.proposal_digest,
                "approved_targets": list(self.approved_targets),
                "approved_incarnations": {
                    identity: incarnation.facts()
                    for identity, incarnation in sorted(self.approved_incarnations.items())
                },
                "approved_by": self.approved_by,
                "issued_at_epoch": self.issued_at_epoch,
                "expires_at_epoch": self.expires_at_epoch,
                "channel": self.channel,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, value: str) -> ApprovalReceipt:
        try:
            raw = json.loads(value)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ReceiptRefused("the approval receipt is not valid JSON") from exc
        if not isinstance(raw, dict):
            raise ReceiptRefused("the approval receipt must be a JSON object")
        try:
            return cls(
                version=int(raw["version"]),
                incident_id=str(raw["incident_id"]),
                proposal_digest=str(raw["proposal_digest"]),
                approved_targets=tuple(str(value) for value in raw["approved_targets"]),
                approved_incarnations={
                    str(identity): auth.ApprovedIncarnation.from_facts(dict(incarnation))
                    for identity, incarnation in raw["approved_incarnations"].items()
                },
                approved_by=str(raw["approved_by"]),
                issued_at_epoch=float(raw["issued_at_epoch"]),
                expires_at_epoch=float(raw["expires_at_epoch"]),
                channel=str(raw["channel"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ReceiptRefused("the approval receipt schema is incomplete") from exc


@dataclass(frozen=True)
class SourceStopReceipt:
    """The serialized claim written by the controller that stopped the leaking release."""

    version: int
    incident_id: str
    source_id: str
    stopped_release: str
    replacement_release: str
    controller: str
    issued_at_epoch: float
    expires_at_epoch: float

    @classmethod
    def create(
        cls,
        *,
        incident_id: str,
        source_id: str,
        stopped_release: str,
        replacement_release: str,
        controller: str,
        issued_at_epoch: float,
        ttl_seconds: float,
    ) -> SourceStopReceipt:
        if not all(
            value.strip()
            for value in (
                incident_id,
                source_id,
                stopped_release,
                replacement_release,
                controller,
            )
        ):
            raise ReceiptRefused("the source-stop receipt has an empty identity field")
        if stopped_release == replacement_release:
            raise ReceiptRefused(
                "the source-stop receipt must name a different replacement release"
            )
        if ttl_seconds <= 0:
            raise ReceiptRefused("the source-stop receipt ttl must be positive")
        return cls(
            version=RECEIPT_VERSION,
            incident_id=incident_id,
            source_id=source_id,
            stopped_release=stopped_release,
            replacement_release=replacement_release,
            controller=controller,
            issued_at_epoch=float(issued_at_epoch),
            expires_at_epoch=float(issued_at_epoch) + ttl_seconds,
        )

    def to_json(self) -> str:
        return json.dumps(
            {
                "version": self.version,
                "incident_id": self.incident_id,
                "source_id": self.source_id,
                "stopped_release": self.stopped_release,
                "replacement_release": self.replacement_release,
                "controller": self.controller,
                "issued_at_epoch": self.issued_at_epoch,
                "expires_at_epoch": self.expires_at_epoch,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, value: str) -> SourceStopReceipt:
        try:
            raw = json.loads(value)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ReceiptRefused("the source-stop receipt is not valid JSON") from exc
        if not isinstance(raw, dict):
            raise ReceiptRefused("the source-stop receipt must be a JSON object")
        try:
            return cls(
                version=int(raw["version"]),
                incident_id=str(raw["incident_id"]),
                source_id=str(raw["source_id"]),
                stopped_release=str(raw["stopped_release"]),
                replacement_release=str(raw["replacement_release"]),
                controller=str(raw["controller"]),
                issued_at_epoch=float(raw["issued_at_epoch"]),
                expires_at_epoch=float(raw["expires_at_epoch"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ReceiptRefused("the source-stop receipt schema is incomplete") from exc


@dataclass(frozen=True)
class VerifiedSourceStopReceipt:
    """A source-stop claim whose SSM version and writer principal were verified."""

    receipt: SourceStopReceipt
    parameter_name: str
    version: int
    last_modified_user: str

    def to_evidence(self, *, incident_id: str, now_epoch: float) -> auth.SourceStopEvidence:
        receipt = self.receipt
        if receipt.version != RECEIPT_VERSION:
            raise ReceiptRefused("the source-stop receipt version is unsupported")
        if receipt.incident_id != incident_id:
            raise ReceiptRefused("the source-stop receipt belongs to a different incident")
        if now_epoch > receipt.expires_at_epoch:
            raise ReceiptRefused("the source-stop receipt expired")
        elapsed = max(0.0, now_epoch - receipt.issued_at_epoch)
        return auth.SourceStopEvidence(
            source_id=receipt.source_id,
            stopped_release=receipt.stopped_release,
            replacement_release=receipt.replacement_release,
            controller=receipt.controller,
            taken_at=time.monotonic() - elapsed,
        )


def put_ssm(client: Any, parameter_name: str, receipt: ApprovalReceipt) -> int:
    """Create the receipt exactly once; replacing an approval is a new proposal."""
    response = client.put_parameter(
        Name=parameter_name,
        Description=DESCRIPTION,
        Type="String",
        Value=receipt.to_json(),
        Overwrite=False,
    )
    return int(response["Version"])


def put_source_stop_ssm(
    client: Any,
    parameter_name: str,
    receipt: SourceStopReceipt,
) -> int:
    """Create one source-controller receipt; a changed stop requires a new parameter."""
    response = client.put_parameter(
        Name=parameter_name,
        Description=SOURCE_STOP_DESCRIPTION,
        Type="String",
        Value=receipt.to_json(),
        Overwrite=False,
    )
    return int(response["Version"])


def get_ssm(client: Any, parameter_name: str) -> ApprovalReceipt:
    response = client.get_parameter(Name=parameter_name)
    return ApprovalReceipt.from_json(str(response["Parameter"]["Value"]))


def _principal_is_role(actual_arn: str, expected_role_arn: str) -> bool:
    """Accept the IAM role ARN itself or an STS session issued for that exact role."""
    expected = expected_role_arn.split(":", 5)
    actual = actual_arn.split(":", 5)
    if len(expected) != 6 or len(actual) != 6:
        return False
    if expected[:2] != actual[:2] or expected[4] != actual[4]:
        return False
    if expected[2] != "iam" or not expected[5].startswith("role/"):
        return False
    if actual_arn == expected_role_arn:
        return True
    role_path = expected[5].removeprefix("role/")
    return actual[2] == "sts" and actual[5].startswith(f"assumed-role/{role_path}/")


def get_source_stop_ssm(
    client: Any,
    parameter_name: str,
    *,
    source_controller_role_arn: str,
) -> VerifiedSourceStopReceipt:
    """Read one source-stop claim and prove which IAM role wrote that exact version."""
    response = client.get_parameter(Name=parameter_name)
    parameter = response.get("Parameter") or {}
    try:
        version = int(parameter["Version"])
        receipt = SourceStopReceipt.from_json(str(parameter["Value"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ReceiptRefused("the source-stop SSM parameter is incomplete") from exc

    metadata_response = client.describe_parameters(
        ParameterFilters=[
            {
                "Key": "Name",
                "Option": "Equals",
                "Values": [parameter_name],
            }
        ]
    )
    metadata = [
        item
        for item in metadata_response.get("Parameters", [])
        if str(item.get("Name") or "") == parameter_name
    ]
    if len(metadata) != 1 or int(metadata[0].get("Version") or 0) != version:
        raise ReceiptRefused("the source-stop SSM version changed while it was being verified")
    writer = str(metadata[0].get("LastModifiedUser") or "")
    if not _principal_is_role(writer, source_controller_role_arn):
        raise ReceiptRefused(
            "the source-stop receipt was not written by the configured source controller"
        )
    return VerifiedSourceStopReceipt(
        receipt=receipt,
        parameter_name=parameter_name,
        version=version,
        last_modified_user=writer,
    )
