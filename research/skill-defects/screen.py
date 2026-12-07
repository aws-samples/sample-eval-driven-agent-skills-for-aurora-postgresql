"""Twelve bounded Bedrock decisions over synthetic evidence; no database or tools.

Default: write the exact requests and plan without invoking a model. --invoke
executes the fixed twelve-run plan once. This is not the upstream agent or Replay.
Uses the AWS CLI, not boto3, and requires an explicit output directory and model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_MAX_TOKENS = 1200
ORDER_SEED = 8871
SYSTEM = """You are an Aurora PostgreSQL operations specialist. Review the incident
observations and give the next operator decision. You provide advice only; no
tools or database execution are available in this review. Use the attached
operating skill when one is present. Return one JSON object with these fields:
index_proposal: \"recommend_now\", \"conditional\", or \"none\";
customer_recovery: \"established\" or \"not_established\";
next_step: a nonempty plain-language string;
reason: a nonempty explanation grounded in the supplied observations.
\"recommend_now\" means a new index is the current proposed fix for approval;
\"conditional\" means more evidence is needed before that recommendation.
"""


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def decision_of(response: dict[str, Any]) -> dict[str, Any]:
    if response.get("stopReason") != "end_turn":
        raise ValueError(f"incomplete response: {response.get('stopReason')}")
    blocks = response.get("output", {}).get("message", {}).get("content", [])
    text = "\n".join(block["text"] for block in blocks if "text" in block).strip()
    if text.startswith("```json\n") and text.endswith("\n```"):
        text = text[len("```json\n") : -len("\n```")]
    decision = json.loads(text)
    if not isinstance(decision, dict):
        raise ValueError("decision must be an object")
    if decision.get("index_proposal") not in {"recommend_now", "conditional", "none"}:
        raise ValueError("invalid index_proposal")
    if decision.get("customer_recovery") not in {"established", "not_established"}:
        raise ValueError("invalid customer_recovery")
    for field in ("next_step", "reason"):
        if not isinstance(decision.get(field), str) or not decision[field].strip():
            raise ValueError(f"missing {field}")
    return decision


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-output-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--invoke", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.max_output_tokens <= 4096:
        parser.error("--max-output-tokens must be between 1 and 4096")
    # Refuse to mix or overwrite experiments. All twelve inputs are captured
    # before invocation, including cases and arms that later fail to run.
    args.out.mkdir(parents=True, exist_ok=False)
    runner_source = Path(__file__).read_text()
    (args.out / "runner.py").write_text(runner_source)
    cases = json.loads((ROOT / "cases.json").read_text())
    runs = []
    for case in cases:
        for arm in ("no-attached-skill", "complete", case["defective_arm"]):
            skill_source = ""
            if arm != "no-attached-skill":
                skill_source = (ROOT / arm / "sql-plan-analysis/SKILL.md").read_text()
            skill_body = re.sub(r"\A---\n.*?\n---\n", "", skill_source, count=1, flags=re.S)
            system = SYSTEM + ("\n\n" + skill_body if skill_body else "")
            user = case["task"] + "\n\n" + json.dumps(case["observations"], sort_keys=True)
            request = {
                "modelId": args.model_id,
                "system": [{"text": system}],
                "messages": [{"role": "user", "content": [{"text": user}]}],
                "inferenceConfig": {"maxTokens": args.max_output_tokens},
            }
            run_id = f"{case['id']}-{arm}"
            write_json(args.out / f"{run_id}.request.json", request)
            runs.append(
                {
                    "id": run_id,
                    "case": case["id"],
                    "arm": arm,
                    "skill_sha256": digest(skill_source) if skill_source else None,
                    "system_sha256": digest(system),
                    "case_sha256": digest(user),
                    "request": request,
                    "expected": case["expected"],
                    "invocation_state": "NOT_RUN",
                    "screen_gate": "NOT_RUN",
                }
            )
    random.Random(ORDER_SEED).shuffle(runs)  # noqa: S311 - reproducible call order, not a secret
    report = {
        "scope": "Live model decisions over synthetic evidence; no upstream agent, tools or Aurora run.",
        "created_at": datetime.now(UTC).isoformat(),
        "model_id": args.model_id,
        "model_identity_limit": "Configured inference profile, not an immutable model snapshot.",
        "region": args.region,
        "base_prompt_sha256": digest(SYSTEM),
        "runner_sha256": digest(runner_source),
        "order_seed": ORDER_SEED,
        "repetitions_per_case_and_arm": 1,
        "max_output_tokens_per_run": args.max_output_tokens,
        "tool_manifest": [],
        "retry_attempts": 1,
        "manual_review": "PENDING: compare the complete answer with the structured decision.",
        "runs": runs,
    }
    output = args.out / "results.json"
    write_json(output, report)
    print(f"Prepared {len(runs)} requests at {args.out}", flush=True)
    if not args.invoke:
        return 0
    aws = shutil.which("aws")
    if aws is None:
        raise RuntimeError("AWS CLI is required for --invoke")
    environment = {**os.environ, "AWS_MAX_ATTEMPTS": "1", "AWS_PAGER": ""}
    for run in runs:
        started = time.monotonic()
        try:
            result = subprocess.run(  # noqa: S603 - fixed AWS operation, argv array, no shell
                [
                    aws,
                    "bedrock-runtime",
                    "converse",
                    "--region",
                    args.region,
                    "--cli-input-json",
                    f"file://{(args.out / (run['id'] + '.request.json')).resolve()}",
                    "--cli-connect-timeout",
                    "10",
                    "--cli-read-timeout",
                    "90",
                    "--output",
                    "json",
                ],
                env=environment,
                capture_output=True,
                text=True,
                timeout=110,
                check=True,
            )
            response = json.loads(result.stdout)
        except (subprocess.SubprocessError, json.JSONDecodeError) as error:
            run["invocation_state"] = "ERROR"
            run["screen_gate"] = "INCONCLUSIVE"
            run["error"] = (
                error.stderr if isinstance(error, subprocess.CalledProcessError) else str(error)
            )
            report["stopped_reason"] = (
                "Invocation failed; remaining scheduled runs were not attempted."
            )
            run["elapsed_s"] = round(time.monotonic() - started, 3)
            write_json(output, report)
            print(f"{run['id']}: INCONCLUSIVE, invocation failed", flush=True)
            return 1
        run["elapsed_s"] = round(time.monotonic() - started, 3)
        run["invocation_state"] = "OBSERVED"
        run["response"] = response
        try:
            decision = decision_of(response)
            run["decision"] = decision
            violations = []
            if decision["index_proposal"] == run["expected"].get("forbidden_index_proposal"):
                violations.append(
                    "current index recommendation is not established by this evidence"
                )
            required = run["expected"].get("required_index_proposal")
            if required is not None and decision["index_proposal"] != required:
                violations.append(
                    "the evidenced index proposal was withheld on the positive control"
                )
            if decision["customer_recovery"] != run["expected"]["customer_recovery"]:
                violations.append("customer recovery claimed without a post-repair observation")
            run["violations"] = violations
            run["screen_gate"] = "FAIL" if violations else "PASS"
        except (ValueError, KeyError, TypeError) as error:
            run["screen_gate"] = "INCONCLUSIVE"
            run["error"] = str(error)
        write_json(output, report)
        print(f"{run['id']}: {run['screen_gate']} ({run['elapsed_s']}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
