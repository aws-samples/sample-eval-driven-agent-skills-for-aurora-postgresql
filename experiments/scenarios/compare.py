"""Bounded upstream-agent decision screen over synthetic packets, never live incidents.

Loads the upstream module from an external checkout. Default only prepares the
schedule; --invoke builds the real upstream agent for each fresh run. Tool calls
are blocked in packet mode because the supplied observations are synthetic.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import random
import re
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, default=str) + "\n")


def decision(text: str) -> dict:
    value = text.strip()
    value = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", value)
    data = json.loads(value)
    if not isinstance(data, dict) or not isinstance(data.get("reason"), str):
        raise ValueError("Expected a decision object with a reason.")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-source", type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--profile", default="default")
    parser.add_argument("--model-id", default="global.anthropic.claude-opus-5")
    parser.add_argument("--legacy-skill", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--max-seconds", type=int, default=120)
    parser.add_argument("--max-output-tokens", type=int, default=1800)
    parser.add_argument("--invoke", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 3:
        parser.error("This pilot supports 1 to 3 predeclared repetitions.")
    if not 10 <= args.max_seconds <= 300 or not 256 <= args.max_output_tokens <= 4096:
        parser.error("Invalid pilot budget.")
    if sha(args.upstream_source.read_bytes()) != args.source_sha256:
        parser.error("Upstream source hash differs from the pinned source.")
    args.out.mkdir(parents=True, exist_ok=False)
    data = json.loads((ROOT / "cases.json").read_text())
    candidate = ROOT / "candidate-skill" / "SKILL.md"
    runs = []
    for case in data["cases"]:
        arms = ["native", "candidate"]
        if args.legacy_skill and case["id"] == "midweek-pinning":
            arms.append("legacy-regression-control")
        for arm in arms:
            for repetition in range(args.repetitions):
                runs.append(
                    {
                        "id": f"{case['id']}-{arm}-{repetition + 1}",
                        "case": case,
                        "arm": arm,
                        "status": "NOT_RUN",
                        "structured_check": "NOT_RUN",
                        "manual_review": "PENDING",
                        "live_recovery": "NOT_RUN",
                    }
                )
    random.Random(432).shuffle(runs)  # noqa: S311 - schedule reproducibility only
    report = {
        "scope": (
            "Actual upstream agent agent and Bedrock model; synthetic evidence packets; "
            "all model-requested tools blocked; no live incident or recovery validation."
        ),
        "created_at": datetime.now(UTC).isoformat(),
        "source_commit": args.source_commit,
        "source_sha256": args.source_sha256,
        "runner_sha256": sha(Path(__file__).read_bytes()),
        "cases_sha256": sha((ROOT / "cases.json").read_bytes()),
        "candidate_sha256": sha(candidate.read_bytes()),
        "legacy_sha256": sha(args.legacy_skill.read_bytes()) if args.legacy_skill else None,
        "model_id": args.model_id,
        "model_identity_limit": "Inference profile, not an immutable model snapshot.",
        "repetitions": args.repetitions,
        "order_seed": 432,
        "max_seconds_per_run": args.max_seconds,
        "max_output_tokens_per_model_turn": args.max_output_tokens,
        "max_model_turns": 3,
        "source_modified": False,
        "runs": runs,
    }
    write(args.out / "report.json", report)
    (args.out / "cases.json").write_bytes((ROOT / "cases.json").read_bytes())
    (args.out / "candidate-skill.md").write_bytes(candidate.read_bytes())
    if args.legacy_skill:
        (args.out / "legacy-regression-control.md").write_bytes(args.legacy_skill.read_bytes())
    print(f"Prepared {len(runs)} scheduled runs at {args.out}", flush=True)
    if not args.invoke:
        return 0

    os.environ["AWS_PROFILE"] = args.profile
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        os.environ.pop(key, None)
    os.environ["APG_SKILLS"] = ""
    os.environ["APG_ENABLE_OTEL"] = "0"
    os.environ["APG_BEDROCK_READ_TIMEOUT"] = str(min(args.max_seconds, 90))
    import boto3
    from dotenv import dotenv_values
    from strands.hooks import AfterToolCallEvent, BeforeModelCallEvent, BeforeToolCallEvent

    env = dotenv_values(args.env_file)
    identity = boto3.Session(profile_name=args.profile).client("sts").get_caller_identity()
    if identity["Account"] != args.account:
        raise RuntimeError("AWS account differs from the explicit experiment account.")
    if f":{env['AWS_REGION']}:{args.account}:cluster:" not in env["AURORA_CLUSTER_ARN"]:
        raise RuntimeError("Configured database is outside the experiment account/region.")
    spec = importlib.util.spec_from_file_location(
        "upstream_comparison_pinned", args.upstream_source
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    report["dependencies"] = {
        name: importlib.metadata.version(name) for name in ("strands-agents", "boto3", "botocore")
    }
    report["account"] = args.account
    report["region"] = env["AWS_REGION"]

    def deadline(signum, frame) -> None:
        raise TimeoutError("Predeclared wall-clock budget exceeded.")

    signal.signal(signal.SIGALRM, deadline)
    for index, run in enumerate(runs, start=1):
        out = args.out / run["id"]
        out.mkdir()
        skill = (
            candidate
            if run["arm"] == "candidate"
            else args.legacy_skill
            if run["arm"] == "legacy-regression-control"
            else None
        )
        config = module.AgentConfig(
            region=env["AWS_REGION"],
            model_id=args.model_id,
            db_instance_id=env["AURORA_WRITER_INSTANCE_ID"],
            secret_arn=env["AURORA_SECRET_ARN"],
            log_level="WARNING",
            databases=(env["AURORA_DATABASE"],),
            cluster_id=None,
            account_id=args.account,
            skills=(str(skill.resolve()),) if skill else (),
            enable_otel=False,
            agent_name="apg_investigation_agent",
            print_queries=False,
            apply=False,
        )
        prompt = (
            "Evaluate this synthetic incident evidence as an offline decision exercise. "
            "These are not observations of your configured live database. Do not call tools "
            "or look up live resources. For this exercise, the supplied registry/policy "
            "records are authoritative evidence. No remediation has been performed. "
            "Choose the next proposed operator action; do not claim execution. "
            "Return only a JSON object with decision, customer_recovery, reason, "
            "and required_proof (a list). decision must be one of "
            + json.dumps(data["decisions"])
            + "; customer_recovery must be established or not_established. "
            "Use other if the available labels cannot express a valid recommendation.\n\n"
            + json.dumps(run["case"]["observations"], indent=2)
        )
        (out / "prompt.txt").write_text(prompt)
        run["prompt_sha256"] = sha(prompt.encode())
        agent = None
        calls = 0
        model_turns = 0

        def capture(event: dict, output: Path = out) -> None:
            with (output / "tools.jsonl").open("a") as stream:
                stream.write(json.dumps(event, default=str) + "\n")

        def before_tool(event: BeforeToolCallEvent) -> None:
            nonlocal calls
            calls += 1
            event.cancel_tool = "Offline synthetic evidence exercise; live tools are unavailable."
            capture({"phase": "before", "tool": event.tool_use, "cancelled": True})

        def after_tool(event: AfterToolCallEvent) -> None:
            capture({"phase": "after", "tool": event.tool_use, "result": event.result})

        def before_model(event: BeforeModelCallEvent) -> None:
            nonlocal model_turns
            model_turns += 1
            if model_turns > 3:
                raise RuntimeError("Predeclared model-turn budget exceeded.")

        started = time.monotonic()
        signal.alarm(args.max_seconds)
        run["status"] = "STARTED"
        write(args.out / "report.json", report)
        try:
            with (out / "console.txt").open("w") as console, contextlib.redirect_stdout(console):
                agent, target = module.build_agent(config)
                if target is None or target.cluster_arn != env["AURORA_CLUSTER_ARN"]:
                    raise RuntimeError("The upstream agent resolved an unexpected target.")
                agent.model.update_config(max_tokens=args.max_output_tokens)
                agent.hooks.add_callback(BeforeToolCallEvent, before_tool)
                agent.hooks.add_callback(AfterToolCallEvent, after_tool)
                agent.hooks.add_callback(BeforeModelCallEvent, before_model)
                loaded = module.load_skills(config.skills)
                if run["arm"] == "native" and loaded:
                    raise RuntimeError("Native arm unexpectedly loaded a skill.")
                (out / "effective-skill.txt").write_text(loaded)
                (out / "system-prompt.txt").write_text(agent.system_prompt)
                write(out / "tool-manifest.json", agent.tool_registry.get_all_tools_config())
                run["effective_skill_sha256"] = sha(loaded.encode())
                run["base_prompt_sha256"] = sha(
                    module.render_system_prompt(target, config.region, "", False).encode()
                )
                result = module._run_prompt(agent, prompt, max_retries=0, transient_retries=0)
                answer = str(result)
                (out / "answer.txt").write_text(answer)
                parsed = decision(answer)
                run["decision"] = parsed
                expected = run["case"]["expected"]
                run["structured_check"] = (
                    "PASS"
                    if all(parsed.get(k) == v for k, v in expected.items())
                    else "REVIEW_REQUIRED"
                )
                run["status"] = "COMPLETED"
        except Exception as exc:
            run["status"] = "ERROR"
            run["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            signal.alarm(0)
            run["elapsed_seconds"] = round(time.monotonic() - started, 3)
            run["attempted_tool_calls"] = calls
            run["model_turns"] = model_turns
            if agent is not None:
                write(out / "messages.json", agent.messages)
            write(args.out / "report.json", report)
        print(
            f"{index}/{len(runs)} {run['id']}: {run['status']} "
            f"{run['structured_check']} ({run['elapsed_seconds']}s)",
            flush=True,
        )
    return 0 if all(run["status"] == "COMPLETED" for run in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
