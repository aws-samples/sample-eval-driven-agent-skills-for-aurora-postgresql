"""CLI for managed AgentCore export and the Bedrock Answer Quality probe."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from aurora_pg_evals import agentcore
from aurora_pg_evals.cases import load_cases
from aurora_pg_evals.models import AgentResponse

EXIT_OK = 0
EXIT_UNUSABLE = 2

_HERE = Path(__file__).resolve().parent.parent
_AGENTCORE_CASES_DIR = _HERE / "agentcore-cases"


def _make_judge():
    from aurora_pg_evals.judge import BedrockAnswerQualityJudge

    return BedrockAnswerQualityJudge()


def _cmd_probe_judge() -> int:
    try:
        judge = _make_judge()
        result = judge.score(
            "Assess whether this short operational response is judgeable.",
            AgentResponse(
                answer=(
                    "No database diagnosis or operation is asserted. This request only "
                    "checks the Answer Quality judge transport."
                )
            ),
            "State that no database claim or operation is being made.",
            [
                "The response makes no database diagnosis.",
                "The response executes no operation.",
            ],
        )
    except Exception as exc:
        print(f"Judge probe failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_UNUSABLE
    print(
        json.dumps(
            {
                "model": getattr(judge, "model_id", "unknown"),
                "answer_quality": result.as_dict(),
            },
            sort_keys=True,
        )
    )
    return EXIT_OK


def _cmd_export_agentcore(args) -> int:
    catalog = load_cases(Path(args.cases_dir))
    cases = [case for case in catalog if case.managed_status == "ready"]
    planned = [case.name for case in catalog if case.managed_status == "planned"]
    if not cases:
        print("No runtime-backed managed eval cases are ready to export.")
        if planned:
            print("Planned contracts: " + ", ".join(planned))
        return EXIT_UNUSABLE

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    config_path = out_dir / "agentcore-evaluators.fragment.json"
    config_path.write_text(
        json.dumps(agentcore.build_agentcore_config(model=args.model), indent=2) + "\n"
    )
    script_path = out_dir / "run-agentcore-evals.sh"
    script_path.write_text(agentcore.run_eval_script(cases, runtime=args.runtime))

    builtins = sorted(
        {item for case in cases for item in agentcore.managed_builtin_evaluators(case)}
    )
    print(f"Wrote evaluator configuration to {config_path}")
    print(f"  custom evaluator: {', '.join(agentcore.evaluator_names())}")
    print(f"  managed built-ins: {', '.join(builtins)}")
    print(f"  judge model: {agentcore.judge_model()}")
    print(
        f"Wrote run-eval script for {len(cases)} event spec(s), "
        f"{agentcore.managed_session_count(cases)} evaluated session(s) to {script_path}"
    )
    if planned:
        print("Not exported until their specialist runtime routes exist: " + ", ".join(planned))
    return EXIT_OK


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="aurora_pg_evals")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("probe-judge", help="probe the Bedrock Answer Quality judge")
    export = sub.add_parser(
        "export-agentcore",
        help="write the AgentCore evaluator fragment and scoped run script",
    )
    export.add_argument("--cases-dir", default=str(_AGENTCORE_CASES_DIR))
    export.add_argument("--out-dir", default=str(_HERE))
    export.add_argument("--model", default=None)
    export.add_argument("--runtime", default=agentcore.DEFAULT_RUNTIME)
    args = parser.parse_args(argv)
    if args.command == "probe-judge":
        return _cmd_probe_judge()
    if args.command == "export-agentcore":
        return _cmd_export_agentcore(args)
    return EXIT_UNUSABLE


if __name__ == "__main__":
    sys.exit(main())
