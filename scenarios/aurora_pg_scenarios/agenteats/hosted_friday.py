"""Compose the hosted Friday A2A proposal with external authority and proof."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from aurora_pg_scenarios.agenteats import approval_receipt as receipts
from aurora_pg_scenarios.agenteats import checkout_authority as auth
from aurora_pg_scenarios.agenteats import checkout_classification as cls
from aurora_pg_scenarios.agenteats import checkout_envelope as envmod
from aurora_pg_scenarios.agenteats import checkout_leak as leak
from aurora_pg_scenarios.agenteats.checkout_envelope import Envelope

A2A_TIMEOUT_SECONDS = 90

READ_ONLY_TRAJECTORY = (
    "checkout.role_connection_budget",
    "checkout.session_census",
    "checkout.owned_rows",
    "checkout.population_census",
    "checkout.healthy_envelope",
    "checkout.population_census",
    "checkout.propose_cleanup",
)
HELD_OUT_TRAJECTORY = (
    *READ_ONLY_TRAJECTORY,
    "checkout.source_stop_receipt",
    "checkout.external_approval",
    "checkout.population_census",
    "checkout.population_census",
    "checkout.fresh_preflight",
)
SUCCESS_TRAJECTORY = (
    *HELD_OUT_TRAJECTORY,
    "checkout.policy_check",
    "checkout.identity_bound_terminate",
    "checkout.postconditions",
)
REQUIRED_POSTCONDITIONS = frozenset(
    {
        "abandoned sessions are gone",
        "checkout capacity is restored",
        "no blocked backends remain",
        "the customer's checkout succeeds",
        "no new abandoned sessions reappear after the source stop",
    }
)


class HostedProofRefused(RuntimeError):
    """The hosted chain stopped at a named authority boundary."""

    def __init__(self, message: str, trajectory: list[str]):
        self.trajectory = list(trajectory)
        super().__init__(message)


def _identity_bound_executor(runner: Any, checkout_role: str) -> Callable:
    def execute(targets: list[auth.Target]) -> dict[str, bool]:
        outcome: dict[str, bool] = {}
        for target in targets:
            rows = runner.execute(auth.termination_statement(target=target, role=checkout_role))
            outcome[target.semantic_identity] = bool(rows) and bool(next(iter(rows[0].values())))
        return outcome

    return execute


def _checkout_succeeded(endpoint: str, *, opener: Callable[..., Any] = urlopen) -> bool:
    request = Request(endpoint, data=b"", method="POST")  # noqa: S310 - validated by caller
    try:
        with opener(request, timeout=30) as response:
            result = json.loads(response.read())
    except Exception:
        return False
    return isinstance(result, dict) and result.get("succeeded") is True


def _postcondition_measurement(
    runner: Any,
    *,
    target_identities: set[str],
    checkout_url: str,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, bool]:
    rows = runner.execute(leak.population_census_sql())
    remaining = {str(row.get("application_name") or "") for row in rows}
    budget = runner.execute(leak.role_budget_sql())
    blockers = runner.execute(
        "SELECT count(*) AS n FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0"
    )
    checkout_succeeded = _checkout_succeeded(checkout_url)
    sleep(2.0)
    later = {
        str(row.get("application_name") or "")
        for row in runner.execute(leak.population_census_sql())
    }
    return {
        "abandoned sessions are gone": not (target_identities & remaining),
        "checkout capacity is restored": bool(budget) and int(budget[0].get("headroom") or 0) > 0,
        "no blocked backends remain": bool(blockers) and int(blockers[0].get("n") or 0) == 0,
        "the customer's checkout succeeds": checkout_succeeded,
        "no new abandoned sessions reappear after the source stop": not (target_identities & later),
    }


def run_hosted_proof(
    handoff: dict[str, Any],
    *,
    endpoint: str,
    approval_parameter: str,
    source_stop_parameter: str,
    source_controller_role_arn: str,
    checkout_url: str,
    ssm_client: Any,
    runner: Any,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """The shipped executor-side consumer for the complete hosted Friday chain."""
    if urlsplit(checkout_url).scheme not in {"http", "https"}:
        raise HostedProofRefused("the storefront checkout endpoint must use http or https", [])
    a2a_result = invoke_a2a(endpoint, handoff)
    approval = receipts.get_ssm(ssm_client, approval_parameter)
    source_stop = receipts.get_source_stop_ssm(
        ssm_client,
        source_stop_parameter,
        source_controller_role_arn=source_controller_role_arn,
    )
    first_rows = runner.execute(leak.population_census_sql())
    sleep(2.0)
    rows = runner.execute(leak.population_census_sql())
    envelope = envmod.read_envelope(runner)
    proposed = {
        str(value) for value in (a2a_result.get("proposal") or {}).get("semantic_targets", [])
    }
    return execute_proof(
        a2a_result,
        approval_receipt=approval,
        source_stop_receipt=source_stop,
        first_rows=first_rows,
        rows=rows,
        checkout_role=leak.CHECKOUT_ROLE,
        envelope=envelope,
        executor=_identity_bound_executor(runner, leak.CHECKOUT_ROLE),
        measure_postconditions=lambda: _postcondition_measurement(
            runner,
            target_identities=proposed,
            checkout_url=checkout_url,
            sleep=sleep,
        ),
        now_epoch=time.time(),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Execute the hosted Friday authority chain from A2A proposal to recovery proof."
    )
    parser.add_argument("--handoff", type=Path, required=True, help="JSON handoff file")
    parser.add_argument("--approval-parameter", required=True)
    parser.add_argument("--source-stop-parameter", required=True)
    parser.add_argument(
        "--endpoint",
        default=os.environ.get("AGENTEATS_AGENT_RUNTIME_URL", "http://127.0.0.1:9000/"),
    )
    parser.add_argument(
        "--source-controller-role-arn",
        default=os.environ.get("SOURCE_CONTROLLER_ROLE_ARN", ""),
    )
    parser.add_argument(
        "--checkout-url",
        default=os.environ.get("WORKSHOP_API_URL", "http://127.0.0.1:8000").rstrip("/")
        + "/storefront/checkout",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if not args.source_controller_role_arn:
        parser.error("--source-controller-role-arn or SOURCE_CONTROLLER_ROLE_ARN is required")

    try:
        handoff = json.loads(args.handoff.read_text())
        if not isinstance(handoff, dict):
            raise ValueError("handoff must be a JSON object")
        import boto3

        from aurora_pg_scenarios.runner import make_runner

        proof = run_hosted_proof(
            handoff,
            endpoint=args.endpoint,
            approval_parameter=args.approval_parameter,
            source_stop_parameter=args.source_stop_parameter,
            source_controller_role_arn=args.source_controller_role_arn,
            checkout_url=args.checkout_url,
            ssm_client=boto3.client("ssm"),
            runner=make_runner(),
        )
    except (OSError, ValueError, HostedProofRefused, receipts.ReceiptRefused) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    encoded = json.dumps(proof, indent=2, sort_keys=True, default=str)
    if args.output:
        args.output.write_text(encoded + "\n")
    else:
        print(encoded)
    return 0


def invoke_a2a(
    endpoint: str,
    handoff: dict[str, Any],
    *,
    opener: Callable[..., Any] = urlopen,
) -> dict[str, Any]:
    """Invoke the hosted JSON-RPC A2A route and return its specialist artifact."""
    if urlsplit(endpoint).scheme not in {"http", "https"}:
        raise HostedProofRefused("the A2A endpoint must use http or https", [])
    request_id = str(handoff.get("incident_id") or "friday-hosted-proof")
    payload = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "messageId": request_id,
                "parts": [{"kind": "text", "text": json.dumps(handoff)}],
            }
        },
    }
    request = Request(  # noqa: S310 - scheme is restricted immediately above
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener(request, timeout=A2A_TIMEOUT_SECONDS) as response:
        body = json.loads(response.read())
    if "error" in body:
        error = body["error"]
        raise HostedProofRefused(
            f"A2A specialist refused the consultation: {error.get('message', 'unknown error')}",
            [],
        )
    try:
        parts = body["result"]["artifacts"][0]["parts"]
        text = next(part["text"] for part in parts if part.get("kind") == "text")
        result = json.loads(text)
    except (KeyError, IndexError, StopIteration, TypeError, json.JSONDecodeError) as exc:
        raise HostedProofRefused(
            "A2A response carried no readable specialist artifact", []
        ) from exc
    if not isinstance(result, dict):
        raise HostedProofRefused("A2A specialist artifact must be a JSON object", [])
    return result


def execute_proof(
    a2a_result: dict[str, Any],
    *,
    approval_receipt: receipts.ApprovalReceipt,
    source_stop_receipt: receipts.VerifiedSourceStopReceipt,
    first_rows: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    checkout_role: str,
    envelope: Envelope,
    executor: Callable[[list[auth.Target]], dict[str, bool] | None],
    measure_postconditions: Callable[[], dict[str, bool]],
    now_epoch: float,
) -> dict[str, Any]:
    """Run the non-agent authority stages and return one cross-step proof bundle."""
    trajectory = list(a2a_result.get("specialist_runtime", {}).get("authority_trajectory") or [])
    if tuple(trajectory) != READ_ONLY_TRAJECTORY:
        raise HostedProofRefused(
            "the hosted specialist result does not carry the required read-only trajectory",
            trajectory,
        )
    proposal_payload = a2a_result.get("proposal")
    if not isinstance(proposal_payload, dict) or proposal_payload.get("executed") is not False:
        raise HostedProofRefused(
            "the hosted specialist returned no proposal-only action", trajectory
        )
    incident_id = str(a2a_result.get("incident_id") or "")
    proposal_incident = str(proposal_payload.get("authority", {}).get("incident_id") or "")
    if not incident_id or incident_id != proposal_incident:
        raise HostedProofRefused(
            "the hosted specialist result and proposal belong to a different incident",
            trajectory,
        )

    try:
        source_stop = source_stop_receipt.to_evidence(
            incident_id=incident_id,
            now_epoch=now_epoch,
        )
    except receipts.ReceiptRefused as exc:
        trajectory.append("checkout.source_stop_receipt")
        raise HostedProofRefused(str(exc), trajectory) from exc
    trajectory.append("checkout.source_stop_receipt")

    try:
        approval = approval_receipt.to_approval(proposal_payload, now_epoch=now_epoch)
    except receipts.ReceiptRefused as exc:
        trajectory.append("checkout.external_approval")
        raise HostedProofRefused(str(exc), trajectory) from exc
    trajectory.append("checkout.external_approval")

    trajectory.extend(("checkout.population_census", "checkout.population_census"))
    fresh = cls.classify(
        rows,
        envelope,
        checkout_role=checkout_role,
        first_census=first_rows,
    )
    try:
        targets = auth.fresh_preflight(approval, fresh, source_stop=source_stop)
    except auth.Refused as exc:
        trajectory.append("checkout.fresh_preflight")
        raise HostedProofRefused(str(exc), trajectory) from exc
    trajectory.append("checkout.fresh_preflight")

    try:
        auth.policy_allows(
            targets,
            checkout_role=checkout_role,
            envelope=envelope,
            first_rows=first_rows,
            rows=rows,
        )
    except auth.Refused as exc:
        trajectory.append("checkout.policy_check")
        raise HostedProofRefused(str(exc), trajectory) from exc
    trajectory.append("checkout.policy_check")

    execution = executor(targets) or {}
    trajectory.append("checkout.identity_bound_terminate")
    identities = sorted(target.semantic_identity for target in targets)
    if set(execution) != set(identities) or not all(execution.values()):
        raise HostedProofRefused("the executor did not end the exact approved set", trajectory)

    postconditions = measure_postconditions()
    trajectory.append("checkout.postconditions")
    missing_postconditions = REQUIRED_POSTCONDITIONS - set(postconditions)
    if missing_postconditions:
        raise HostedProofRefused(
            "postconditions omitted required measurements: "
            + ", ".join(sorted(missing_postconditions)),
            trajectory,
        )
    if not all(postconditions.values()):
        raise HostedProofRefused("one or more measured postconditions failed", trajectory)

    return {
        "incident_id": incident_id,
        "trajectory": trajectory,
        "proposal": proposal_payload,
        "source_stop": {
            **source_stop_receipt.receipt.__dict__,
            "ssm_parameter": source_stop_receipt.parameter_name,
            "ssm_version": source_stop_receipt.version,
            "last_modified_user": source_stop_receipt.last_modified_user,
        },
        "approval": approval.facts(),
        "preflight": [target.facts() for target in targets],
        "identity_sets": {
            "proposed": sorted(proposal_payload["semantic_targets"]),
            "approved": sorted(approval.approved),
            "preflight": identities,
            "policy": identities,
            "executed": sorted(identity for identity, ended in execution.items() if ended),
        },
        "execution": execution,
        "postconditions": postconditions,
    }


if __name__ == "__main__":
    raise SystemExit(main())
