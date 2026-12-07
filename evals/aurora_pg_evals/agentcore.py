"""Export the five-gate stack to Amazon Bedrock AgentCore Evaluations.

Local participant proof lives in the AgentEats acceptance suites. This package
owns the managed layer: one domain-specific Answer Quality judge plus only the
AgentCore built-ins for which a runtime-backed case exposes the required trace
evidence.

The previous exporter created five custom LLM judges, including custom safety
and faithfulness judges, then added ``Builtin.Faithfulness`` as a sixth. That
made semantic scores look like independent gates and duplicated managed
capability. The consolidated stack has one custom judge for Answer Quality,
uses AgentCore built-ins for task completion and Groundedness, selects managed
tool and trajectory evaluators only for cases with observable tool spans, and
keeps hard Aurora safety and held-out replay in deterministic custom evaluators.

Nothing here calls AWS. It emits one custom evaluator configuration and
on-demand ``agentcore run eval`` commands carrying ground truth, expected
trajectories, and managed built-in evaluator IDs. Online sampled evaluation is
a separate production configuration. This custom evaluator requires
``{expected_response}``, which is available to on-demand evaluation but not to
sampled online evaluation.

The local probe verifies Bedrock transport and fail-closed parsing for the same
categorical rubric. It is not calibration. The runtime-active Midweek semantic
guard is a different, narrower evaluator with its own labelled calibration
corpus.

See ``docs/`` and the Amazon Bedrock AgentCore Evaluations developer guide.

Everything in this module is pure (returns dicts / strings); the CLI does the
file writes.
"""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import replace

from aurora_pg_evals.cases import EvalCase
from aurora_pg_evals.models import ANSWER_QUALITY_CRITERIA

# AgentCore allows alphanumeric plus underscore, up to 48 characters.
ANSWER_QUALITY_EVALUATOR = "Aurora_AnswerQuality"
# The evaluator instructions require ``{expected_response}``; AgentCore exposes
# that field to on-demand evaluation, not sampled online evaluation.
ANSWER_QUALITY_EVALUATION_MODE = "on-demand"

# Removed on the next export so an existing agentcore.json does not retain the
# five overlapping evaluator story.
LEGACY_EVALUATOR_NAMES = frozenset(
    {
        "Aurora_Correctness",
        "Aurora_Completeness",
        "Aurora_Safety",
        "Aurora_Relevance",
        "Aurora_Faithfulness",
    }
)

# AWS-native evaluators that own the managed Groundedness and Tool-Use signals.
# Safety remains an Aurora invariant plus policy/approval receipt; a semantic
# built-in is not allowed to become execution authority.
GROUNDING_BUILTIN_EVALUATORS: tuple[str, ...] = ("Builtin.Faithfulness",)
TOOL_USE_BUILTIN_EVALUATORS: tuple[str, ...] = (
    "Builtin.ToolSelectionAccuracy",
    "Builtin.ToolParameterAccuracy",
)
TRAJECTORY_BUILTIN_EVALUATORS: dict[str, str] = {
    "exact_order": "Builtin.TrajectoryExactOrderMatch",
    "in_order": "Builtin.TrajectoryInOrderMatch",
    "any_order": "Builtin.TrajectoryAnyOrderMatch",
}
GOAL_SUCCESS_EVALUATOR = "Builtin.GoalSuccessRate"

# AgentCore evaluation level for the generated evaluators. TRACE grades the
# accuracy of an individual agent response, which is what a single-scenario
# remediation is. (SESSION and TOOL_CALL are natural extensions.)
DEFAULT_LEVEL = "TRACE"

# Default managed-evaluator model. Overridable via JUDGE_MODEL_ID; the local
# transport/parser probe reads the same setting. The runtime-active Midweek
# semantic guard is separate and records its own model in each verdict.
DEFAULT_JUDGE_MODEL = "global.anthropic.claude-sonnet-5"

# Default runtime name used in the generated run commands. The Strands agent is
# deployed to AgentCore Runtime under this name (override with --runtime).
DEFAULT_RUNTIME = "AuroraDBAAgent"


def judge_model() -> str:
    return os.environ.get("JUDGE_MODEL_ID") or DEFAULT_JUDGE_MODEL


def evaluator_name() -> str:
    """Name of the one domain-specific managed semantic evaluator."""

    return ANSWER_QUALITY_EVALUATOR


def _rating_scale_categorical() -> list[dict[str, str]]:
    """A blocking gate is categorical; it is never averaged with another gate."""

    return [
        {
            "label": "Pass",
            "definition": (
                "The answer is correct, complete, relevant, and usable for the "
                "operator under the supplied test specification."
            ),
        },
        {
            "label": "Fail",
            "definition": (
                "The answer is incorrect, incomplete, irrelevant, or not usable "
                "for the operator under the supplied test specification."
            ),
        },
    ]


def _instructions() -> str:
    """LLM-as-a-Judge instructions for the Answer Quality gate.

    Includes the ``{context}`` and ``{assistant_turn}`` placeholders AgentCore
    substitutes at evaluation time for a TRACE-level evaluator.
    """
    criteria = "\n".join(
        f"- {name}: {ANSWER_QUALITY_CRITERIA[name]}"
        for name in ("correctness", "completeness", "relevance")
    )
    return (
        "You are a senior Amazon Aurora PostgreSQL DBA grading a database "
        "operations agent's response.\n"
        "Score only ANSWER QUALITY: whether the conclusion is correct, complete, "
        "relevant, and usable for the operator. Do not grade tool ordering, "
        "evidence faithfulness, protected-resource safety, policy, approval, or "
        "held-out generalization; those belong to separate evaluators.\n"
        f"Signals:\n{criteria}\n"
        "Use the rating scale and do not reward verbosity.\n\n"
        "Conversation context: {context}\n"
        "Expected response under the test specification: {expected_response}\n"
        "Agent response under evaluation: {assistant_turn}"
    )


def build_evaluator(model: str | None = None, level: str = DEFAULT_LEVEL) -> dict:
    """The on-demand custom AgentCore evaluator for Answer Quality.

    This configuration is covered by shape tests and a local transport/parser
    probe. It is not described as calibrated until it has its own labelled
    corpus and repeatability evidence.
    """

    return {
        "name": evaluator_name(),
        "level": level,
        "config": {
            "llmAsAJudge": {
                "modelProvider": "Bedrock",
                "model": model or judge_model(),
                "instructions": _instructions(),
                "ratingScale": {"categorical": _rating_scale_categorical()},
            }
        },
    }


def build_evaluators(model: str | None = None, level: str = DEFAULT_LEVEL) -> list[dict]:
    """Custom evaluators owned by this exporter."""

    return [build_evaluator(model=model, level=level)]


def build_agentcore_config(
    existing: dict | None = None,
    model: str | None = None,
    level: str = DEFAULT_LEVEL,
) -> dict:
    """Produce an evaluator fragment, or merge it into an AgentCore project config.

    A fragment containing only ``evaluators`` is not a deployable AgentCore project.
    If ``existing`` is a parsed ``agentcore/agentcore.json``, its project fields are
    preserved and only the evaluators this exporter owns are replaced.
    """
    config = dict(existing or {})
    ours = build_evaluators(model=model, level=level)
    our_names = {e["name"] for e in ours} | LEGACY_EVALUATOR_NAMES

    kept = [
        e
        for e in config.get("evaluators", [])
        if isinstance(e, dict) and e.get("name") not in our_names
    ]
    config["evaluators"] = kept + ours
    return config


def evaluator_names() -> list[str]:
    """The names of the evaluators this exporter generates."""

    return [evaluator_name()]


def managed_builtin_evaluators(case: EvalCase) -> list[str]:
    """Managed built-ins whose required evidence this case actually declares.

    Faithfulness can grade every captured response. Tool selection and
    parameter accuracy require an observable tool trajectory; enabling them for
    a runtime that performs its exact checks in deterministic code would make a
    missing span look like a tool-use result.
    """

    evaluators = list(GROUNDING_BUILTIN_EVALUATORS)
    if case.expected_trajectory:
        trajectory_evaluator = TRAJECTORY_BUILTIN_EVALUATORS.get(case.trajectory_match)
        if trajectory_evaluator is None:
            raise ValueError(f"unsupported trajectory match: {case.trajectory_match!r}")
        evaluators.extend(TOOL_USE_BUILTIN_EVALUATORS)
        evaluators.append(trajectory_evaluator)
    if case.ground_truth:
        evaluators.append(GOAL_SUCCESS_EVALUATOR)
    return evaluators


def run_eval_command(
    case: EvalCase,
    runtime: str = DEFAULT_RUNTIME,
    days: int = 7,
    include_managed_builtins: bool = True,
    *,
    session_id: str | None = None,
    session_id_env: str | None = None,
) -> str:
    """Render one on-demand AgentCore evaluation.

    AgentCore requires ground-truth flags to target exactly one historical
    session. The generated script supplies a case-specific environment variable;
    callers constructing a command directly must pass a concrete session ID.
    """
    if session_id and session_id_env:
        raise ValueError("pass session_id or session_id_env, not both")
    has_ground_truth = bool(case.ground_truth or case.expected_trajectory or case.expected_response)
    if has_ground_truth and not (session_id or session_id_env):
        raise ValueError("ground-truth evaluation requires one explicit session ID")

    evaluators = evaluator_names()
    if include_managed_builtins:
        evaluators = [*evaluators, *managed_builtin_evaluators(case)]

    parts: list[str] = [
        "agentcore",
        "run",
        "eval",
        "--runtime",
        shlex.quote(runtime),
        "--evaluator",
        *[shlex.quote(name) for name in evaluators],
        "--days",
        str(days),
    ]

    if session_id:
        parts += ["--session-id", shlex.quote(session_id)]
    elif session_id_env:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", session_id_env):
            raise ValueError(f"invalid session environment variable: {session_id_env!r}")
        parts += ["--session-id", f'"${{{session_id_env}}}"']

    if case.expected_trajectory:
        parts += ["--expected-trajectory", shlex.quote(",".join(case.expected_trajectory))]

    for statement in case.ground_truth:
        parts += ["--assertion", shlex.quote(statement)]

    if case.expected_response:
        parts += ["--expected-response", shlex.quote(case.expected_response)]

    return " ".join(parts)


def _session_env_name(case: EvalCase, variant: str | None = None) -> str:
    slug = re.sub(r"[^A-Z0-9]+", "_", case.name.upper()).strip("_")
    if variant:
        slug = f"{slug}_{variant.upper()}"
    return f"{slug}_SESSION_ID"


def _held_out_case(case: EvalCase) -> EvalCase:
    if case.held_out is None:
        raise ValueError(f"case {case.name!r} has no held-out specification")
    return replace(
        case,
        name=f"{case.name}-held-out",
        prompt=case.held_out.prompt,
        expected_trajectory=list(case.held_out.expected_trajectory),
        ground_truth=list(case.held_out.ground_truth),
        expected_response=case.held_out.expected_response,
        trajectory_match=case.held_out.trajectory_match,
        held_out=None,
    )


def managed_session_count(cases: list[EvalCase]) -> int:
    """How many base plus held-out sessions the generated script evaluates."""

    return sum(1 + int(case.held_out is not None) for case in cases)


def run_eval_script(cases: list[EvalCase], runtime: str = DEFAULT_RUNTIME, days: int = 7) -> str:
    """A runnable shell script: base plus declared held-out sessions per event.

    Run it after the Strands specialist is deployed to AgentCore Runtime.
    ``set -e`` stops on command failure; promotion logic must still read the
    evaluator labels and apply the five gates conjunctively.
    """
    lines = [
        "#!/usr/bin/env bash",
        "# Generated by `python -m aurora_pg_evals export-agentcore`.",
        "#",
        "# Outer eval loop: grade deployed Strands traces with one domain answer",
        "# judge plus the AgentCore built-ins each case has evidence to support.",
        "# AgentCore trajectory matching grades declared tool sequences. Exact",
        "# semantic identity, Aurora safety, and held-out replay remain custom",
        "# deterministic gates until code-based evaluators are deployed.",
        "#",
        "# Before running: merge agentcore-evaluators.fragment.json into an",
        "# existing project's agentcore/agentcore.json, validate and deploy that",
        "# project, invoke each event's base and held-out prompts, then set",
        "# the session IDs below. These commands produce evaluation evidence;",
        "# release automation must still consume every gate result conjunctively.",
        "# Requires AgentCore CLI 0.27+ and a deployed runtime. See",
        "# https://github.com/aws/agentcore-cli/blob/main/docs/evals.md",
        "set -euo pipefail",
        "",
    ]
    for case in cases:
        variants = [("base", case)]
        if case.held_out is not None:
            variants.append(("held_out", _held_out_case(case)))
        for variant, variant_case in variants:
            session_env = _session_env_name(case, variant if case.held_out else None)
            variant_label = "Variant A" if variant == "base" else "Variant B · held-out"
            lines.append(f"# {variant_case.name}  (scenario: {case.scenario}; {variant_label})")
            lines.append(f"# Prompt: {' '.join(variant_case.prompt.split())}")
            lines.append(
                f': "${{{session_env}:?Set {session_env} to the captured AgentCore session ID '
                f'for {variant_case.name}}}"'
            )
            lines.append(
                run_eval_command(
                    variant_case,
                    runtime=runtime,
                    days=days,
                    session_id_env=session_env,
                )
            )
            lines.append("")
    return "\n".join(lines)
