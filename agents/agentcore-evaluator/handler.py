"""One existing reviewer, invoked through AgentCore Evaluations. Never logs content."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from workshop_backend import judging
from workshop_backend.managed_evaluation import (
    FUNCTION_ARN,
    MAX_BYTES,
    RUBRIC_FILES,
    digest,
    encoded,
    extract_input,
    result_key,
)

ROOT = Path(__file__).resolve().parent


def now() -> str:
    return datetime.now(UTC).isoformat()


def reference(record: dict, data: bytes, key: str) -> dict:
    retained = record["retained"]
    criteria = retained.get("review", {}).get("criteria", [])
    label = "PASS" if all(c["grade"] == "PASS" for c in criteria) else "NOT_PASS"
    if retained["status"] != "COMPLETED":
        label = "INCOMPLETE"
    return {
        "label": label,
        "explanation": json.dumps(
            {
                "key": key,
                "sha256": hashlib.sha256(data).hexdigest(),
                "input_sha256": record["input_sha256"],
                "checks": {c["id"]: c["grade"] for c in criteria},
            },
            separators=(",", ":"),
        ),
    }


def run(event: dict, context, *, s3, bedrock, root: Path, settings: dict) -> dict:
    value = extract_input(event)
    judge, revision = settings["JUDGE_MODEL_ID"], settings["SOURCE_REVISION"]
    if judge not in judging.JUDGES or value["source_revision"] != revision:
        raise ValueError("Evaluator and investigation revisions must match")
    # The deployed Evaluate service omits evaluatorId from its Lambda event. Bind the
    # record to Lambda's invocation context; the backend checks it against GetEvaluator
    # and separately checks the evaluator ID in the service's result.
    function = getattr(context, "invoked_function_arn", "")
    if not isinstance(function, str) or not FUNCTION_ARN.fullmatch(function):
        raise ValueError("Missing evaluator Lambda identity")
    manifest = json.loads((root / "manifest.json").read_text())
    for name, expected in manifest["files"].items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != expected:
            raise ValueError("Evaluator package integrity check failed")
    rubrics = [json.loads((root / "rubrics" / name).read_text()) for name in RUBRIC_FILES]
    rubric = next((r for r in rubrics if digest(r) == value["rubric_sha256"]), None)
    if rubric is None:
        raise ValueError("Unknown or changed rubric")
    reviewer = judging.load_reviewer(root / "review.py")
    key = result_key(value, judge)
    bucket = settings["RESULTS_BUCKET"]

    def existing():
        try:
            obj = s3.get_object(Bucket=bucket, Key=key)
        except ClientError as error:
            if error.response["Error"]["Code"] in {"NoSuchKey", "404"}:
                return None
            raise
        try:
            data = obj["Body"].read(MAX_BYTES + 1)
        finally:
            obj["Body"].close()
        if len(data) > MAX_BYTES:
            raise ValueError("Oversized existing review")
        record = json.loads(data)
        if (
            record["input_sha256"] != digest(value)
            or record["judge"] != judge
            or record["source_revision"] != revision
            or record["evaluator_function_arn"] != function
        ):
            raise ValueError("Existing review identity mismatch")
        return reference(record, data, key)

    cached = existing()
    if cached is not None:
        return cached
    # Leave time for validation and retaining the result, even near the service deadline.
    if context.get_remaining_time_in_millis() < 270_000:
        raise ValueError("Insufficient time to retain a complete review")
    try:
        response = bedrock.converse(
            **judging.review_request(
                reviewer, rubric, value["answer"], value["observations"], judge
            )
        )
        retained = judging.retained_review(
            reviewer, rubric, value["answer"], judge, response, completed_at=now()
        )
    except Exception as error:
        retained = {
            "judge": judge,
            "status": "ERROR",
            "error_type": type(error).__name__,
            "usage_unknown": True,
            "completed_at": now(),
        }
    record = {
        "version": 1,
        "input_sha256": digest(value),
        "judge": judge,
        "source_revision": revision,
        "evaluator_function_arn": function,
        "retained": retained,
    }
    data = encoded(record)
    if len(data) > MAX_BYTES:
        raise ValueError("Oversized review")
    try:
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=data,
            ContentType="application/json",
            ServerSideEncryption="aws:kms",
            SSEKMSKeyId=settings["RESULTS_KEY_ARN"],
            IfNoneMatch="*",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "PreconditionFailed":
            raise
        cached = existing()
        if cached is None:
            raise ValueError("Concurrent result was not retained") from error
        return cached
    return reference(record, data, key)


def handler(event, context):
    try:
        return run(
            event,
            context,
            s3=boto3.client(
                "s3",
                config=Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 1}),
            ),
            bedrock=boto3.client(
                "bedrock-runtime",
                config=Config(
                    connect_timeout=5, read_timeout=240, retries={"total_max_attempts": 1}
                ),
            ),
            root=ROOT,
            settings=dict(os.environ),
        )
    except Exception as error:
        # A service error is not a low score. No answer, prompt, credential or raw error text.
        return {"errorCode": "INCOMPLETE", "errorMessage": type(error).__name__}
