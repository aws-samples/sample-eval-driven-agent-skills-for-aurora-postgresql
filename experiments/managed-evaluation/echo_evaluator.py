"""Discovery only: store exactly what AgentCore Evaluations sends a code-based evaluator."""

import hashlib
import json
import os
import time

import boto3

S3 = boto3.client("s3")


def handler(event, context):
    """Store the received event under echo/ and report how many spans it carried."""
    body = json.dumps(event, sort_keys=True, ensure_ascii=False).encode()
    name = str(event.get("evaluatorName", "unknown"))
    key = f"echo/{name}/{int(time.time() * 1000)}-{hashlib.sha256(body).hexdigest()[:12]}.json"
    S3.put_object(
        Bucket=os.environ["ARCHIVE_BUCKET"],
        Key=key,
        Body=body,
        ServerSideEncryption="aws:kms",
        SSEKMSKeyId=os.environ["ARCHIVE_KEY_ARN"],
    )
    spans = event.get("evaluationInput", {}).get("sessionSpans", [])
    return {
        "label": "RECEIVED",
        "value": float(len(spans)),
        "explanation": f"{len(spans)} spans, {len(body)} bytes, stored as {key}",
    }
