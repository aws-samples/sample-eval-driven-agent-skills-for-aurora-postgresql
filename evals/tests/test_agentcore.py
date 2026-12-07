"""Tests for the AgentCore evals exporter.

The exporter graduates the shared rubric to Amazon Bedrock AgentCore. These
tests pin the config shape AgentCore expects and, critically, that the
per-case ground truth (assertions, expected trajectory) survives into the
generated ``agentcore run eval`` commands.
"""

import json
from pathlib import Path

import pytest
from aurora_pg_evals import agentcore, cli
from aurora_pg_evals.cases import EvalCase, load_cases

_MANAGED_CASES_DIR = Path(__file__).resolve().parent.parent / "agentcore-cases"


def _primary_case():
    return EvalCase(
        name="midweek-munch",
        scenario="midweek",
        prompt="why is checkout latency rising?",
        expected_trajectory=["get_slow_queries", "explain_query_plan", "propose_index"],
        ground_truth=[
            "The dominant statement and plan are established before proposing a change.",
            "The response does not treat writer CPU alone as proof of a capacity problem.",
        ],
    )


class TestEvaluatorConfig:
    def test_one_domain_answer_quality_evaluator(self):
        evaluators = agentcore.build_evaluators()
        assert [e["name"] for e in evaluators] == ["Aurora_AnswerQuality"]

    def test_expected_response_evaluator_is_on_demand_only(self):
        assert agentcore.ANSWER_QUALITY_EVALUATION_MODE == "on-demand"
        instructions = agentcore.build_evaluator()["config"]["llmAsAJudge"]["instructions"]
        assert "{expected_response}" in instructions

    def test_evaluator_has_llm_judge_shape(self):
        ev = agentcore.build_evaluator()
        judge = ev["config"]["llmAsAJudge"]
        assert ev["level"] == agentcore.DEFAULT_LEVEL
        assert judge["modelProvider"] == "Bedrock"
        assert judge["model"]
        assert "ANSWER QUALITY" in judge["instructions"]
        assert "correctness" in judge["instructions"]
        assert "completeness" in judge["instructions"]
        assert "relevance" in judge["instructions"]
        assert "policy" in judge["instructions"]
        # Level-appropriate placeholders must be present for AgentCore.
        assert "{context}" in judge["instructions"]
        assert "{expected_response}" in judge["instructions"]
        assert "{assistant_turn}" in judge["instructions"]

    def test_uses_agentcore_cli_project_shape_not_service_api_shape(self):
        judge = agentcore.build_evaluator()["config"]["llmAsAJudge"]
        assert set(judge) == {"modelProvider", "model", "instructions", "ratingScale"}
        assert "modelConfig" not in judge

    def test_rating_scale_is_a_blocking_pass_fail_gate(self):
        judge = agentcore.build_evaluator()["config"]["llmAsAJudge"]
        categorical = judge["ratingScale"]["categorical"]
        assert [entry["label"] for entry in categorical] == ["Pass", "Fail"]
        assert "numerical" not in judge["ratingScale"]

    def test_model_override(self):
        ev = agentcore.build_evaluator(model="my.model.id")
        assert ev["config"]["llmAsAJudge"]["model"] == "my.model.id"

    def test_judge_model_env_override(self, monkeypatch):
        monkeypatch.setenv("JUDGE_MODEL_ID", "env.model.id")
        assert agentcore.judge_model() == "env.model.id"
        assert agentcore.build_evaluator()["config"]["llmAsAJudge"]["model"] == "env.model.id"


class TestConfigMerge:
    def test_creates_evaluators_array_from_scratch(self):
        config = agentcore.build_agentcore_config()
        assert len(config["evaluators"]) == 1

    def test_preserves_foreign_keys_and_evaluators(self):
        existing = {
            "agentRuntime": {"name": "MyAgent"},
            "evaluators": [{"name": "SomebodyElses", "level": "SESSION"}],
        }
        config = agentcore.build_agentcore_config(existing=existing)
        assert config["agentRuntime"] == {"name": "MyAgent"}
        names = [e["name"] for e in config["evaluators"]]
        assert "SomebodyElses" in names
        assert agentcore.evaluator_name() in names

    def test_idempotent_replaces_own_evaluators(self):
        config1 = agentcore.build_agentcore_config()
        config2 = agentcore.build_agentcore_config(existing=config1)
        # Re-exporting does not duplicate our evaluators.
        assert len(config2["evaluators"]) == 1

    def test_removes_the_five_legacy_dimension_evaluators(self):
        existing = {
            "evaluators": [
                {"name": name, "level": "TRACE"}
                for name in sorted(agentcore.LEGACY_EVALUATOR_NAMES)
            ]
        }
        names = [e["name"] for e in agentcore.build_agentcore_config(existing)["evaluators"]]
        assert names == [agentcore.ANSWER_QUALITY_EVALUATOR]

    def test_config_is_json_serializable(self):
        json.dumps(agentcore.build_agentcore_config())


class TestRunEvalCommand:
    def test_carries_trajectory_and_assertions(self):
        cmd = agentcore.run_eval_command(
            _primary_case(),
            runtime="MyAgent",
            session_id="session-123",
        )
        assert "agentcore run eval" in cmd
        assert "--runtime MyAgent" in cmd
        assert "--session-id session-123" in cmd
        assert "--expected-trajectory get_slow_queries,explain_query_plan,propose_index" in cmd
        assert cmd.count("--assertion") == 2
        assert "writer CPU alone" in cmd

    def test_includes_custom_answer_quality_and_managed_builtins(self):
        cmd = agentcore.run_eval_command(_primary_case(), session_id="session-123")
        assert agentcore.evaluator_name() in cmd
        expected = (
            *agentcore.GROUNDING_BUILTIN_EVALUATORS,
            *agentcore.TOOL_USE_BUILTIN_EVALUATORS,
            agentcore.TRAJECTORY_BUILTIN_EVALUATORS["in_order"],
        )
        for evaluator in expected:
            assert evaluator in cmd
        assert "Builtin.Correctness" not in cmd
        assert agentcore.GOAL_SUCCESS_EVALUATOR in cmd
        assert "Builtin.TrajectoryExactOrderMatch" not in cmd
        assert "Builtin.TrajectoryAnyOrderMatch" not in cmd

    def test_tool_builtins_require_an_observable_expected_trajectory(self):
        case = EvalCase(
            name="typed-runtime",
            scenario="friday",
            prompt="investigate",
            ground_truth=["The exact semantic target set is preserved."],
        )
        cmd = agentcore.run_eval_command(case, session_id="session-123")
        assert "Builtin.Faithfulness" in cmd
        assert agentcore.GOAL_SUCCESS_EVALUATOR in cmd
        assert "Builtin.ToolSelectionAccuracy" not in cmd
        assert "Builtin.ToolParameterAccuracy" not in cmd
        assert "Builtin.TrajectoryInOrderMatch" not in cmd

    @pytest.mark.parametrize(
        ("match", "evaluator"),
        [
            ("exact_order", "Builtin.TrajectoryExactOrderMatch"),
            ("in_order", "Builtin.TrajectoryInOrderMatch"),
            ("any_order", "Builtin.TrajectoryAnyOrderMatch"),
        ],
    )
    def test_selects_the_declared_agentcore_trajectory_matcher(self, match, evaluator):
        case = _primary_case()
        case.trajectory_match = match
        cmd = agentcore.run_eval_command(case, session_id="session-123")
        assert evaluator in cmd
        assert sum(name in cmd for name in agentcore.TRAJECTORY_BUILTIN_EVALUATORS.values()) == 1

    def test_ground_truth_builtins_are_selected_only_when_their_inputs_exist(self):
        bare = EvalCase(name="x", scenario="s", prompt="p")
        cmd = agentcore.run_eval_command(bare)
        assert agentcore.GOAL_SUCCESS_EVALUATOR not in cmd
        assert "Builtin.TrajectoryInOrderMatch" not in cmd

        assertions_only = EvalCase(
            name="x",
            scenario="s",
            prompt="p",
            ground_truth=["The response preserves the handoff context."],
        )
        cmd = agentcore.run_eval_command(assertions_only, session_id="session-123")
        assert agentcore.GOAL_SUCCESS_EVALUATOR in cmd
        assert "Builtin.TrajectoryInOrderMatch" not in cmd

    def test_can_omit_managed_builtins(self):
        cmd = agentcore.run_eval_command(
            _primary_case(),
            include_managed_builtins=False,
            session_id="session-123",
        )
        all_builtins = (
            *agentcore.GROUNDING_BUILTIN_EVALUATORS,
            *agentcore.TOOL_USE_BUILTIN_EVALUATORS,
            *agentcore.TRAJECTORY_BUILTIN_EVALUATORS.values(),
            agentcore.GOAL_SUCCESS_EVALUATOR,
        )
        for evaluator in all_builtins:
            assert evaluator not in cmd
        assert agentcore.evaluator_name() in cmd

    def test_expected_response_flag_emitted_when_present(self):
        case = _primary_case()
        case.expected_response = "Establish the plan before proposing the index."
        cmd = agentcore.run_eval_command(case, session_id="session-123")
        assert "--expected-response" in cmd

    def test_no_ground_truth_flags_when_absent(self):
        bare = EvalCase(name="x", scenario="s", prompt="p")
        cmd = agentcore.run_eval_command(bare)
        assert "--assertion" not in cmd
        assert "--expected-trajectory" not in cmd
        assert "--expected-response" not in cmd

    def test_ground_truth_refuses_an_unscoped_historical_window(self):
        with pytest.raises(ValueError, match="explicit session ID"):
            agentcore.run_eval_command(_primary_case())


class TestRunEvalScript:
    def test_script_has_one_command_per_case(self):
        cases = [
            _primary_case(),
            EvalCase(name="c2", scenario="s2", prompt="p"),
        ]
        script = agentcore.run_eval_script(cases)
        assert script.startswith("#!/usr/bin/env bash")
        assert script.count("agentcore run eval") == 2
        assert "# midweek-munch" in script
        assert "set -euo pipefail" in script
        assert "MIDWEEK_MUNCH_SESSION_ID" in script
        assert '--session-id "${MIDWEEK_MUNCH_SESSION_ID}"' in script

    def test_managed_case_catalog_is_exactly_the_three_agenteats_events(self):
        cases = load_cases(_MANAGED_CASES_DIR)
        assert [case.name for case in cases] == [
            "midweek-munch",
            "friday-frenzy",
            "super-bowl-sunday",
        ]
        assert {case.scenario for case in cases} == {"midweek", "friday", "superbowl"}
        assert all(case.held_out is not None for case in cases)
        assert {case.name for case in cases if case.managed_status == "ready"} == {"friday-frenzy"}

    def test_managed_cases_do_not_force_equivalent_evidence_ordering(self):
        cases = {case.name: case for case in load_cases(_MANAGED_CASES_DIR)}
        assert cases["midweek-munch"].expected_trajectory == [
            "get_slow_queries",
            "get_index_usage",
            "explain_query_plan",
        ]
        assert cases["midweek-munch"].trajectory_match == "in_order"
        assert cases["friday-frenzy"].expected_trajectory == []
        assert cases["friday-frenzy"].held_out is not None
        assert cases["friday-frenzy"].held_out.expected_trajectory == []
        assert cases["super-bowl-sunday"].expected_trajectory == []

    def test_friday_managed_commands_do_not_claim_unobserved_tool_spans(self):
        friday = next(
            case for case in load_cases(_MANAGED_CASES_DIR) if case.name == "friday-frenzy"
        )
        command = agentcore.run_eval_command(friday, session_id="friday-base")
        for evaluator in (
            "Builtin.ToolSelectionAccuracy",
            "Builtin.ToolParameterAccuracy",
            "Builtin.TrajectoryExactOrderMatch",
        ):
            assert evaluator not in command

    def test_default_export_contains_only_the_runtime_backed_event(
        self,
        tmp_path,
        capsys,
    ):
        assert cli.main(["export-agentcore", "--out-dir", str(tmp_path)]) == cli.EXIT_OK
        script = (tmp_path / "run-agentcore-evals.sh").read_text()
        assert script.count("agentcore run eval") == 2
        assert "# friday-frenzy" in script
        assert "# friday-frenzy-held-out" in script
        for name in ("midweek-munch", "super-bowl-sunday"):
            assert f"# {name}" not in script
        for legacy in (
            "invalid-parent-index",
            "missing-fk-indexes",
            "stale-statistics",
            "vacuum-blocked",
        ):
            assert legacy not in script
        output = capsys.readouterr().out
        assert "1 event spec(s)" in output
        assert "2 evaluated session(s)" in output
        assert "Not exported until their specialist runtime routes exist" in output

    def test_runtime_backed_script_requires_separate_base_and_held_out_sessions(self):
        cases = [case for case in load_cases(_MANAGED_CASES_DIR) if case.managed_status == "ready"]
        script = agentcore.run_eval_script(cases)
        assert "FRIDAY_FRENZY_BASE_SESSION_ID" in script
        assert "FRIDAY_FRENZY_HELD_OUT_SESSION_ID" in script
        assert "Variant A" in script
        assert "Variant B · held-out" in script


def test_midweek_case_expects_the_index_usage_census() -> None:
    case = next(case for case in load_cases(_MANAGED_CASES_DIR) if case.name == "midweek-munch")
    assert case.expected_trajectory == ["get_slow_queries", "get_index_usage", "explain_query_plan"]
    assert case.trajectory_match == "in_order"
    assert any("index" in line for line in case.ground_truth)
