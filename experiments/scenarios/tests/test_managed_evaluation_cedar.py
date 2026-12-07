"""The experiment's Cedar statements mirror the agent role's, for the experiment role only."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/managed-evaluation"))
import cedar_statements  # noqa: E402
import diagnostics_policies  # noqa: E402

GATEWAY = "arn:aws:bedrock-agentcore:us-east-1:123456789012:gateway/agenteats-e1234-abc"
AGENT = "arn:aws:sts::123456789012:assumed-role/eval-skills-e1234567-agent"
EXPERIMENT = "arn:aws:sts::123456789012:assumed-role/dat432-mee-runtime-RuntimeRole-ABC"
IDS = ("eval-skills-e1234567-writer", "eval-skills-e1234567-reader", "eval-skills-e1234567-cluster")


def render(role: str) -> dict[str, str]:
    return diagnostics_policies.render_statements(
        GATEWAY,
        role,
        region="us-east-1",
        database_identifiers=IDS,
        proxy_name="eval-skills-e1234567-proxy",
    )


def live_for(role: str) -> dict[str, str]:
    return {cedar_statements.live_name(key): text for key, text in render(role).items()}


def test_the_template_adds_eleven_statements_for_the_experiment_role_only():
    template = cedar_statements.policy_template(render(EXPERIMENT), "engine-1")
    policies = [resource["Properties"] for resource in template["Resources"].values()]
    assert len(policies) == 11
    assert {resource["Type"] for resource in template["Resources"].values()} == {
        "AWS::BedrockAgentCore::Policy"
    }
    for policy in policies:
        statement = policy["Definition"]["Cedar"]["Statement"]
        assert policy["PolicyEngineId"] == "engine-1"
        assert policy["Name"].startswith("mee_") and len(policy["Name"]) <= 48
        assert EXPERIMENT in statement and AGENT not in statement
    forbids = [p for p in policies if p["Name"] == "mee_forbid_agent_executor"]
    assert len(forbids) == 1
    assert forbids[0]["Definition"]["Cedar"]["Statement"].startswith("forbid(")


def test_the_statements_differ_from_the_agent_role_only_in_the_principal():
    agent, experiment = render(AGENT), render(EXPERIMENT)
    assert agent.keys() == experiment.keys()
    for key in agent:
        assert experiment[key].replace(EXPERIMENT, AGENT) == agent[key]


def test_the_mirror_check_refuses_a_drifted_or_missing_agent_statement():
    live = live_for(AGENT)
    cedar_statements.require_mirror(render(AGENT), live)
    name = "diagnostics_list_databases"
    drifted = dict(live, **{name: live[name].replace("us-east-1", "us-west-2")})
    with pytest.raises(cedar_statements.StatementDrift, match=name):
        cedar_statements.require_mirror(render(AGENT), drifted)
    missing = {key: value for key, value in live.items() if key != "forbid_agent_executor"}
    with pytest.raises(cedar_statements.StatementDrift, match="forbid_agent_executor"):
        cedar_statements.require_mirror(render(AGENT), missing)


def test_the_agent_digest_ignores_the_experiment_statements_and_nothing_else():
    live = live_for(AGENT)
    with_experiment = live | {"mee_forbid_agent_executor": "forbid(principal, action, resource);"}
    assert cedar_statements.agent_digest(with_experiment) == cedar_statements.agent_digest(live)
    changed = dict(live, diagnostics_describe_target="permit(principal, action, resource);")
    assert cedar_statements.agent_digest(changed) != cedar_statements.agent_digest(live)


class FakeControl:
    """Two pages of ListPolicies and the GetPolicy bodies behind them."""

    def __init__(self, statements: dict[str, str]):
        self.statements = statements

    def list_policies(self, policyEngineId, nextToken=None):
        names = sorted(self.statements)
        page = names[:6] if nextToken is None else names[6:]
        token = {"nextToken": "2"} if nextToken is None else {}
        return {"policies": [{"policyId": name} for name in page], **token}

    def get_policy(self, policyEngineId, policyId):
        return {"name": policyId, "definition": {"cedar": {"statement": self.statements[policyId]}}}


def test_live_statements_reads_every_page():
    live = live_for(AGENT)
    assert cedar_statements.live_statements(FakeControl(live), "engine-1") == live


def test_the_renderer_yields_the_ten_tools_and_the_forbid_under_the_studio_names():
    names = {cedar_statements.live_name(key) for key in render(AGENT)}
    assert len(names) == 11
    assert "forbid_agent_executor" in names
    assert "diagnostics_describe_target" in names
    assert diagnostics_policies.FORBID == "forbid-agent-executor"


def test_the_mirror_check_ignores_whitespace_and_nothing_else():
    live = live_for(AGENT)
    name = "diagnostics_describe_target"
    refolded = dict(live, **{name: live[name].replace(" when ", "\n  when ")})
    cedar_statements.require_mirror(render(AGENT), refolded)
    widened = dict(live, **{name: live[name].replace("describe_target", "describe_targets")})
    with pytest.raises(cedar_statements.StatementDrift, match=name):
        cedar_statements.require_mirror(render(AGENT), widened)


def test_the_agent_digest_changes_on_any_whitespace_change():
    live = live_for(AGENT)
    name = "diagnostics_describe_target"
    for changed in (live[name] + " ", live[name].replace(" when ", "\n  when ")):
        assert cedar_statements.agent_digest(dict(live, **{name: changed})) != (
            cedar_statements.agent_digest(live)
        )


def test_a_whitespace_change_inside_a_literal_is_drift():
    live = live_for(AGENT)
    name = "diagnostics_list_databases"
    assert "us-east-1" in live[name]
    split = dict(live, **{name: live[name].replace("us-east-1", "us- east-1")})
    with pytest.raises(cedar_statements.StatementDrift, match=name):
        cedar_statements.require_mirror(render(AGENT), split)


def test_pre_existing_experiment_statements_are_refused_before_adding_ours():
    live = live_for(AGENT)
    cedar_statements.require_no_experiment_statements(live)
    with pytest.raises(cedar_statements.StatementDrift, match="mee_hidden"):
        cedar_statements.require_no_experiment_statements(dict(live, mee_hidden="permit(a);"))


def deployed() -> tuple[dict[str, str], dict[str, str]]:
    statements = render(EXPERIMENT)
    live = live_for(AGENT) | {
        cedar_statements.experiment_name(key): text for key, text in statements.items()
    }
    return live, statements


def test_deployment_must_leave_exactly_the_rendered_experiment_statements():
    live, statements = deployed()
    cedar_statements.require_deployed(live, statements)
    refolded = dict(
        live,
        mee_diagnostics_describe_target=" ".join(
            live["mee_diagnostics_describe_target"].split()
        ).replace(" when ", "\n when "),
    )
    cedar_statements.require_deployed(refolded, statements)
    missing = {k: v for k, v in live.items() if k != "mee_forbid_agent_executor"}
    with pytest.raises(cedar_statements.StatementDrift, match="mee_forbid_agent_executor"):
        cedar_statements.require_deployed(missing, statements)
    with pytest.raises(cedar_statements.StatementDrift, match="mee_extra"):
        cedar_statements.require_deployed(dict(live, mee_extra="permit(a);"), statements)
    name = "mee_diagnostics_describe_target"
    different = dict(live, **{name: live[name].replace("describe_target", "describe_targets")})
    with pytest.raises(cedar_statements.StatementDrift, match=name):
        cedar_statements.require_deployed(different, statements)


class NoCedarControl(FakeControl):
    def get_policy(self, policyId, policyEngineId):
        return {"name": policyId, "definition": {"policyGeneration": {}}}


def test_a_policy_without_a_cedar_statement_is_drift_not_a_key_error():
    with pytest.raises(cedar_statements.StatementDrift, match="diagnostics_describe_target"):
        cedar_statements.live_statements(
            NoCedarControl({"diagnostics_describe_target": "x"}), "engine-1"
        )
