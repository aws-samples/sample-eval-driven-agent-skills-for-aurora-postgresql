"""Record a Friday source-stop receipt under the dedicated controller role."""

from __future__ import annotations

import argparse
import os
import sys
import time

from aurora_pg_scenarios.agenteats import approval_receipt as receipts


def record(
    *,
    sts_client,
    ssm_client,
    expected_role_arn: str,
    parameter_name: str,
    incident_id: str,
    source_id: str,
    stopped_release: str,
    replacement_release: str,
    controller: str,
    ttl_seconds: float,
    now_epoch: float | None = None,
) -> int:
    """Create one receipt only when the caller is the configured controller role."""
    caller = str(sts_client.get_caller_identity().get("Arn") or "")
    if not receipts._principal_is_role(caller, expected_role_arn):
        raise receipts.ReceiptRefused(
            "the caller is not the configured Friday source-controller role"
        )
    receipt = receipts.SourceStopReceipt.create(
        incident_id=incident_id,
        source_id=source_id,
        stopped_release=stopped_release,
        replacement_release=replacement_release,
        controller=controller,
        issued_at_epoch=now_epoch if now_epoch is not None else time.time(),
        ttl_seconds=ttl_seconds,
    )
    return receipts.put_source_stop_ssm(ssm_client, parameter_name, receipt)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "After the leaking source is stopped, create its immutable Friday receipt "
            "using credentials for SOURCE_CONTROLLER_ROLE_ARN."
        )
    )
    parser.add_argument("--parameter-name", required=True)
    parser.add_argument("--incident-id", required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--stopped-release", required=True)
    parser.add_argument("--replacement-release", required=True)
    parser.add_argument("--controller", required=True)
    parser.add_argument("--ttl-seconds", type=float, default=120.0)
    parser.add_argument(
        "--expected-role-arn",
        default=os.environ.get("SOURCE_CONTROLLER_ROLE_ARN", ""),
    )
    args = parser.parse_args(argv)
    if not args.expected_role_arn:
        parser.error("--expected-role-arn or SOURCE_CONTROLLER_ROLE_ARN is required")
    try:
        import boto3

        version = record(
            sts_client=boto3.client("sts"),
            ssm_client=boto3.client("ssm"),
            expected_role_arn=args.expected_role_arn,
            parameter_name=args.parameter_name,
            incident_id=args.incident_id,
            source_id=args.source_id,
            stopped_release=args.stopped_release,
            replacement_release=args.replacement_release,
            controller=args.controller,
            ttl_seconds=args.ttl_seconds,
        )
    except receipts.ReceiptRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(f"created source-stop receipt version {version} at {args.parameter_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
