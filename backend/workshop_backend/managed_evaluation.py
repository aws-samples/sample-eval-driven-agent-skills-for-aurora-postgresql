"""On-demand AgentCore Evaluations, retaining the existing reviewer contract.

The review-input span is derived from an already validated Runtime response. It deliberately
excludes the skill, arm and system prompt. Full reviews live in private S3; the service's
2,048-character explanation carries a bound reference rather than truncated citations.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from typing import Any

from workshop_backend import judging

ATTRIBUTE = "agenteats.review_input"
SPAN_NAME = "agenteats.review_input"
MAX_BYTES = 4_000_000
REVISION = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")
EVALUATOR_ID = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,99}-[a-zA-Z0-9]{10}")
FUNCTION_ARN = re.compile(
    r"arn:aws(?:-[a-z]+)*:lambda:[a-z0-9-]+:[0-9]{12}:function:"
    r"[A-Za-z0-9_-]{1,64}(?::[A-Za-z0-9_-]+)?"
)
ID_SETTINGS = ("WORKSHOP_EVALUATOR_OPUS_ID", "WORKSHOP_EVALUATOR_SONNET_ID")
RUBRIC_FILES = (
    "midweek-rubric.json",
    "midweek-live-rubric.json",
    "friday-live-rubric.json",
    "friday-rubric.json",
    "superbowl-rubric.json",
    "superbowl-compound-rubric.json",
)


def encoded(value: Any) -> bytes:
    # Preserve observation key order: the judge embeds json.dumps(observations) verbatim.
    return json.dumps(
        value, sort_keys=False, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(value: Any) -> str:
    return hashlib.sha256(encoded(value)).hexdigest()


def review_input(row: dict, rubric: dict, revision: str) -> dict:
    """Build only from an accepted, completed investigation at a matching source revision."""
    if (
        row.get("status") != "COMPLETED"
        or not REVISION.fullmatch(revision)
        or row.get("source_revision")
        != {"backend": revision, "runtime": revision, "status": "MATCH"}
    ):
        raise ValueError("Managed evaluation requires a completed, revision-matched investigation")
    answer = row["answer"]
    if hashlib.sha256(answer.encode()).hexdigest() != row["answer_sha256"]:
        raise ValueError("The retained answer digest changed")
    value = {
        "version": 1,
        "session_id": row["session_id"],
        "trace_id": row["trace_id"],
        "source_revision": revision,
        "rubric_sha256": digest(rubric),
        "answer": answer,
        "observations": row["invocation"]["observations"],
        "started_at": row["invocation"]["started_at"],
        "completed_at": row["invocation"]["completed_at"],
    }
    validate_input(value)
    return value


def validate_input(value: dict) -> None:
    """Reject missing, extra, malformed or oversized fields before any model call."""
    fields = {
        "version",
        "session_id",
        "trace_id",
        "source_revision",
        "rubric_sha256",
        "answer",
        "observations",
        "started_at",
        "completed_at",
    }
    if not isinstance(value, dict) or set(value) != fields or value["version"] != 1:
        raise ValueError("Invalid managed evaluation input")
    for field, pattern in (
        ("session_id", r"[A-Za-z0-9_-]{33,128}"),
        ("trace_id", r"[0-9a-f]{32}"),
        ("source_revision", r"[0-9a-f]{40}"),
        ("rubric_sha256", r"[0-9a-f]{64}"),
    ):
        if not isinstance(value[field], str) or not re.fullmatch(pattern, value[field]):
            raise ValueError(f"Invalid {field}")
    if not value["trace_id"].strip("0"):
        raise ValueError("Invalid trace_id")
    if (
        not isinstance(value["answer"], str)
        or not value["answer"].strip()
        or judging.utf16_units(value["answer"]) > 100_000
    ):
        raise ValueError("Invalid answer")
    observations = value["observations"]
    if not isinstance(observations, list) or not observations:
        raise ValueError("Missing tool observations")
    for item in observations:
        if (
            not isinstance(item, dict)
            or set(item) != {"tool", "status", "output", "observed_at"}
            or not all(isinstance(v, str) for v in item.values())
        ):
            raise ValueError("Invalid tool observation")
    if not any(item["status"] == "success" for item in observations):
        raise ValueError("Missing successful tool observation")
    started, completed = (
        datetime.fromisoformat(value[key]) for key in ("started_at", "completed_at")
    )
    if started.tzinfo is None or completed.tzinfo is None or completed < started:
        raise ValueError("Invalid invocation times")
    if len(encoded(value)) > MAX_BYTES:
        raise ValueError("Managed evaluation input is too large")


def input_span(value: dict) -> dict:
    """A review-input handoff span, not a reconstructed agent trajectory."""
    span = {
        "name": SPAN_NAME,
        "traceId": value["trace_id"],
        "spanId": digest(value)[:16],
        "kind": "INTERNAL",
        "startTimeUnixNano": str(
            int(datetime.fromisoformat(value["started_at"]).timestamp() * 1e9)
        ),
        "endTimeUnixNano": str(
            int(datetime.fromisoformat(value["completed_at"]).timestamp() * 1e9)
        ),
        "scope": {"name": "strands.telemetry.tracer"},
        "attributes": {
            "session.id": value["session_id"],
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": "AgentEats Agent",
            ATTRIBUTE: encoded(value).decode(),
        },
    }

    if len(encoded({"sessionSpans": [span]})) > 5_500_000:
        raise ValueError("Encoded span exceeds the evaluator payload budget")
    return span


def extract_input(event: dict) -> dict:
    if event.get("schemaVersion") != "1.0" or event.get("evaluationLevel") != "SESSION":
        raise ValueError("Expected a session-level evaluator")
    spans = event.get("evaluationInput", {}).get("sessionSpans", [])
    if len(spans) != 1 or spans[0].get("name") != SPAN_NAME:
        raise ValueError("Expected exactly one review-input span")
    span = spans[0]
    raw = span.get("attributes", {}).get(ATTRIBUTE)
    if not isinstance(raw, str) or len(raw.encode()) > MAX_BYTES:
        raise ValueError("Missing or oversized review input")
    value: dict = json.loads(raw)
    validate_input(value)
    if (
        span.get("traceId") != value["trace_id"]
        or span.get("attributes", {}).get("session.id") != value["session_id"]
    ):
        raise ValueError("Evaluation identity mismatch")
    return value


def result_key(value: dict, judge: str) -> str:
    return f"reviews/{value['session_id']}/{digest(value)}/{digest(judge)}.json"


class ManagedEvaluations:
    """One managed reviewer per existing judge; no fallback on service failure."""

    def __init__(self, session: Any, control: Any, revision: str):
        from botocore.config import Config

        self.revision = revision
        self.bucket = os.environ.get("WORKSHOP_EVALUATION_RESULTS_BUCKET", "")
        ids = [os.environ.get(name, "") for name in ID_SETTINGS]
        if (
            not REVISION.fullmatch(revision)
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", self.bucket)
            or not all(EVALUATOR_ID.fullmatch(value) for value in ids)
            or len(set(ids)) != 2
        ):
            raise ValueError("Managed evaluation settings are incomplete or invalid")
        self.evaluators = dict(zip(judging.JUDGES, ids, strict=True))
        self.functions: dict[str, str] = {}
        for judge, evaluator_id in self.evaluators.items():
            evaluator = control.get_evaluator(evaluatorId=evaluator_id)
            if (
                evaluator.get("status") != "ACTIVE"
                or evaluator.get("level") != "SESSION"
                or "codeBased" not in evaluator.get("evaluatorConfig", {})
            ):
                raise ValueError("Managed evaluator is not an active session code evaluator")
            function = (
                evaluator["evaluatorConfig"]["codeBased"]
                .get("lambdaConfig", {})
                .get("lambdaArn", "")
            )
            if not isinstance(function, str) or not FUNCTION_ARN.fullmatch(function):
                raise ValueError("Managed evaluator must identify its Lambda function")
            self.functions[judge] = function
        # The NAT resets pooled connections idle for 350 s, and a comparison idles longer than
        # that between reviews. A second attempt cannot create a second review: the handler
        # returns the retained record for a repeated input. Evaluate can run five minutes.
        self.client = session.client(
            "bedrock-agentcore",
            config=Config(
                connect_timeout=10,
                read_timeout=330,
                retries={"total_max_attempts": 2, "mode": "standard"},
            ),
        )
        self.s3 = session.client(
            "s3",
            config=Config(connect_timeout=10, read_timeout=30, retries={"total_max_attempts": 2}),
        )

    def review(self, rubric: dict, row: dict, judge: str, reviewer: Any) -> dict:
        value = review_input(row, rubric, self.revision)
        evaluator_id = self.evaluators[judge]
        response = self.client.evaluate(
            evaluatorId=evaluator_id, evaluationInput={"sessionSpans": [input_span(value)]}
        )
        results = response.get("evaluationResults", [])
        if len(results) != 1:
            raise ValueError("Expected exactly one managed evaluation result")
        result = results[0]
        if result.get("errorCode") or result.get("evaluatorId") != evaluator_id:
            raise ValueError("Managed evaluation failed or returned another evaluator")
        ref = json.loads(result.get("explanation", ""))
        key = result_key(value, judge)
        if (
            ref.get("key") != key
            or ref.get("input_sha256") != digest(value)
            or not isinstance(ref.get("sha256"), str)
            or not HEX64.fullmatch(ref["sha256"])
        ):
            raise ValueError("Managed result reference does not match this investigation")
        obj = self.s3.get_object(Bucket=self.bucket, Key=key)
        try:
            data = obj["Body"].read(MAX_BYTES + 1)
        finally:
            obj["Body"].close()
        if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != ref["sha256"]:
            raise ValueError("Managed result digest mismatch")
        record = json.loads(data)
        if (
            record.get("input_sha256") != digest(value)
            or record.get("judge") != judge
            or record.get("source_revision") != self.revision
            or record.get("evaluator_function_arn") != self.functions[judge]
        ):
            raise ValueError("Managed result identity mismatch")
        retained: dict = record["retained"]
        if retained.get("judge") != judge or retained.get("status") not in {"COMPLETED", "ERROR"}:
            raise ValueError("Invalid retained review")
        if retained["status"] == "COMPLETED":
            parsed = reviewer.parse_structured_review(retained["raw"], rubric, value["answer"])
            if retained.get("review") != {"judge": judge, **parsed} or any(
                judging.utf16_units(c["reason"]) > judging.MAX_REASON_UNITS
                for c in parsed["criteria"]
            ):
                raise ValueError("Retained review failed citation validation")
        checks = {c["id"]: c["grade"] for c in retained.get("review", {}).get("criteria", [])}
        label = "PASS" if checks and all(v == "PASS" for v in checks.values()) else "NOT_PASS"
        if retained["status"] != "COMPLETED":
            label = "INCOMPLETE"
        if ref.get("checks") != checks or result.get("label") != label:
            raise ValueError("Service summary differs from the retained review")
        retained["managed_evaluation"] = {
            "evaluator_id": evaluator_id,
            "bucket": self.bucket,
            "key": key,
            "sha256": ref["sha256"],
            "input_sha256": digest(value),
        }
        return retained
