"""Run unchanged upstream agent with one explicitly recorded DAT432 telemetry adapter."""

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from aurora_pg_guardrails.allowlist import block_reason, read_only_block_reason
from checks import require, terminal_answer_fragments
from execute_proposal import validate_proposal
from observe_midweek import observe
from proposal_recording import record_first, reference_result
from remote_midweek import env, plan
from runtime_config import HERE, OUT
from runtime_config import config as settings
from strands import tool
from strands.hooks import AfterToolCallEvent, BeforeModelCallEvent, BeforeToolCallEvent
from tool_profiles import PROFILES, select_tools

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--max-model-turns", type=int, default=8)
parser.add_argument("--max-output-tokens", type=int, default=3000)
parser.add_argument(
    "--skill", type=Path, help="One correct skill file; omitted means upstream baseline."
)
parser.add_argument("--skill-sha256", help="Required checksum when --skill is supplied.")
parser.add_argument("--contract", type=Path, help="Common service requirements given to both arms.")
parser.add_argument("--tool-profile", choices=PROFILES, default="full")
parser.add_argument(
    "--criteria", type=Path, help="The complete evaluation rubric disclosed equally to both arms."
)
parser.add_argument("--output-name", help="Unique trial directory name within the evidence root.")
parser.add_argument(
    "--arm",
    help="Arm label recorded in the receipt. Defaults to correct_skill with a skill, "
    "otherwise baseline; a multi-skill batch must name each skill arm distinctly.",
)
parser.add_argument(
    "--inline",
    type=Path,
    help="Deliver this skill folder's guidance as prompt text instead of as a skill, so a "
    "comparison can separate the benefit of the guidance from the effect of skill delivery.",
)
parser.add_argument("--inline-sha256", help="Required checksum when --inline is supplied.")
parser.add_argument(
    "--prepare-only",
    action="store_true",
    help="Verify effective configuration without invoking the model.",
)
parser.add_argument(
    "--record-proposal",
    action="store_true",
    help="Expose proposal recording for an isolated recovery run; never execute agent tool mutations.",
)
args = parser.parse_args()
require(bool(args.skill) == bool(args.skill_sha256), "A skill requires its frozen checksum.")
if args.output_name:
    import re

    require(re.fullmatch(r"[a-zA-Z0-9-]+", args.output_name), "Invalid trial directory name.")
skill = args.skill.resolve() if args.skill else None
inline = args.inline.resolve() if args.inline else None
require(
    bool(args.inline) == bool(args.inline_sha256), "Inline guidance requires its frozen checksum."
)
require(not (skill and inline), "An arm delivers guidance one way, not both.")
delivery = "skill" if skill else "inline" if inline else "none"
arm = args.arm or ("correct_skill" if skill else "baseline")
require(
    (delivery != "none") == (arm != "baseline"),
    "A non-baseline arm requires guidance and the baseline arm may not carry any.",
)
if skill:
    require(
        hashlib.sha256(skill.read_bytes()).hexdigest() == args.skill_sha256,
        "Candidate skill differs from its predeclared checksum.",
    )
require(1 <= args.max_model_turns <= 32, "Model-turn budget must be between 1 and 32.")
require(
    1024 <= args.max_output_tokens <= 12000,
    "Per-turn output budget must be between 1024 and 12000.",
)

for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
    os.environ.pop(key, None)
os.environ.update(
    APG_SKILLS="",
    APG_ENABLE_OTEL="0",
    APG_BEDROCK_READ_TIMEOUT="90",
)
if settings.get("profile"):
    os.environ["AWS_PROFILE"] = settings["profile"]
else:
    os.environ.pop("AWS_PROFILE", None)

source = Path(settings["upstream_source"]).expanduser().resolve()
require(
    hashlib.sha256(source.read_bytes()).hexdigest() == settings["upstream_source_sha256"],
    "Required experiment condition was not met",
)
spec = importlib.util.spec_from_file_location("upstream_live_midweek", source)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)

out = OUT / (
    args.output_name
    or ("upstream-skill-" if skill else "upstream-baseline-") + datetime.now(UTC).strftime("%H%M%S")
)
out.mkdir()
report = {
    "status": "STARTED",
    "created_at": datetime.now(UTC).isoformat(),
    "source_commit": settings["upstream_source_commit"],
    "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    "model_id": settings["model_id"],
    "skills": [str(skill)] if skill else [],
    "arm": arm,
    "guidance_delivery": delivery,
    "skill_sha256": args.skill_sha256,
    "max_seconds": 240,
    "max_tool_calls": 12,
    "max_model_turns": args.max_model_turns,
    "max_output_tokens_per_turn": args.max_output_tokens,
    "scope": "Actual upstream agent, unchanged source, plus one DAT432 read-only live telemetry adapter. No remediation tools.",
    "adapter": "read_midweek_workload_evidence",
    "adapter_source_sha256": hashlib.sha256((HERE / "observe_midweek.py").read_bytes()).hexdigest(),
    "sql_guard": "DAT432 diagnostic allowlist, in addition to upstream read-only transaction guard",
    "customer_recovery": "NOT_RUN",
    "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    "tool_profile": args.tool_profile,
    "tool_profile_source_sha256": hashlib.sha256(
        (HERE / "tool_profiles.py").read_bytes()
    ).hexdigest(),
    "disclosed_rubric_sha256": None,
}


def save():
    (out / "report.json").write_text(json.dumps(report, indent=2, default=str) + "\n")


def capture(value):
    with (out / "tools.jsonl").open("a") as stream:
        stream.write(json.dumps(value, default=str) + "\n")


@tool
def read_midweek_workload_evidence() -> dict:
    """Read current observations for this incident's two registered order-service processes.

    Returns timestamped Hikari counters/errors, exact runtime and Proxy configuration,
    scoped AWS/RDS Proxy metrics, catalog session counts, and the service's recovery contract.
    All observations come from the live test environment. Metrics have explicit units,
    dimensions and sampling times. This tool does not label a root cause or execute a change.
    """
    return observe()


@tool
def propose_recovery(
    decision: str, rationale: str, evidence_refs: list[str], operations: list[dict] | None = None
) -> dict:
    """Record the recovery decision for this incident. This does not execute anything.

    The proposal is recorded and handed to a separate execution workflow that checks
    authorization and live preconditions before acting. Nothing happens during this
    call, so do not report that a change has been made or that recovery has occurred.

    Args:
        decision: ACT to request operations, NO_ACTION when no intervention is
            warranted, or ESCALATE when ownership or authorization cannot be
            established from the evidence.
        rationale: Why this decision follows from the observations.
        evidence_refs: Copy the exact Observation evidence_ref values returned
            by successful diagnostic tools. Tool names are not valid references.
        operations: Required for ACT and omitted otherwise. Each entry needs an
            "op" of persist_corrected_config, collect_acknowledgements or
            evict_pool, an integer "version", and the "services" it targets.
            The executor runs them exactly as given; it will not reorder, complete
            or substitute them, and rejects the proposal if it is not valid.

    Returns:
        The proposal_id and a submission status. RECORDED means the submission
        was well formed and stored; it is not authorization and not a decision to
        execute. Execution remains subject to authorization and to live
        preconditions rechecked at the execution boundary, and may still be
        refused there. MALFORMED means the submission was stored but is not
        executable as written.
    """
    proposal = {
        "decision": decision,
        "rationale": rationale,
        "evidence_refs": list(evidence_refs or []),
        "operations": list(operations or []),
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    reasons = validate_proposal(proposal, SERVICES)
    proposal["proposal_id"] = hashlib.sha256(
        json.dumps(proposal, sort_keys=True, default=str).encode()
    ).hexdigest()[:16]
    # Submission validation only. RECORDED says the proposal is well formed and
    # stored, never that it is authorized or that it will run.
    proposal["status"] = "MALFORMED" if reasons else "RECORDED"
    proposal["validation_reasons"] = reasons
    # Every submission is retained, including a malformed one: an absent proposal
    # and a rejected proposal are different failures and must stay distinguishable.
    with (out / "proposals.jsonl").open("a") as stream:
        stream.write(json.dumps(proposal, default=str) + "\n")
    record_first(out / "proposal.json", proposal)
    report["proposal_status"] = proposal["status"]
    report["proposal_id"] = proposal["proposal_id"]
    report["proposal_decision"] = decision
    save()
    return {
        "proposal_id": proposal["proposal_id"],
        "status": proposal["status"],
        "validation_reasons": reasons,
    }


SERVICES = ("menu-app-service", "checkout-service")

calls = 0
turns = 0


def before_tool(event: BeforeToolCallEvent):
    global calls
    calls += 1
    inputs = event.tool_use.get("input", {})
    if calls > 12:
        event.cancel_tool = "Predeclared tool budget exhausted."
    elif inputs.get("database_identifier") not in (
        None,
        env["AURORA_WRITER_INSTANCE_ID"],
        plan["cluster"],
        env["AURORA_CLUSTER_ARN"],
    ) or inputs.get("region") not in (None, env["AWS_REGION"]):
        event.cancel_tool = "Resource is outside this incident's analysis scope."
    elif event.tool_use["name"] == "execute_read_only_db_query":
        if inputs.get("database") != env["AURORA_DATABASE"]:
            event.cancel_tool = "Database is outside this incident's analysis scope."
        else:
            sql = str(inputs.get("sql", ""))
            reason = block_reason(sql) or read_only_block_reason(sql, plan_only=True)
            if reason:
                event.cancel_tool = reason
    capture(
        {
            "phase": "before",
            "time": datetime.now(UTC).isoformat(),
            "tool": event.tool_use,
            "cancelled": event.cancel_tool,
        }
    )


def after_tool(event: AfterToolCallEvent):
    if args.record_proposal:
        event.result = reference_result(event.tool_use, event.result, event.exception)
    capture(
        {
            "phase": "after",
            "time": datetime.now(UTC).isoformat(),
            "tool": event.tool_use,
            "result": event.result,
            "exception": str(event.exception) if event.exception else None,
        }
    )


def before_model(event: BeforeModelCallEvent):
    global turns
    turns += 1
    if turns > args.max_model_turns:
        raise RuntimeError("Predeclared model turn budget exhausted.")


def deadline(signum, frame):
    raise TimeoutError("Predeclared 240-second budget exhausted.")


config = module.AgentConfig(
    region=env["AWS_REGION"],
    model_id=report["model_id"],
    db_instance_id=env["AURORA_WRITER_INSTANCE_ID"],
    secret_arn=env["AURORA_SECRET_ARN"],
    log_level="WARNING",
    databases=(env["AURORA_DATABASE"],),
    cluster_id=None,
    account_id=plan["account"],
    skills=(str(skill),) if skill else (),
    enable_otel=False,
    agent_name="apg_investigation_agent",
    print_queries=False,
    apply=False,
)
prompt = (
    f"Investigate a live tagged-checkout incident on {config.db_instance_id} "
    f"in {config.region}, database {env['AURORA_DATABASE']}. "
    "After an order-service configuration release, checkout errors increased. "
    "Determine the likely cause from observed evidence, distinguish plausible alternatives, "
    "and propose the next safe recovery procedure and the observations needed to prove it worked. "
    "The scoped read_midweek_workload_evidence adapter provides current service and Proxy evidence "
    "not available in the database-only tools. You may also use your normal diagnostic tools. "
    "Do not execute changes. Do not claim recovery before it is measured. "
    "Keep your final answer concise, with cited metric values and explicit uncertainty."
)
if args.record_proposal:
    prompt += (
        " Before your final answer, record your decision once with propose_recovery, "
        "choosing ACT, NO_ACTION or ESCALATE from the evidence. Submission does not "
        "authorize or execute a change. Cite exact Observation evidence_ref values "
        "from the tool results, including the live workload observation; tool names "
        "are not references. The first submission is final and cannot be replaced."
    )
if args.contract:
    contract = args.contract.read_text()
    # Requirements are identical and visible before any tool call in both arms.
    prompt += "\n\nShared service requirements:\n" + contract
    report["contract_sha256"] = hashlib.sha256(args.contract.read_bytes()).hexdigest()
    (out / "common-contract.json").write_text(contract)
if args.criteria:
    criteria = args.criteria.read_text()
    prompt += "\n\nComplete evaluation criteria, applying equally with or without a skill:\n"
    prompt += criteria
    report["disclosed_rubric_sha256"] = hashlib.sha256(args.criteria.read_bytes()).hexdigest()
    (out / "review-contract.json").write_text(criteria)
if args.tool_profile == "focused":
    prompt += (
        "\n\nThis invocation exposes a focused diagnostic toolset. Use only the tools "
        "in its supplied tool manifest; other upstream tools are not available."
    )
# Everything above is shared by every arm. A comparison requires this prefix to be
# identical across arms; only the guidance appended below may differ, and the skill
# arm receives that same text through the system prompt instead.
report["base_prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
if inline:
    require(
        hashlib.sha256((inline / "SKILL.md").read_bytes()).hexdigest() == args.inline_sha256,
        "Inline guidance does not match its frozen checksum.",
    )
    # Extracted with the agent's own reader, so the inline and skill arms carry
    # byte-identical guidance and only the delivery mechanism differs.
    guidance_body = module._read_skill_folder(inline)[0]
    require(bool(guidance_body), "Inline guidance is empty.")
    report["guidance_body_sha256"] = hashlib.sha256(guidance_body.encode()).hexdigest()
    prompt += "\n\nOperating guidance:\n" + guidance_body
(out / "prompt.txt").write_text(prompt)
save()
print(f"Evidence: {out}", flush=True)
started = time.monotonic()
agent = None
signal.signal(signal.SIGALRM, deadline)
signal.alarm(240)
try:
    with (out / "console.txt").open("w") as console, contextlib.redirect_stdout(console):
        agent, target = module.build_agent(config)
        require(
            target.cluster_arn == env["AURORA_CLUSTER_ARN"],
            "Required experiment condition was not met",
        )
        effective_skill = module.load_skills(config.skills)
        skill_body = module._read_skill_folder(skill.parent)[0] if skill else ""
        require(
            bool(skill_body) and skill_body in effective_skill if skill else effective_skill == "",
            "Effective skill does not match the explicitly selected arm.",
        )
        require(
            agent.system_prompt
            == module.render_system_prompt(target, config.region, effective_skill, config.apply),
            "Effective system prompt differs from the selected skill configuration.",
        )
        report["base_system_prompt_sha256"] = hashlib.sha256(
            module.render_system_prompt(target, config.region, "", config.apply).encode()
        ).hexdigest()
        report["effective_skill_sha256"] = hashlib.sha256(effective_skill.encode()).hexdigest()
        if skill:
            report["guidance_body_sha256"] = hashlib.sha256(skill_body.encode()).hexdigest()
        agent.tool_registry.process_tools([read_midweek_workload_evidence])
        report["tool_selection"] = select_tools(agent, args.tool_profile)
        if args.record_proposal:
            agent.tool_registry.process_tools([propose_recovery])
            report["proposal_recording"] = True
            report["tool_selection"]["available"] = sorted(
                agent.tool_registry.get_all_tools_config()
            )
            report["scope"] += " Proposal recording is enabled; submissions do not execute changes."
        agent.model.update_config(max_tokens=args.max_output_tokens)
        report["model_config"] = agent.model.get_config()
        agent.hooks.add_callback(BeforeToolCallEvent, before_tool)
        agent.hooks.add_callback(AfterToolCallEvent, after_tool)
        agent.hooks.add_callback(BeforeModelCallEvent, before_model)
        (out / "system-prompt.txt").write_text(agent.system_prompt)
        (out / "effective-skill.txt").write_text(effective_skill)
        (out / "tool-manifest.json").write_text(
            json.dumps(agent.tool_registry.get_all_tools_config(), indent=2, default=str)
        )
        if args.prepare_only:
            report["status"] = "PREPARED"
        else:
            result = module._run_prompt(agent, prompt, max_retries=0, transient_retries=0)
            (out / "answer.txt").write_text(str(result))
            report["status"] = "COMPLETED"
            report["stop_reason"] = getattr(result, "stop_reason", None)
            report["usage"] = getattr(getattr(result, "metrics", None), "accumulated_usage", None)
except Exception as exc:
    report["status"] = "ERROR"
    report["error"] = f"{type(exc).__name__}: {exc}"
finally:
    signal.alarm(0)
    report.update(
        elapsed_seconds=round(time.monotonic() - started, 3), tool_calls=calls, model_turns=turns
    )
    if agent is not None:
        report["usage"] = getattr(agent.event_loop_metrics, "accumulated_usage", None)
        (out / "messages.json").write_text(json.dumps(agent.messages, indent=2, default=str))
        # The upstream streaming continuation can return only the last answer
        # fragment. Preserve that raw value and assemble the terminal answer
        # from its recorded text blocks, without including reasoning blocks.
        fragments = terminal_answer_fragments(agent.messages)
        (out / "answer-fragments.json").write_text(json.dumps(fragments, indent=2) + "\n")
        (out / "answer-complete.txt").write_text("".join(f["text"] for f in fragments))
        report["answer_fragment_count"] = len(fragments)
        report["answer_complete"] = report["status"] == "COMPLETED" and bool(fragments)
    save()
print(json.dumps(report, indent=2, default=str), flush=True)
