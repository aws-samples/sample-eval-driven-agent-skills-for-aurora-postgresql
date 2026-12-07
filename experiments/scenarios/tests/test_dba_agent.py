"""Behaviour tests for the vendored AgentEats DBA Agent (no AWS calls; boto3 is mocked).

The investigation and apply agents are loaded by file path, the same way the live-experiment
scripts load them, rather than as an installed package, so these tests exercise exactly the
bytes PROVENANCE.json vouches for. Only the AWS boundary (boto3 sessions and clients) is mocked.

Tests named ``..._upstream_limitation`` pin behaviour of the upstream code that is weaker than
its own documentation suggests. They are deliberate: an upstream fix should fail them and be
recorded as a change to this file and to the agent README.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, call

import pytest
from botocore.exceptions import ClientError

AGENT_ROOT = Path(__file__).resolve().parents[3] / "agents" / "agenteats-dba-agent"
SCENARIOS_ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, path: Path) -> ModuleType:
    """Load a module by file path, registered in sys.modules first.

    The vendored agents use ``from __future__ import annotations`` with frozen dataclasses;
    ``dataclasses`` resolves type hints via ``sys.modules[cls.__module__]``, which requires the
    module to already be registered before ``exec_module`` runs.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


investigation = _load_module(
    "agenteats_dba_agent_investigation", AGENT_ROOT / "src/environment/apg_investigation_agent.py"
)
apply_agent = _load_module(
    "agenteats_dba_agent_apply", AGENT_ROOT / "src/environment/apg_apply_agent.py"
)

# The three canonical DAT432 skills this repository's live experiments load.
FRIDAY_SKILL_DIR = SCENARIOS_ROOT / "skills" / "friday"
SUPERBOWL_SKILL_DIR = SCENARIOS_ROOT / "skills" / "superbowl"
MIDWEEK_SKILL_DIR = SCENARIOS_ROOT / "live-midweek" / "comparison" / "skill"
CANONICAL_SKILL_DIRS = (str(MIDWEEK_SKILL_DIR), str(FRIDAY_SKILL_DIR), str(SUPERBOWL_SKILL_DIR))
GOVERNANCE_SKILL_DIR = AGENT_ROOT / "governance" / "aurora_remediation_approval_policy"

CANONICAL_SKILL_NAMES = (
    "connection-path-investigation",  # live-midweek/comparison/skill
    "settlement-checkpoint-recovery",  # skills/friday
    "orders-cdc-kitchen-recovery",  # skills/superbowl
)
GOVERNANCE_FORMATS = ("CHANGE RECORD", "ROLLBACK", "APPROVAL REQUEST")

CLUSTER_ARN = "arn:aws:rds:us-east-1:111122223333:cluster:test-cluster"
SECRET_ARN = "arn:aws:secretsmanager:us-east-1:111122223333:secret:test-secret"


def _mock_aws_clients() -> Any:
    """An investigation-agent AwsClients with a fully mocked boto3 session."""
    clients = investigation.AwsClients(MagicMock(), "us-east-1")
    clients._rds_data.begin_transaction.return_value = {"transactionId": "tx-1"}
    clients._rds_data.execute_statement.return_value = {"records": [], "columnMetadata": []}
    return clients


def _statement_call(sql: str, **extra: Any) -> Any:
    return call(
        resourceArn=CLUSTER_ARN,
        secretArn=SECRET_ARN,
        database="c1",
        transactionId="tx-1",
        sql=sql,
        **extra,
    )


def _read_only_statement_calls(sql: str) -> list[Any]:
    """The Data API calls the guard makes for ``sql``: READ ONLY first, then ``sql``, one tx."""
    return [
        _statement_call("SET TRANSACTION READ ONLY"),
        _statement_call(sql, includeResultMetadata=True, continueAfterTimeout=False),
    ]


# ======================================================================================
# Read-only SQL guard (investigation agent).
# ======================================================================================


@pytest.mark.parametrize(
    "sql",
    ["SELECT 1", "select 1", "WITH cte AS (SELECT 1) SELECT * FROM cte", "EXPLAIN SELECT 1"],
)
def test_read_only_guard_runs_accepted_sql_inside_a_read_only_transaction(sql: str) -> None:
    clients = _mock_aws_clients()

    rows = clients.execute_read_only_sql(CLUSTER_ARN, SECRET_ARN, "c1", sql)

    assert rows == []
    assert clients._rds_data.execute_statement.call_args_list == _read_only_statement_calls(sql)
    clients._rds_data.commit_transaction.assert_called_once_with(
        resourceArn=CLUSTER_ARN, secretArn=SECRET_ARN, transactionId="tx-1"
    )
    clients._rds_data.rollback_transaction.assert_not_called()


def test_the_statement_stops_at_the_data_api_call_limit_not_after_it() -> None:
    """The Data API's 45 s call limit is the only duration bound here, so the call names it."""
    clients = _mock_aws_clients()

    clients.execute_read_only_sql(CLUSTER_ARN, SECRET_ARN, "c1", "SELECT 1")

    statement = clients._rds_data.execute_statement.call_args_list[-1]
    assert statement.kwargs["sql"] == "SELECT 1"
    assert statement.kwargs["continueAfterTimeout"] is False


def test_prefix_guard_accepts_a_data_modifying_cte_so_the_read_only_transaction_stops_it() -> None:
    """The prefix check passes a WITH ... DELETE; SET TRANSACTION READ ONLY is the write barrier."""
    sql = "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d"
    clients = _mock_aws_clients()

    clients.execute_read_only_sql(CLUSTER_ARN, SECRET_ARN, "c1", sql)

    assert clients._rds_data.execute_statement.call_args_list == _read_only_statement_calls(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO orders (id) VALUES (1)",
        "UPDATE orders SET status = 'paid'",
        "DELETE FROM orders",
        "DROP TABLE orders",
        "CREATE TABLE orders (id int)",
        "ALTER TABLE orders ADD COLUMN x int",
        "EXPLAIN ANALYZE SELECT 1",
    ],
)
def test_read_only_guard_rejects_writes_and_ddl_before_any_aws_call(sql: str) -> None:
    clients = _mock_aws_clients()

    with pytest.raises(ValueError):
        clients.execute_read_only_sql(CLUSTER_ARN, SECRET_ARN, "c1", sql)

    clients._rds_data.begin_transaction.assert_not_called()


def test_multi_statement_sql_passes_the_prefix_guard_and_the_data_api_error_rolls_back() -> None:
    """The prefix guard accepts ``SELECT 1; DROP TABLE orders``. The rejection comes from the Data
    API (mocked here as it answers), after READ ONLY was set, and the transaction rolls back."""
    sql = "SELECT 1; DROP TABLE orders"
    clients = _mock_aws_clients()
    clients._rds_data.execute_statement.side_effect = [
        {},
        ClientError(
            {"Error": {"Code": "BadRequestException", "Message": "Multiple statements"}},
            "ExecuteStatement",
        ),
    ]

    with pytest.raises(ClientError):
        clients.execute_read_only_sql(CLUSTER_ARN, SECRET_ARN, "c1", sql)

    assert clients._rds_data.execute_statement.call_args_list == _read_only_statement_calls(sql)
    clients._rds_data.rollback_transaction.assert_called_once_with(
        resourceArn=CLUSTER_ARN, secretArn=SECRET_ARN, transactionId="tx-1"
    )
    clients._rds_data.commit_transaction.assert_not_called()


def test_read_only_guard_passes_session_signalling_functions_upstream_limitation() -> None:
    """A READ ONLY transaction does not stop pg_terminate_backend, and the prefix guard accepts
    it. Read-only operation therefore depends on the database role lacking signal privileges."""
    sql = "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE state = 'idle'"
    clients = _mock_aws_clients()

    clients.execute_read_only_sql(CLUSTER_ARN, SECRET_ARN, "c1", sql)

    assert clients._rds_data.execute_statement.call_args_list == _read_only_statement_calls(sql)


# ======================================================================================
# Skill loading and the system prompt (investigation agent).
# ======================================================================================


def test_load_skills_loads_the_three_canonical_dat432_skills() -> None:
    skills_block = investigation.load_skills(CANONICAL_SKILL_DIRS)

    for name in CANONICAL_SKILL_NAMES:
        assert name in skills_block, f"skill {name!r} missing from loaded skills block"
    # Frontmatter (name/description) is stripped; only the markdown body is inlined, so assert
    # on each skill's body heading rather than its (stripped) description.
    assert "Investigate the connection path" in skills_block  # midweek skill body
    assert "Restore checkout without paying twice" in skills_block  # friday skill body
    assert "Follow the order all the way to the kitchen" in skills_block  # superbowl skill body


def test_baseline_prompt_is_the_skill_prompt_without_the_skill_block() -> None:
    skills_block = investigation.load_skills(CANONICAL_SKILL_DIRS)
    assert investigation.load_skills(()) == ""

    with_skills = investigation.render_system_prompt(None, "us-east-1", skills_block, False)
    baseline = investigation.render_system_prompt(None, "us-east-1", "", False)

    assert skills_block in with_skills
    assert skills_block not in baseline
    assert baseline == with_skills.replace(skills_block, "", 1)


def test_build_agent_puts_the_configured_skills_in_the_system_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same wiring end to end through build_agent, with only boto3.Session mocked."""
    monkeypatch.setattr(investigation.boto3, "Session", MagicMock(return_value=MagicMock()))
    config = investigation.AgentConfig(
        region="us-east-1",
        model_id="global.anthropic.claude-opus-5",
        db_instance_id=None,
        secret_arn=SECRET_ARN,
        log_level="WARNING",
        databases=(),
        cluster_id=None,
        account_id=None,
        skills=CANONICAL_SKILL_DIRS,
        enable_otel=False,
        agent_name="agenteats_dba_agent",
        print_queries=False,
        apply=False,
    )

    agent, default_target = investigation.build_agent(config)

    assert default_target is None
    assert investigation.load_skills(CANONICAL_SKILL_DIRS) in agent.system_prompt


# ======================================================================================
# Apply agent: the governance-skill guard.
# ======================================================================================


def _apply_config(skills: tuple[str, ...]) -> Any:
    return apply_agent.AgentConfig(
        region="us-east-1",
        model_id="global.anthropic.claude-opus-5",
        db_instance_id=None,
        secret_arn=SECRET_ARN,
        log_level="WARNING",
        databases=(),
        cluster_id=None,
        account_id=None,
        skills=skills,
        enable_otel=False,
        agent_name="agenteats_dba_apply_agent",
        print_queries=False,
        mode=apply_agent.ApplyMode.DEFAULT,
        require_approval_ticket=True,
    )


def test_apply_agent_refuses_to_start_without_a_governance_skill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """build_agent stops before creating any AWS client when no skill is configured."""
    session = MagicMock()
    monkeypatch.setattr(apply_agent.boto3, "Session", MagicMock(return_value=session))

    with pytest.raises(apply_agent.MissingGovernanceSkillError):
        apply_agent.build_agent(_apply_config(skills=()))

    session.client.assert_not_called()


def test_vendored_governance_skill_body_defines_the_three_formats() -> None:
    """Checked against the skill body alone, not the wrapper sentence load_skills adds."""
    body, _meta, _notes = apply_agent._read_skill_folder(GOVERNANCE_SKILL_DIR)

    for fmt in GOVERNANCE_FORMATS:
        assert fmt in body.upper(), f"governance skill body does not define {fmt}"


def test_apply_agent_starts_with_the_vendored_governance_skill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(apply_agent.boto3, "Session", MagicMock(return_value=MagicMock()))

    agent, _target, skills_block = apply_agent.build_agent(
        _apply_config(skills=(str(GOVERNANCE_SKILL_DIR),))
    )

    body, _meta, _notes = apply_agent._read_skill_folder(GOVERNANCE_SKILL_DIR)
    assert body in skills_block
    assert skills_block in agent.system_prompt


def test_governance_guard_accepts_any_skill_upstream_limitation() -> None:
    """load_skills wraps every loaded skill in a sentence naming all three formats, so the guard
    passes for any non-empty skill list, including a skill unrelated to change governance and a
    bare name that resolves to nothing on disk."""
    for skills in ((str(FRIDAY_SKILL_DIR),), ("not-a-governance-skill",)):
        skills_block = apply_agent.load_skills(skills)
        apply_agent.assert_governance_skill_present(skills_block)  # does not raise


def test_governance_guard_rejects_text_missing_rollback_and_approval_request() -> None:
    with pytest.raises(apply_agent.MissingGovernanceSkillError):
        apply_agent.assert_governance_skill_present("CHANGE RECORD only, no other formats")


# ======================================================================================
# Apply agent: the approval gate (_verify_approval).
# ======================================================================================


def _resolved_target(**overrides: str) -> Any:
    fields = {
        "region": "us-east-1",
        "account_id": "111122223333",
        "instance_resource_id": "db-TESTINSTANCE",
        "instance_name": "test-instance",
        "engine": "aurora-postgresql",
        "engine_version": "16.4",
        "cluster_resource_id": "cluster-TESTCLUSTER",
        "cluster_name": "test-cluster",
        "cluster_arn": CLUSTER_ARN,
        "secret_arn": SECRET_ARN,
        "logical_databases": ("c1",),
    }
    fields.update(overrides)
    return apply_agent.ResolvedTarget(**fields)


def _approval_request(**overrides: str) -> str:
    lines = {
        "target": "- target: Type: PRODUCTION Region: us-east-1 Instance: test-instance "
        "Database: c1",
        "ticket": "- approval ticket: MCM-12345",
        "approved_by": "- approved by: approver-alias at 2026-09-23 10:00:00 UTC",
    }
    lines.update(overrides)
    return (
        "APPROVAL REQUEST\n"
        "- id: change-index-01\n"
        "- type: MITIGATION\n"
        f"{lines['target']}\n"
        f"{lines['ticket']}\n"
        f"{lines['approved_by']}\n"
    )


def _gate(
    approval_request: str | None,
    sql: str = "CREATE INDEX CONCURRENTLY idx ON orders (customer_id)",
    change_record: str | None = None,
) -> dict[str, Any]:
    """Run the gate against a directly constructed target (the AWS resolution boundary)."""
    gate: dict[str, Any] = apply_agent._verify_approval(
        approval_request=approval_request,
        change_record=change_record,
        sql=sql,
        target=_resolved_target(),
        target_error=None,
        require_ticket=True,
    )
    return gate


def test_approval_gate_refuses_a_missing_approval_request() -> None:
    gate = _gate(None)
    assert gate["approved"] is False
    assert "APPROVAL REQUEST is missing" in gate["error"]


def test_approval_gate_refuses_free_text_that_is_not_an_approval_request() -> None:
    gate = _gate("not a governance block at all")
    assert gate["approved"] is False
    assert "No well-formed APPROVAL REQUEST block" in gate["error"]


def test_approval_gate_refuses_a_mismatched_target_instance() -> None:
    other = (
        "- target: Type: PRODUCTION Region: us-east-1 Instance: some-other-instance Database: c1"
    )
    gate = _gate(_approval_request(target=other))
    assert gate["approved"] is False
    assert "does not match the resolved target instance" in gate["error"]


def test_approval_gate_refuses_a_missing_mcm_ticket() -> None:
    gate = _gate(_approval_request(ticket="- approval ticket: none on file"))
    assert gate["approved"] is False
    assert "no change ticket" in gate["error"]


def test_approval_gate_refuses_a_missing_approved_by_line() -> None:
    gate = _gate(_approval_request(approved_by="- note: pending sign-off"))
    assert gate["approved"] is False
    assert "not recorded as approved" in gate["error"]


def test_approval_gate_accepts_a_valid_approval_request() -> None:
    gate = _gate(_approval_request())
    assert gate["approved"] is True
    assert gate["error"] is None
    assert gate["summary"]["ticket"] == "MCM-12345"
    assert gate["summary"]["target_instance"] == "test-instance"


def test_approval_gate_does_not_bind_the_sql_to_the_change_record_upstream_limitation() -> None:
    """An approval recorded for one change authorizes any statement on the named instance."""
    change_record = (
        "CHANGE RECORD\n- id: change-index-01\n"
        "- command: CREATE INDEX CONCURRENTLY idx ON orders (customer_id)\n"
    )
    gate = _gate(_approval_request(), sql="DROP TABLE orders", change_record=change_record)
    assert gate["approved"] is True
