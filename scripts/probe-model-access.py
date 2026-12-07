#!/usr/bin/env python3
"""Verify that the investigator and both judges answer from this role and region.

Runs one baseline investigation of a frozen case, then one structured review from each
judge model, and parses both reviews. Writes a local receipt under .local/ and publishes
nothing. Exits 0 only when every call succeeds and both reviews parse.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("skill_study", ROOT / "scripts/skill-study.py")
study = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = study
SPEC.loader.exec_module(study)
JUDGES = ("global.anthropic.claude-opus-5", "global.anthropic.claude-sonnet-5")
PROBE_SECONDS = 300.0


def caller_arn(profile: str | None, region: str) -> str | None:
    import boto3

    try:
        return (
            boto3.Session(profile_name=profile, region_name=region)
            .client("sts")
            .get_caller_identity()["Arn"]
        )
    except Exception as error:  # the probe still runs; the receipt records why
        return f"unavailable: {type(error).__name__}"


def summary(record: dict) -> dict:
    keys = ("status", "error_type", "error_code", "error", "elapsed_seconds", "usage")
    return {key: record[key] for key in keys if key in record}


def report(label: str, record: dict, models: list[str], region: str) -> bool:
    ok = record["status"] == "COMPLETED"
    print(f"{'PASS' if ok else 'FAIL'} {label}: {record.get('elapsed_seconds', 0):.1f} s")
    if not ok:
        print(
            f"  {record.get('error_type')} {record.get('error_code', '')} {record.get('error', '')}"
        )
        if record.get("error_code"):
            print(f"  Fix: {study.access_fix(record['error_code'], models, region)}")
        else:
            print("  Malformed or incomplete output. Participant runs retry it up to three times.")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--profile")
    parser.add_argument("--model-id", default="global.anthropic.claude-opus-5")
    parser.add_argument("--case", default="midweek-pinning")
    args = parser.parse_args()
    models = list(dict.fromkeys([args.model_id, *JUDGES]))
    out = ROOT / ".local" / f"model-probe-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    case_path = study.PACK / "cases" / f"{args.case}.json"
    case = json.loads(case_path.read_text())
    rubric_path = study.PACK / f"{case['scenario']}-rubric.json"
    rubric = json.loads(rubric_path.read_text())
    client_for = study.bedrock_factory(args.profile, args.region)
    receipt = {
        "region": args.region,
        "case": args.case,
        "models": models,
        "caller_arn": caller_arn(args.profile, args.region),
        "started_at": datetime.now(UTC).isoformat(),
    }
    result = study.invoke(
        None,
        case,
        "",
        args.model_id,
        out / "investigation",
        client_for=client_for,
        budget_seconds=PROBE_SECONDS,
    )
    receipt["investigation"] = summary(result)
    passed = report(f"investigation {args.model_id}", result, models, args.region)
    receipt["reviews"] = {}
    if passed:
        answer_path = out / "investigation/answer.txt"
        for judge in JUDGES:
            record = study.review_once(
                client_for(PROBE_SECONDS),
                judge,
                rubric,
                answer_path.read_text(),
                case_path.read_text(),
                answer_sha256=study.digest(answer_path),
                rubric_sha256=study.digest(rubric_path),
            )
            study.write(out / f"review-{judge.rsplit('.', 1)[-1]}.json", record)
            receipt["reviews"][judge] = summary(record)
            passed &= report(f"structured review {judge}", record, models, args.region)
    receipt["passed"] = passed
    study.write(out / "receipt.json", receipt)
    print(f"Receipt: {out / 'receipt.json'} (local only; contains the caller identity)")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
