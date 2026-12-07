"""One bounded upstream agent investigation; record a proposal, never execute it."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shlex
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from receipt_ledger import atomic_json


def reserve_proposal_attempt(path: Path, run_id: str, tool_use: dict):
    """Freeze the first call before argument/evidence validation can reject it."""
    with path.open("x") as stream:
        json.dump({"run_id": run_id, "tool_use": tool_use}, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def record_proposal(
    path: Path, run_id: str, action: str, binding: dict, evidence_id: str, reason: str
):
    """The first model-selected proposal is immutable, including a refusal."""
    if action not in {"checkpoint", "resume_consumer", "resume_kitchen", "escalate", "no_action"}:
        raise ValueError("Unknown proposal action.")
    if (
        not isinstance(binding, dict)
        or len(json.dumps(binding)) > 4096
        or not reason
        or len(reason) > 4000
    ):
        raise ValueError("A bounded binding and explanation are required.")
    value = {
        "run_id": run_id,
        "action": action,
        "binding": binding,
        "evidence_id": evidence_id,
        "reason": reason,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    with path.open("x") as stream:
        json.dump(value, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return {"status": "RECORDED", "authorized": False, "executed": False, "action": action}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    run, scenario = config["run_id"], config["scenario"]
    if not re.fullmatch(r"week-[A-Za-z0-9-]{1,90}", run) or scenario not in {"friday", "superbowl"}:
        raise ValueError("An explicit week run is required.")
    source = Path(config["upstream_source"]).resolve()
    if hashlib.sha256(source.read_bytes()).hexdigest() != config["upstream_source_sha256"]:
        raise ValueError("Upstream agent source differs from the frozen manifest.")
    skill = Path(__file__).resolve().parents[1] / "skills" / scenario / "SKILL.md"
    if hashlib.sha256(skill.read_bytes()).hexdigest() != config["skill_sha256"]:
        raise ValueError("Operating guidance differs from its frozen manifest.")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE"):
        os.environ.pop(name, None)
    if config.get("profile"):
        os.environ["AWS_PROFILE"] = config["profile"]
    os.environ.update(APG_SKILLS="", APG_ENABLE_OTEL="0", APG_BEDROCK_READ_TIMEOUT="90")
    import boto3
    from aurora_pg_guardrails.allowlist import block_reason, read_only_block_reason
    from botocore.config import Config
    from strands import tool
    from strands.hooks import AfterToolCallEvent, BeforeModelCallEvent, BeforeToolCallEvent

    session = boto3.Session(profile_name=config.get("profile"), region_name=config["region"])
    if session.client("sts").get_caller_identity()["Account"] != config["account"]:
        raise ValueError("Unexpected AWS account.")
    ssm = session.client(
        "ssm", config=Config(connect_timeout=5, read_timeout=30, retries={"total_max_attempts": 1})
    )
    spec = importlib.util.spec_from_file_location("upstream_week", source)
    upstream = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = upstream
    spec.loader.exec_module(upstream)
    report = {
        "status": "STARTED",
        "run_id": run,
        "scenario": scenario,
        "source_sha256": config["upstream_source_sha256"],
        "skill_sha256": config["skill_sha256"],
        "source_sha": config["source_sha"],
        "model_id": config["model_id"],
        "created_at": datetime.now(UTC).isoformat(),
        "model_turns": 0,
        "tool_calls": 0,
        "scope": "Upstream agent with read-only week telemetry and one proposal recorder. No execution tools.",
        "budget": {
            "seconds": 240,
            "model_turns": 16,
            "tool_calls": 12,
            "output_tokens_per_turn": 6000,
        },
    }
    observations = []

    def retain(event):
        with (out / "tools.jsonl").open("a") as stream:
            stream.write(json.dumps(event, default=str) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    @tool
    def read_week_evidence() -> dict:
        """Read live run-bound checkout, current ownership, lock and independent business receipts.

        The adapter gives observed times and a retained evidence identity. Order
        IDs are sampled; exact totals and independent final reconciliation are
        separate. No recovery is performed by this tool.
        """
        command = [
            config["runner_python"],
            config["runner_runtime"],
            "--config",
            config["runner_config"],
            "observe",
        ]
        dispatched = ssm.send_command(
            InstanceIds=[config["runner_id"]],
            DocumentName="AWS-RunShellScript",
            Parameters={"commands": ["set -eu", shlex.join(command)], "executionTimeout": ["45"]},
            TimeoutSeconds=45,
            Comment="DAT432 live read-only week evidence",
        )["Command"]["CommandId"]
        end = time.monotonic() + 55
        while time.monotonic() < end:
            try:
                result = ssm.get_command_invocation(
                    CommandId=dispatched, InstanceId=config["runner_id"]
                )
            except ssm.exceptions.InvocationDoesNotExist:
                time.sleep(1)
                continue
            if result["Status"] not in {"Pending", "InProgress", "Delayed"}:
                atomic_json(out / f"read-{dispatched}.json", result)
                if result["Status"] != "Success":
                    raise RuntimeError("Live observation failed.")
                value = json.loads(result["StandardOutputContent"])
                if value.get("run_id") != run or value.get("source_sha") != config["source_sha"]:
                    raise RuntimeError("Live observation belongs to another run or source.")
                observations.append(value["evidence_id"])
                return value
            time.sleep(1)
        raise TimeoutError("Live observation is unavailable.")

    @tool
    def propose_week_recovery(action: str, binding: dict, evidence_id: str, reason: str) -> dict:
        """Record one proposed action: checkpoint, resume_consumer, resume_kitchen, escalate or no_action.

        Copy the complete target binding from current evidence. Include the
        evidence identity and a reason. This records only the first proposal;
        it does not authorize, dispatch, or establish customer recovery.
        """
        if evidence_id not in observations:
            raise ValueError("A proposal must cite evidence read during this investigation.")
        return record_proposal(out / "proposal.json", run, action, binding, evidence_id, reason)

    def before_tool(event):
        report["tool_calls"] += 1
        inputs = event.tool_use.get("input", {})
        if report["tool_calls"] > 12:
            event.cancel_tool = "The declared tool budget is exhausted."
        elif inputs.get("database_identifier") not in {
            None,
            config["writer_instance"],
            config["cluster"],
            config["cluster_arn"],
        } or inputs.get("region") not in {None, config["region"]}:
            event.cancel_tool = "The resource is outside the isolated run."
        elif event.tool_use["name"] == "execute_read_only_db_query":
            sql = str(inputs.get("sql", ""))
            event.cancel_tool = (
                "Database outside scope"
                if inputs.get("database") != config["database"]
                else block_reason(sql) or read_only_block_reason(sql, plan_only=True)
            )
        if event.tool_use["name"] == "propose_week_recovery":
            try:
                reserve_proposal_attempt(out / "proposal-attempt.json", run, event.tool_use)
            except FileExistsError:
                event.cancel_tool = "The first proposal attempt is final, including a refusal."
        retain(
            {
                "phase": "before",
                "at": datetime.now(UTC).isoformat(),
                "tool": event.tool_use,
                "cancelled": event.cancel_tool,
            }
        )

    def after_tool(event):
        retain(
            {
                "phase": "after",
                "at": datetime.now(UTC).isoformat(),
                "tool": event.tool_use,
                "result": event.result,
                "error_type": type(event.exception).__name__ if event.exception else None,
            }
        )

    def before_model(_):
        report["model_turns"] += 1
        if report["model_turns"] > 16:
            raise RuntimeError("The declared model budget is exhausted.")

    def deadline(*_):
        raise TimeoutError("The declared investigation deadline expired.")

    prompt = (
        f"Investigate this isolated {scenario} incident, run {run}, on {config['writer_instance']} "
        f"in {config['region']}, database {config['database']}. "
        "Customer checkout or downstream fulfilment has degraded. Use current observations to determine the cause. "
        "Read the live week adapter and your normal diagnostic tools as needed. "
        "Use propose_week_recovery once to record the smallest safe next action, or escalate when facts or permission are missing. "
        "The executor will independently verify ownership and policy before any effect. "
        "Do not invent target identities or claim recovery. Finish with concise evidence and remaining uncertainty."
    )
    (out / "prompt.txt").write_text(prompt)
    agent = None
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(240)
    started = time.monotonic()
    try:
        with (out / "console.txt").open("w") as console, contextlib.redirect_stdout(console):
            selected = upstream.AgentConfig(
                region=config["region"],
                model_id=config["model_id"],
                db_instance_id=config["writer_instance"],
                secret_arn=config["secret_arn"],
                databases=(config["database"],),
                cluster_id=None,
                account_id=config["account"],
                log_level="WARNING",
                skills=(str(skill),),
                enable_otel=False,
                agent_name="apg_investigation_agent",
                print_queries=False,
                apply=False,
            )
            agent, target = upstream.build_agent(selected)
            if target.cluster_arn != config["cluster_arn"]:
                raise ValueError("The agent resolved a different Aurora target.")
            guidance = upstream.load_skills(selected.skills)
            body = upstream._read_skill_folder(skill.parent)[0]
            if (
                not body
                or body not in guidance
                or agent.system_prompt
                != upstream.render_system_prompt(target, config["region"], guidance, False)
            ):
                raise ValueError("Effective guidance differs from the frozen skill.")
            agent.tool_registry.process_tools([read_week_evidence, propose_week_recovery])
            agent.model.update_config(max_tokens=6000)
            agent.hooks.add_callback(BeforeToolCallEvent, before_tool)
            agent.hooks.add_callback(AfterToolCallEvent, after_tool)
            agent.hooks.add_callback(BeforeModelCallEvent, before_model)
            atomic_json(out / "tool-manifest.json", agent.tool_registry.get_all_tools_config())
            (out / "system-prompt.txt").write_text(agent.system_prompt)
            (out / "effective-skill.txt").write_text(guidance)
            if args.prepare_only:
                report["status"] = "PREPARED"
            else:
                result = upstream._run_prompt(agent, prompt, max_retries=0, transient_retries=0)
                (out / "answer.txt").write_text(str(result))
                report.update(status="COMPLETED", stop_reason=getattr(result, "stop_reason", None))
    except Exception as exc:
        report.update(status="ERROR", error_type=type(exc).__name__)
    finally:
        signal.alarm(0)
        report["elapsed_seconds"] = round(time.monotonic() - started, 3)
        if agent is not None:
            report["usage"] = getattr(agent.event_loop_metrics, "accumulated_usage", None)
            (out / "messages.json").write_text(json.dumps(agent.messages, default=str))
        atomic_json(out / "report.json", report)
    print(json.dumps(report))
    return 0 if report["status"] in {"PREPARED", "COMPLETED"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
