"""The deploy script checks every target before it changes anything."""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/managed-evaluation"))
import guards  # noqa: E402

import deploy  # noqa: E402

ACCOUNT = "123456789012"
VALUES = {
    "EXPECTED_AWS_ACCOUNT_ID": ACCOUNT,
    "PROTECTED_RUNTIME_ID": "ae_e1234-abc",
    "MEE_GATEWAY_ARN": f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:gateway/agenteats-e1234",
    "MEE_GATEWAY_URL": "https://agenteats-e1234.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp",
    "MEE_POLICY_ENGINE_ID": "engine-1",
    "MEE_CLUSTER_ARN": f"arn:aws:rds:us-east-1:{ACCOUNT}:cluster:eval-skills-e1234-cluster",
    "MEE_WRITER_INSTANCE_ID": "eval-skills-e1234-writer",
    "MEE_READER_SECRET_ARN": f"arn:aws:secretsmanager:us-east-1:{ACCOUNT}:secret:reader-abc",
    "MEE_DATABASE_NAME": "workshop",
    "MEE_DATABASE_IDENTIFIERS": "eval-skills-e1234-writer,eval-skills-e1234-reader,eval-skills-e1234-cluster",
    "MEE_PROXY_NAME": "eval-skills-e1234-proxy",
    "MEE_AGENT_ROLE_NAME": "eval-skills-e1234-agent",
    "MEE_MAINTAINER_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/Admin",
    "MEE_SOURCE_REVISION": "a" * 40,
    "MEE_HOST_INSTANCE_ID": "i-0123456789abcdef0",
}
IMAGE = f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/dat432-mee-runtime/dba-agent@sha256:{'b' * 64}"
ROLE = "dat432-mee-runtime-RuntimeRole-ABC"
SERVICE = "agenteats_mee.DEFAULT"
RUNTIME_ARN = f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:runtime/agenteats_mee-abc"
RUNTIME_LOG_GROUP = "/aws/bedrock-agentcore/runtimes/agenteats_mee-abc123-DEFAULT"
MAINTAINER_SESSION = f"arn:aws:sts::{ACCOUNT}:assumed-role/Admin/maintainer"


def test_every_setting_is_required(monkeypatch):
    for name, value in VALUES.items():
        monkeypatch.setenv(name, value)
    assert deploy.settings() == VALUES
    monkeypatch.delenv("MEE_PROXY_NAME")
    with pytest.raises(SystemExit, match="MEE_PROXY_NAME"):
        deploy.settings()


def test_the_runtime_parameters_name_only_the_rehearsal_targets_and_the_experiment():
    now = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    parameters = deploy.runtime_parameters(VALUES, IMAGE, preflight_minutes=30, now=now)
    assert parameters["RuntimeName"] == "agenteats_mee"
    assert parameters["GatewayUrl"] == VALUES["MEE_GATEWAY_URL"]
    assert parameters["ImageUri"] == IMAGE
    assert parameters["PreflightPrincipalArn"] == VALUES["MEE_MAINTAINER_ROLE_ARN"]
    assert parameters["PreflightUntil"] == "2026-10-04T12:30:00Z"
    closed = deploy.runtime_parameters(VALUES, IMAGE, preflight_minutes=0, now=now)
    assert closed["PreflightPrincipalArn"] == "" and closed["PreflightUntil"] == ""


@pytest.mark.parametrize(
    "image",
    [
        f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/other/dba-agent@sha256:{'b' * 64}",
        f"210987654321.dkr.ecr.us-east-1.amazonaws.com/dat432-mee-runtime/dba-agent@sha256:{'b' * 64}",
        f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/dat432-mee-runtime/dba-agent:latest",
        f"{IMAGE[:-64]}{'g' * 64}",
        f"{IMAGE[:-64]}{'B' * 64}",
        f"{IMAGE[:-1]}\n",
    ],
    ids=["other-repository", "other-account", "tag", "not-hex", "uppercase", "newline"],
)
def test_only_the_experiment_repository_digest_is_accepted(image):
    with pytest.raises(guards.TargetMismatch):
        deploy.runtime_parameters(VALUES, image, preflight_minutes=0, now=datetime.now(UTC))


@pytest.mark.parametrize("minutes", [-1, 121])
def test_the_preflight_window_is_bounded(minutes):
    with pytest.raises(guards.TargetMismatch, match="1 to 120"):
        deploy.runtime_parameters(VALUES, IMAGE, preflight_minutes=minutes, now=datetime.now(UTC))


@pytest.mark.parametrize(
    ("minutes", "until"), [(1, "2026-10-04T12:01:00Z"), (120, "2026-10-04T14:00:00Z")]
)
def test_the_preflight_window_accepts_its_bounds(minutes, until):
    now = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    parameters = deploy.runtime_parameters(VALUES, IMAGE, preflight_minutes=minutes, now=now)
    assert parameters["PreflightUntil"] == until


def rehearsal_runtime(**changes):
    env = {
        "AGENTEATS_GATEWAY_URL": VALUES["MEE_GATEWAY_URL"],
        "AURORA_CLUSTER_ARN": VALUES["MEE_CLUSTER_ARN"],
        "APG_DB_INSTANCE_ID": VALUES["MEE_WRITER_INSTANCE_ID"],
        "APG_SECRET_ARN": VALUES["MEE_READER_SECRET_ARN"],
        "APG_DATABASES": VALUES["MEE_DATABASE_NAME"],
    } | changes
    return {
        "environmentVariables": env,
        "roleArn": f"arn:aws:iam::{ACCOUNT}:role/{VALUES['MEE_AGENT_ROLE_NAME']}",
    }


GATEWAY = {
    "gatewayArn": VALUES["MEE_GATEWAY_ARN"],
    "policyEngineConfiguration": {
        "arn": f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:policy-engine/engine-1",
        "mode": "ENFORCE",
    },
}


def test_the_rehearsal_check_accepts_matching_targets_and_refuses_any_difference():
    deploy.check_rehearsal_targets(VALUES, rehearsal_runtime(), GATEWAY)
    with pytest.raises(guards.TargetMismatch, match="MEE_CLUSTER_ARN"):
        deploy.check_rehearsal_targets(
            VALUES, rehearsal_runtime(AURORA_CLUSTER_ARN="arn:aws:rds:x"), GATEWAY
        )
    log_only = GATEWAY | {
        "policyEngineConfiguration": dict(GATEWAY["policyEngineConfiguration"], mode="LOG_ONLY")
    }
    with pytest.raises(guards.TargetMismatch, match="ENFORCE"):
        deploy.check_rehearsal_targets(VALUES, rehearsal_runtime(), log_only)


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        (
            {"MEE_GATEWAY_ARN": VALUES["MEE_GATEWAY_ARN"].replace(ACCOUNT, "210987654321")},
            "account",
        ),
        (
            {"MEE_CLUSTER_ARN": VALUES["MEE_CLUSTER_ARN"].replace("us-east-1", "us-west-2")},
            "account",
        ),
        ({"MEE_WRITER_INSTANCE_ID": "other-writer"}, "MEE_DATABASE_IDENTIFIERS"),
        ({"MEE_DATABASE_IDENTIFIERS": "eval-skills-e1234-writer"}, "MEE_DATABASE_IDENTIFIERS"),
        (
            {"MEE_MAINTAINER_ROLE_ARN": "arn:aws:iam::210987654321:role/Admin"},
            "MEE_MAINTAINER_ROLE_ARN",
        ),
        ({"MEE_MAINTAINER_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:user/Admin"}, "MEE_MAINTAINER"),
        ({"MEE_MAINTAINER_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/*"}, "MEE_MAINTAINER"),
        ({"MEE_MAINTAINER_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/"}, "MEE_MAINTAINER"),
        ({"MEE_MAINTAINER_ROLE_ARN": "*"}, "MEE_MAINTAINER_ROLE_ARN"),
        ({"MEE_MAINTAINER_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/Admin*"}, "MEE_MAINTAINER"),
        ({"MEE_MAINTAINER_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/Admin\n"}, "MEE_MAINTAINER"),
    ],
)
def test_the_rehearsal_check_refuses_targets_outside_the_account_or_identifiers(changes, match):
    with pytest.raises(guards.TargetMismatch, match=match):
        deploy.check_rehearsal_targets(VALUES | changes, rehearsal_runtime(), GATEWAY)


def test_the_rehearsal_check_accepts_a_maintainer_role_with_a_path():
    sso = f"arn:aws:iam::{ACCOUNT}:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_Admin_0a1b"
    deploy.check_rehearsal_targets(
        VALUES | {"MEE_MAINTAINER_ROLE_ARN": sso}, rehearsal_runtime(), GATEWAY
    )


def test_the_rehearsal_check_refuses_a_gateway_or_role_that_differs():
    with pytest.raises(guards.TargetMismatch, match="MEE_GATEWAY_ARN"):
        deploy.check_rehearsal_targets(VALUES, rehearsal_runtime(), GATEWAY | {"gatewayArn": "x"})
    foreign = rehearsal_runtime() | {
        "roleArn": "arn:aws:iam::210987654321:role/eval-skills-e1234-agent"
    }
    with pytest.raises(guards.TargetMismatch, match="account"):
        deploy.check_rehearsal_targets(VALUES, foreign, GATEWAY)


def client_error(code: str, message: str, operation: str) -> ClientError:
    """The error botocore raises for a failed call, with the response CloudFormation sends."""
    return ClientError({"Error": {"Code": code, "Message": message}}, operation)


NO_CHANGE = ("ValidationError", "No updates are to be performed.")


class FakeCloudFormation:
    class exceptions:
        ClientError = ClientError

    def __init__(
        self,
        exists: bool,
        update_error: tuple[str, str] | None = None,
        outputs: dict[str, str] | None = None,
    ):
        self.exists, self.update_error = exists, update_error
        self.outputs = {"A": "1"} if outputs is None else outputs
        self.calls: list[tuple[str, str]] = []
        self.arguments: dict[str, dict] = {}

    def describe_stacks(self, StackName):
        self.calls.append(("describe", StackName))
        if not self.exists:
            raise client_error(
                "ValidationError", f"Stack with id {StackName} does not exist", "DescribeStacks"
            )
        outputs = [{"OutputKey": k, "OutputValue": v} for k, v in self.outputs.items()]
        return {"Stacks": [{"Outputs": outputs}]}

    def create_stack(self, **arguments):
        self.calls.append(("create", arguments["StackName"]))
        self.arguments["create"] = arguments
        self.exists = True

    def update_stack(self, **arguments):
        self.calls.append(("update", arguments["StackName"]))
        self.arguments["update"] = arguments
        if self.update_error:
            raise client_error(*self.update_error, "UpdateStack")

    def get_waiter(self, name):
        calls = self.calls
        return type(
            "Waiter", (), {"wait": lambda self, StackName: calls.append((name, StackName))}
        )()


def test_deploy_stack_creates_updates_and_tolerates_no_change():
    created = FakeCloudFormation(exists=False)
    assert deploy.deploy_stack(created, "dat432-mee-archive", "{}", {}) == {"A": "1"}
    assert ("create", "dat432-mee-archive") in created.calls
    assert ("stack_create_complete", "dat432-mee-archive") in created.calls
    updated = FakeCloudFormation(exists=True)
    assert deploy.deploy_stack(updated, "dat432-mee-archive", "{}", {}) == {"A": "1"}
    assert ("stack_update_complete", "dat432-mee-archive") in updated.calls
    unchanged = FakeCloudFormation(exists=True, update_error=NO_CHANGE)
    assert deploy.deploy_stack(unchanged, "dat432-mee-archive", "{}", {}) == {"A": "1"}
    assert not any(call[0] == "stack_update_complete" for call in unchanged.calls)


def test_a_failed_create_deletes_the_stack():
    created = FakeCloudFormation(exists=False)
    deploy.deploy_stack(created, "dat432-mee-archive", "{}", {})
    assert created.arguments["create"]["OnFailure"] == "DELETE"
    updated = FakeCloudFormation(exists=True)
    deploy.deploy_stack(updated, "dat432-mee-archive", "{}", {})
    assert "OnFailure" not in updated.arguments["update"]


def test_deploy_stack_refuses_a_name_outside_the_experiment():
    with pytest.raises(guards.TargetMismatch):
        deploy.deploy_stack(FakeCloudFormation(exists=False), "dat432-m-rehearsal", "{}", {})


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("AccessDenied", "User is not authorized to perform cloudformation:DescribeStacks"),
        ("Throttling", "Stack with id dat432-mee-cedar does not exist"),
    ],
    ids=["access-denied", "right-text-wrong-code"],
)
def test_an_unrelated_stack_error_is_not_swallowed(code, message):
    class Broken(FakeCloudFormation):
        def describe_stacks(self, StackName):
            self.calls.append(("describe", StackName))
            raise client_error(code, message, "DescribeStacks")

    cfn = Broken(exists=True)
    with pytest.raises(ClientError, match=code):
        deploy.deploy_stack(cfn, "dat432-mee-cedar", "{}", {})
    assert cfn.calls == [("describe", "dat432-mee-cedar")]


@pytest.mark.parametrize(
    ("code", "message"),
    [
        (
            "ValidationError",
            f"Stack:arn:aws:cloudformation:us-east-1:{ACCOUNT}:stack/dat432-mee-cedar/x is in "
            "UPDATE_ROLLBACK_FAILED state and can not be updated.",
        ),
        ("AccessDenied", "No updates are to be performed."),
    ],
    ids=["update-refused", "right-text-wrong-code"],
)
def test_an_update_error_other_than_no_change_propagates(code, message):
    cfn = FakeCloudFormation(exists=True, update_error=(code, message))
    with pytest.raises(ClientError, match=code):
        deploy.deploy_stack(cfn, "dat432-mee-cedar", "{}", {})
    assert cfn.calls == [("describe", "dat432-mee-cedar"), ("update", "dat432-mee-cedar")]


class FakeControl:
    """ListPolicies and GetPolicy over a fixed set of live statements."""

    def __init__(self, statements: dict[str, str]):
        self.statements = statements

    def list_policies(self, policyEngineId, nextToken=None):
        return {"policies": [{"policyId": name} for name in sorted(self.statements)]}

    def get_policy(self, policyEngineId, policyId):
        return {"name": policyId, "definition": {"cedar": {"statement": self.statements[policyId]}}}


def live_agent_statements() -> dict[str, str]:
    rendered = deploy.rendered(VALUES, VALUES["MEE_AGENT_ROLE_NAME"])
    return {deploy.cedar_statements.live_name(key): text for key, text in rendered.items()}


#: The participant role's executor permits, which share the engine with the agent's statements.
PARTICIPANT_STATEMENTS = {
    f"executor_{tool}": "permit(principal, action, resource);"
    for tool in (
        "request_checkpoint",
        "terminate_backend",
        "resume_consumer",
        "resume_kitchen",
        "release_horizon",
    )
}


def engine_statements() -> dict[str, str]:
    """Every statement on the rehearsal engine: eleven for the agent, five for the participant."""
    return live_agent_statements() | PARTICIPANT_STATEMENTS


def test_the_package_holds_every_artifact_and_proves_the_mirror(tmp_path):
    summary = deploy.package(FakeControl(engine_statements()), VALUES, tmp_path)
    assert summary["files"] == [
        "archive.yaml",
        "cedar-template.json",
        "discovery-template.json",
        "experiment-runtime.yaml",
        "runtime-parameters.json",
    ]
    assert summary["engine_statements"] == 16
    assert summary["mirrored_agent_statements"] == 11
    assert summary["experiment_statements"] == 11
    assert "agent_statements" not in summary
    assert all((tmp_path / name).stat().st_mode & 0o777 == 0o600 for name in summary["files"])
    cedar = (tmp_path / "cedar-template.json").read_text()
    assert deploy.PENDING_ROLE in cedar and VALUES["MEE_AGENT_ROLE_NAME"] not in cedar


def test_the_package_refuses_drifted_agent_statements(tmp_path):
    live = engine_statements()
    live["diagnostics_describe_target"] = "permit(principal, action, resource);"
    with pytest.raises(deploy.cedar_statements.StatementDrift):
        deploy.package(FakeControl(live), VALUES, tmp_path)
    assert not any(tmp_path.iterdir())


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(deploy, "STATE", tmp_path / "state")
    return tmp_path / "state"


def seed_state(**runtime):
    deploy.write_state(
        "runtime-outputs.json",
        {
            "LogsKeyArn": "arn:k",
            "RuntimeLogGroup": RUNTIME_LOG_GROUP,
            "RuntimeRoleName": ROLE,
            "UserPoolId": "pool-1",
        }
        | runtime,
    )
    deploy.write_state(
        "archive-outputs.json", {"ArchiveBucket": "dat432-mee-archive-x", "ArchiveKeyArn": "arn:k2"}
    )


def test_state_files_are_private(state):
    deploy.write_state("participant.json", {"username": "u", "password": "p"})
    assert (state / "participant.json").stat().st_mode & 0o777 == 0o600
    assert deploy.read_state("participant.json") == {"username": "u", "password": "p"}


def test_a_state_write_replaces_a_readable_file_with_a_private_one_and_leaves_no_temporary(
    state,
):
    state.mkdir(parents=True)
    (state / "discovery-ids.json").write_text("{}\n")
    (state / "discovery-ids.json").chmod(0o644)
    deploy.write_state("discovery-ids.json", {"ready": False})
    assert (state / "discovery-ids.json").stat().st_mode & 0o777 == 0o600
    assert (state / "discovery-ids.json").read_text() == '{\n "ready": false\n}\n'
    assert [path.name for path in state.iterdir()] == ["discovery-ids.json"]


def test_a_state_write_reaches_the_disk_before_it_replaces_the_file(state, monkeypatch):
    state.mkdir(parents=True)
    events: list[tuple[str, str, str]] = []
    fsync, replace = os.fsync, os.replace

    def synced(descriptor: int) -> None:
        fsync(descriptor)
        (temporary,) = list(state.iterdir())
        events.append(("fsync", temporary.name, temporary.read_text()))

    def replaced(source: str, target: Path) -> None:
        events.append(("replace", Path(source).name, Path(target).name))
        replace(source, target)

    monkeypatch.setattr(deploy.os, "fsync", synced)
    monkeypatch.setattr(deploy.os, "replace", replaced)
    deploy.write_state("discovery-ids.json", {"ready": False})
    (synced_event, replaced_event) = events
    _, temporary, text = synced_event
    assert synced_event[0] == "fsync" and text == '{\n "ready": false\n}\n'
    assert temporary != "discovery-ids.json"
    assert replaced_event == ("replace", temporary, "discovery-ids.json")


class Interrupted(Exception):
    """Stands in for a kill in the middle of a write."""


class HalfWriter:
    """A file handle that writes half of what it is given, then fails."""

    def __init__(self, handle):
        self.handle = handle

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.handle.close()

    def write(self, text: str) -> None:
        self.handle.write(text[: len(text) // 2])
        self.handle.flush()
        raise Interrupted

    def flush(self) -> None:
        self.handle.flush()

    def fileno(self) -> int:
        return self.handle.fileno()


def test_an_interrupted_state_write_leaves_the_previous_record_whole(state, monkeypatch):
    deploy.write_state("discovery-ids.json", {"evaluator_client_token": "t", "ready": False})
    before = (state / "discovery-ids.json").read_text()
    fdopen = os.fdopen
    with monkeypatch.context() as patch, pytest.raises(Interrupted):
        patch.setattr(
            deploy.os, "fdopen", lambda *args, **kwargs: HalfWriter(fdopen(*args, **kwargs))
        )
        deploy.write_state("discovery-ids.json", {"evaluator_id": "e", "ready": False})
    assert (state / "discovery-ids.json").read_text() == before
    assert (state / "discovery-ids.json").stat().st_mode & 0o777 == 0o600
    assert [path.name for path in state.iterdir()] == ["discovery-ids.json"]


class FakeCedarSession:
    """Serves the engine's statements, adding what the cedar stack deploys."""

    def __init__(self, live):
        self.control = FakeControl(dict(live))
        self.cfn = FakeCloudFormation(exists=False)

        def deploy_it(**arguments):
            template = json.loads(arguments["TemplateBody"])
            for resource in template["Resources"].values():
                properties = resource["Properties"]
                self.control.statements[properties["Name"]] = properties["Definition"]["Cedar"][
                    "Statement"
                ]
            self.cfn.calls.append(("create", arguments["StackName"]))
            self.cfn.exists = True

        self.cfn.create_stack = lambda **arguments: deploy_it(**arguments)

    def client(self, name):
        return {"bedrock-agentcore-control": self.control, "cloudformation": self.cfn}[name]

    def disturb_after_create(self, change):
        """Apply ``change`` to the engine's statements once the stack is created."""
        create = self.cfn.create_stack

        def create_and_disturb(**arguments):
            create(**arguments)
            change(self.control.statements)

        self.cfn.create_stack = create_and_disturb


STATEMENT_RECORD = {"sha256", "engine_statements", "mirrored_agent_statements", "taken_at"}


def test_cedar_deploys_the_mirror_and_proves_the_agent_statements_unchanged(state):
    seed_state()
    session = FakeCedarSession(engine_statements())
    deploy.cedar(session, VALUES)
    names = [name for name in session.control.statements if name.startswith("mee_")]
    assert len(names) == 11
    before = deploy.read_state("agent-statements-before.json")
    assert before.keys() == STATEMENT_RECORD
    assert before["engine_statements"] == 16 and before["mirrored_agent_statements"] == 11
    assert not (state / "agent-statements-after.json").exists()


def test_cedar_refuses_a_role_that_is_not_the_experiment_runtime_role(state):
    seed_state(RuntimeRoleName=VALUES["MEE_AGENT_ROLE_NAME"])
    session = FakeCedarSession(engine_statements())
    with pytest.raises(guards.TargetMismatch):
        deploy.cedar(session, VALUES)
    assert session.cfn.calls == []


def test_cedar_refuses_another_experiment_stacks_role(state):
    seed_state(RuntimeRoleName="dat432-mee-archive-RuntimeRole-ABC")
    session = FakeCedarSession(engine_statements())
    with pytest.raises(guards.TargetMismatch, match="Runtime stack"):
        deploy.cedar(session, VALUES)
    assert session.cfn.calls == []


def test_cedar_refuses_when_experiment_statements_already_exist(state):
    seed_state()
    live = engine_statements() | {
        "mee_diagnostics_describe_target": "permit(principal, action, resource);"
    }
    session = FakeCedarSession(live)
    with pytest.raises(deploy.cedar_statements.StatementDrift, match="already has"):
        deploy.cedar(session, VALUES)
    assert session.cfn.calls == []


def test_cedar_refuses_drifted_agent_statements_before_any_change(state):
    seed_state()
    live = engine_statements()
    live["diagnostics_describe_target"] = "permit(principal, action, resource);"
    session = FakeCedarSession(live)
    with pytest.raises(deploy.cedar_statements.StatementDrift, match="diagnostics_describe_target"):
        deploy.cedar(session, VALUES)
    assert session.cfn.calls == []
    assert not (state / "agent-statements-before.json").exists()


@pytest.mark.parametrize(
    "change",
    [
        lambda statements: statements.pop("mee_diagnostics_describe_target"),
        lambda statements: statements.update(mee_diagnostics_extra="permit(principal, action, r);"),
        lambda statements: statements.update(
            mee_forbid_agent_executor=statements["mee_forbid_agent_executor"] + " // changed"
        ),
    ],
    ids=["missing", "extra", "different"],
)
def test_cedar_fails_when_the_deployed_experiment_statements_are_not_the_rendered_set(
    state, change
):
    seed_state()
    session = FakeCedarSession(engine_statements())
    session.disturb_after_create(change)
    with pytest.raises(deploy.UnprovenDeployment, match="Experiment statements differ") as raised:
        deploy.cedar(session, VALUES)
    assert "inspect the stack dat432-mee-cedar, delete it" in str(raised.value)
    before = deploy.read_state("agent-statements-before.json")
    after = deploy.read_state("agent-statements-after.json")
    assert after.keys() == STATEMENT_RECORD
    assert after["sha256"] == before["sha256"]
    assert after["engine_statements"] == len(session.control.statements)


def test_cedar_fails_when_deploying_changes_an_agent_statement(state):
    seed_state()
    session = FakeCedarSession(engine_statements())

    def disturb(statements):
        statements["diagnostics_describe_target"] += " "

    session.disturb_after_create(disturb)
    with pytest.raises(deploy.UnprovenDeployment, match="agent statements digest") as raised:
        deploy.cedar(session, VALUES)
    assert "inspect the stack dat432-mee-cedar, delete it" in str(raised.value)
    before = deploy.read_state("agent-statements-before.json")
    after = deploy.read_state("agent-statements-after.json")
    assert after.keys() == STATEMENT_RECORD and after["sha256"] != before["sha256"]


RESULTS_LOG_GROUP = "/aws/bedrock-agentcore/evaluations/results/mee_echo_online-abc"
ECHO_ARN = f"arn:aws:lambda:us-east-1:{ACCOUNT}:function:f"
EVALUATION_ROLE_ARN = f"arn:aws:iam::{ACCOUNT}:role/dat432-mee-evaluation"
EVALUATOR_DESCRIPTION = "DAT432 managed evaluation experiment only: echo for discovery."
ONLINE_DESCRIPTION = "DAT432 managed evaluation experiment only."
#: The record's prefix and create call for each discovery resource.
KINDS = {
    "evaluator": ("evaluator", "create_evaluator"),
    "online": ("online_config", "create_online_evaluation_config"),
}


def evaluator_item(name: str, identifier: str) -> dict:
    return {"evaluatorName": name, "evaluatorId": identifier, "status": "ACTIVE"}


def online_item(name: str, identifier: str) -> dict:
    return {
        "onlineEvaluationConfigName": name,
        "onlineEvaluationConfigId": identifier,
        "status": "ACTIVE",
        "executionStatus": "ENABLED",
    }


#: Listed resources whose names are close to, but not exactly, the experiment's.
DECOYS = {
    "evaluator": [
        evaluator_item("Builtin.Helpfulness", "Builtin.Helpfulness"),
        evaluator_item("mee_echo_old", "mee_echo_old-zzz"),
        evaluator_item("MEE_ECHO", "MEE_ECHO-zzz"),
        evaluator_item("mee_echo_online", "mee_echo_online-zzz"),
    ],
    "online": [
        online_item("mee_echo_online_v2", "mee_echo_online_v2-zzz"),
        online_item("mee_echo", "mee_echo-zzz"),
        online_item("rehearsal_online", "rehearsal_online-zzz"),
        online_item("MEE_ECHO_ONLINE", "MEE_ECHO_ONLINE-zzz"),
    ],
}
MATCHES = {
    "evaluator": evaluator_item("mee_echo", "mee_echo-lost"),
    "online": online_item("mee_echo_online", "mee_echo_online-lost"),
}


#: The Get settings the service model marks optional; ``None`` in ``settings`` omits them.
OPTIONAL_IN_GET = {
    "evaluator_description",
    "lambda_timeout",
    "online_description",
    "filters",
    "execution_role",
}


class FakeEvaluations:
    """The evaluator and online configuration calls, with scripted statuses.

    Each Get returns the next scripted status; the last one repeats. A create named in
    ``lose`` raises as a lost response would, and one named in ``conflict`` raises
    ``ConflictException``. A Get named in ``missing`` raises ``ResourceNotFoundException``.
    ``listed`` is what the List calls page through, two items a page. Each create snapshots
    ``discovery-ids.json`` and its mode. ``log_group`` and ``created_log_group`` are the
    results log group the Get and the create name; ``""`` omits ``outputConfig``.
    ``settings`` overrides what the Gets report: ``evaluator_name``, ``evaluator_description``,
    ``level``, ``lambda_arn``, ``lambda_timeout``, ``online_name``, ``online_description``,
    ``sampling``, ``filters``, ``services``, ``log_groups``, ``online_evaluator`` (by default
    the evaluator last read), ``execution_role`` or ``omit_evaluators``. A setting in
    ``OPTIONAL_IN_GET`` set to ``None`` is left out of the response.
    """

    def __init__(
        self,
        evaluator=("CREATING", "ACTIVE"),
        online=(("CREATING", "DISABLED"), ("ACTIVE", "ENABLED")),
        *,
        lose=(),
        conflict=(),
        missing=(),
        listed=None,
        failure_reason="",
        log_group=RESULTS_LOG_GROUP,
        created_log_group=RESULTS_LOG_GROUP,
        **settings,
    ):
        self.evaluator_script, self.online_script = list(evaluator), list(online)
        self.lose, self.failure_reason, self.log_group = set(lose), failure_reason, log_group
        self.conflict, self.missing = set(conflict), set(missing)
        self.created_log_group = created_log_group
        self.listed = {"evaluator": [], "online": []} | (listed or {})
        self.calls: list[tuple[str, dict]] = []
        self.snapshots: dict[str, dict | None] = {}
        self.modes: dict[str, int] = {}
        self.settings = {
            "evaluator_name": "mee_echo",
            "evaluator_description": EVALUATOR_DESCRIPTION,
            "level": "SESSION",
            "lambda_arn": ECHO_ARN,
            "lambda_timeout": 60,
            "online_name": "mee_echo_online",
            "online_description": ONLINE_DESCRIPTION,
            "sampling": 100.0,
            "filters": None,
            "services": [SERVICE],
            "log_groups": [RUNTIME_LOG_GROUP, "aws/spans"],
            "online_evaluator": None,
            "execution_role": EVALUATION_ROLE_ARN,
            "omit_evaluators": False,
        } | settings
        self.evaluator_read = ""

    def optional(self, response: dict, fields: dict[str, str]) -> dict:
        """``response`` with each optional setting in ``fields`` added unless it is ``None``."""
        for setting, field in fields.items():
            if self.settings[setting] is not None:
                response[field] = self.settings[setting]
        return response

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def arguments(self, method: str) -> dict:
        (found,) = [arguments for name, arguments in self.calls if name == method]
        return found

    def _create(self, kind: str, method: str, arguments: dict) -> None:
        self.calls.append((method, arguments))
        path = deploy.STATE / "discovery-ids.json"
        self.snapshots[method] = json.loads(path.read_text()) if path.exists() else None
        if path.exists():
            self.modes[method] = path.stat().st_mode & 0o777
        if kind in self.lose:
            raise ReadTimeoutError(endpoint_url="https://bedrock-agentcore-control.us-east-1")
        if kind in self.conflict:
            raise client_error("ConflictException", "A resource with this name exists", method)

    def _read(self, kind: str, method: str, arguments: dict) -> None:
        self.calls.append((method, arguments))
        if kind in self.missing:
            raise client_error("ResourceNotFoundException", "Resource not found", method)

    @staticmethod
    def _next(script: list):
        return script.pop(0) if len(script) > 1 else script[0]

    def _page(self, kind: str, items: str, method: str, arguments: dict) -> dict:
        self.calls.append((method, arguments))
        start = int(arguments.get("nextToken", 0))
        page = {items: self.listed[kind][start : start + 2]}
        if start + 2 < len(self.listed[kind]):
            page["nextToken"] = str(start + 2)
        return page

    def create_evaluator(self, **arguments):
        self._create("evaluator", "create_evaluator", arguments)
        return {"evaluatorId": "mee_echo-abc", "status": "CREATING"}

    def get_evaluator(self, **arguments):
        self._read("evaluator", "get_evaluator", arguments)
        self.evaluator_read = arguments["evaluatorId"]
        lambda_config = self.optional(
            {"lambdaArn": self.settings["lambda_arn"]},
            {"lambda_timeout": "lambdaTimeoutInSeconds"},
        )
        response = {
            "evaluatorId": arguments["evaluatorId"],
            "evaluatorName": self.settings["evaluator_name"],
            "evaluatorConfig": {"codeBased": {"lambdaConfig": lambda_config}},
            "level": self.settings["level"],
            "status": self._next(self.evaluator_script),
            "lockedForModification": False,
        }
        return self.optional(response, {"evaluator_description": "description"})

    def list_evaluators(self, **arguments):
        return self._page("evaluator", "evaluators", "list_evaluators", arguments)

    def create_online_evaluation_config(self, **arguments):
        self._create("online", "create_online_evaluation_config", arguments)
        response = {
            "onlineEvaluationConfigId": "mee_echo_online-abc",
            "status": "CREATE_FAILED",
            "executionStatus": "DISABLED",
        }
        if self.created_log_group:
            output = {"cloudWatchConfig": {"logGroupName": self.created_log_group}}
            response["outputConfig"] = output
        return response

    def get_online_evaluation_config(self, **arguments):
        self._read("online", "get_online_evaluation_config", arguments)
        status, execution = self._next(self.online_script)
        rule = self.optional(
            {"samplingConfig": {"samplingPercentage": self.settings["sampling"]}},
            {"filters": "filters"},
        )
        response = {
            "onlineEvaluationConfigId": arguments["onlineEvaluationConfigId"],
            "onlineEvaluationConfigName": self.settings["online_name"],
            "rule": rule,
            "dataSourceConfig": {
                "cloudWatchLogs": {
                    "logGroupNames": list(self.settings["log_groups"]),
                    "serviceNames": list(self.settings["services"]),
                }
            },
            "status": status,
            "executionStatus": execution,
        }
        if not self.settings["omit_evaluators"]:
            evaluator = self.settings["online_evaluator"] or self.evaluator_read
            response["evaluators"] = [{"evaluatorId": evaluator}]
        if self.failure_reason:
            response["failureReason"] = self.failure_reason
        if self.log_group:
            response["outputConfig"] = {"cloudWatchConfig": {"logGroupName": self.log_group}}
        return self.optional(
            response,
            {"online_description": "description", "execution_role": "evaluationExecutionRoleArn"},
        )

    def list_online_evaluation_configs(self, **arguments):
        return self._page(
            "online", "onlineEvaluationConfigs", "list_online_evaluation_configs", arguments
        )


class FakeDiscoverySession:
    def __init__(self, evaluations):
        self.evaluations = evaluations
        self.cfn = FakeCloudFormation(exists=False)
        self.cfn.describe_stacks = lambda StackName: {
            "Stacks": [
                {
                    "Outputs": [
                        {"OutputKey": "EchoFunctionArn", "OutputValue": ECHO_ARN},
                        {"OutputKey": "EvaluationRoleArn", "OutputValue": EVALUATION_ROLE_ARN},
                    ]
                }
            ]
        }

    def client(self, name):
        return {"bedrock-agentcore-control": self.evaluations, "cloudformation": self.cfn}[name]


class FakeClock:
    """A monotonic clock that only ``sleep`` advances."""

    def __init__(self):
        self.now, self.sleeps = 1000.0, []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def run_discovery(session, clock: FakeClock | None = None) -> dict:
    clock = clock or FakeClock()
    return deploy.discovery(session, SERVICE, clock=clock, sleep=clock.sleep)


READY_RECORD = {
    "evaluator_name",
    "evaluator_client_token",
    "evaluator_requested_at",
    "evaluator_id",
    "evaluator_status",
    "evaluator_locked_for_modification",
    "online_config_name",
    "online_config_client_token",
    "online_config_requested_at",
    "online_config_id",
    "online_config_status",
    "online_config_execution_status",
    "online_config_failure_reason",
    "created_results_log_group",
    "results_log_group",
    "results_log_group_source",
    "ready",
    "ready_at",
}


def test_discovery_records_ready_only_after_both_resources_are_ready(state):
    seed_state()
    evaluations, clock = FakeEvaluations(), FakeClock()
    ids = run_discovery(FakeDiscoverySession(evaluations), clock)
    assert ids == deploy.read_state("discovery-ids.json")
    assert ids.keys() == READY_RECORD
    assert ids["ready"] is True
    assert datetime.fromisoformat(ids["ready_at"]).tzinfo is not None
    assert ids["evaluator_id"] == "mee_echo-abc" and ids["evaluator_status"] == "ACTIVE"
    assert ids["evaluator_locked_for_modification"] is False
    assert ids["online_config_id"] == "mee_echo_online-abc"
    assert ids["online_config_status"] == "ACTIVE"
    assert ids["online_config_execution_status"] == "ENABLED"
    assert ids["online_config_failure_reason"] == ""
    assert ids["created_results_log_group"] == RESULTS_LOG_GROUP
    assert ids["results_log_group"] == RESULTS_LOG_GROUP
    assert ids["results_log_group_source"] == "GetOnlineEvaluationConfig"
    assert evaluations.names() == [
        "create_evaluator",
        "get_evaluator",
        "get_evaluator",
        "create_online_evaluation_config",
        "get_online_evaluation_config",
        "get_online_evaluation_config",
    ]
    assert clock.sleeps == [10, 10]
    before_online = evaluations.snapshots["create_online_evaluation_config"]
    assert before_online["evaluator_status"] == "ACTIVE" and before_online["ready"] is False
    online = evaluations.arguments("create_online_evaluation_config")
    assert online["evaluators"] == [{"evaluatorId": "mee_echo-abc"}]
    assert online["dataSourceConfig"]["cloudWatchLogs"]["serviceNames"] == [SERVICE]
    assert online["rule"]["samplingConfig"]["samplingPercentage"] == 100.0
    assert (state / "discovery-ids.json").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("status", ["CREATE_FAILED", "UPDATE_FAILED", "DELETING"])
def test_discovery_stops_when_the_evaluator_cannot_become_active(state, status):
    seed_state()
    evaluations = FakeEvaluations(evaluator=("CREATING", status))
    with pytest.raises(deploy.UnprovenDeployment, match=status) as raised:
        run_discovery(FakeDiscoverySession(evaluations))
    assert "DeleteEvaluator mee_echo-abc" in str(raised.value)
    ids = deploy.read_state("discovery-ids.json")
    assert ids["evaluator_id"] == "mee_echo-abc" and ids["evaluator_status"] == status
    assert ids["evaluator_locked_for_modification"] is False
    assert ids["ready"] is False and "ready_at" not in ids
    assert "create_online_evaluation_config" not in evaluations.names()
    assert "online_config_client_token" not in ids


def test_discovery_stops_at_the_deadline_while_the_evaluator_is_still_creating(state):
    seed_state()
    evaluations, clock = FakeEvaluations(evaluator=("CREATING",)), FakeClock()
    with pytest.raises(deploy.UnprovenDeployment, match="still CREATING after 600 s") as raised:
        run_discovery(FakeDiscoverySession(evaluations), clock)
    assert "Rerun discovery" in str(raised.value)
    assert clock.sleeps == [10] * 60
    assert evaluations.names().count("get_evaluator") == 61
    ids = deploy.read_state("discovery-ids.json")
    assert ids["evaluator_status"] == "CREATING" and ids["ready"] is False
    assert "create_online_evaluation_config" not in evaluations.names()


@pytest.mark.parametrize("status", ["CREATE_FAILED", "ERROR", "UPDATE_FAILED", "DELETING"])
def test_discovery_records_why_the_online_configuration_failed(state, status):
    seed_state()
    reason = "The evaluation role cannot read the log group"
    evaluations = FakeEvaluations(
        online=(("CREATING", "DISABLED"), (status, "DISABLED")), failure_reason=reason
    )
    with pytest.raises(deploy.UnprovenDeployment, match=status) as raised:
        run_discovery(FakeDiscoverySession(evaluations))
    message = str(raised.value)
    assert reason in message
    assert message.index("DeleteOnlineEvaluationConfig mee_echo_online-abc") < message.index(
        "DeleteEvaluator mee_echo-abc"
    )
    ids = deploy.read_state("discovery-ids.json")
    assert ids["online_config_id"] == "mee_echo_online-abc"
    assert ids["online_config_status"] == status
    assert ids["online_config_execution_status"] == "DISABLED"
    assert ids["online_config_failure_reason"] == reason
    assert ids["ready"] is False and "ready_at" not in ids


@pytest.mark.parametrize(
    ("online", "log_group", "detail"),
    [
        ((("ACTIVE", "DISABLED"),), RESULTS_LOG_GROUP, "execution DISABLED"),
        ((("ACTIVE", "ENABLED"),), "", "no results log group"),
        ((("CREATING", "DISABLED"),), RESULTS_LOG_GROUP, "still CREATING"),
    ],
    ids=["disabled", "no-results-log-group", "creating"],
)
def test_the_online_configuration_is_ready_only_when_active_enabled_and_logging(
    state, online, log_group, detail
):
    seed_state()
    evaluations = FakeEvaluations(online=online, log_group=log_group, created_log_group=log_group)
    clock = FakeClock()
    with pytest.raises(deploy.UnprovenDeployment, match=detail):
        run_discovery(FakeDiscoverySession(evaluations), clock)
    assert evaluations.names().count("get_online_evaluation_config") == 61
    ids = deploy.read_state("discovery-ids.json")
    assert ids["online_config_status"] == online[-1][0]
    assert ids["online_config_execution_status"] == online[-1][1]
    assert ids["results_log_group"] == log_group
    assert ids["ready"] is False


def test_the_results_log_group_falls_back_to_the_one_the_create_returned(state):
    seed_state()
    ids = run_discovery(FakeDiscoverySession(FakeEvaluations(log_group="")))
    assert ids["ready"] is True
    assert ids["created_results_log_group"] == RESULTS_LOG_GROUP
    assert ids["results_log_group"] == RESULTS_LOG_GROUP
    assert ids["results_log_group_source"] == "CreateOnlineEvaluationConfig"


def test_the_results_log_group_comes_from_the_get_when_the_create_named_none(state):
    seed_state()
    ids = run_discovery(FakeDiscoverySession(FakeEvaluations(created_log_group="")))
    assert ids["ready"] is True and "created_results_log_group" not in ids
    assert ids["results_log_group"] == RESULTS_LOG_GROUP
    assert ids["results_log_group_source"] == "GetOnlineEvaluationConfig"


def test_a_get_and_a_create_that_name_different_results_log_groups_are_refused(state):
    seed_state()
    created = "/aws/bedrock-agentcore/evaluations/results/other"
    evaluations = FakeEvaluations(created_log_group=created)
    with pytest.raises(guards.TargetMismatch, match="results log group") as raised:
        run_discovery(FakeDiscoverySession(evaluations))
    message = str(raised.value)
    assert repr(RESULTS_LOG_GROUP) in message and repr(created) in message
    assert message.index("DeleteOnlineEvaluationConfig mee_echo_online-abc") < message.index(
        "DeleteEvaluator mee_echo-abc"
    )
    ids = deploy.read_state("discovery-ids.json")
    assert ids["created_results_log_group"] == created and ids["ready"] is False
    assert evaluations.names().count("get_online_evaluation_config") == 1


def test_the_log_group_the_create_returned_survives_a_rerun(state):
    seed_state()
    first = FakeEvaluations(online=(("CREATING", "DISABLED"),), log_group="")
    with pytest.raises(deploy.UnprovenDeployment, match="still CREATING"):
        run_discovery(FakeDiscoverySession(first))
    saved = deploy.read_state("discovery-ids.json")
    assert saved["created_results_log_group"] == RESULTS_LOG_GROUP
    rerun = FakeEvaluations(online=(("ACTIVE", "ENABLED"),), log_group="")
    ids = run_discovery(FakeDiscoverySession(rerun))
    assert ids["ready"] is True and ids["results_log_group"] == RESULTS_LOG_GROUP
    assert ids["results_log_group_source"] == "CreateOnlineEvaluationConfig"
    assert not any(name.startswith("create_") for name in rerun.names())


def test_an_adopted_configuration_whose_get_names_no_log_group_never_becomes_ready(state):
    lose_a_create("online")
    rerun = FakeEvaluations(listed={"online": [MATCHES["online"]]}, log_group="")
    with pytest.raises(deploy.UnprovenDeployment, match="no results log group"):
        run_discovery(FakeDiscoverySession(rerun))
    ids = deploy.read_state("discovery-ids.json")
    assert "created_results_log_group" not in ids and ids["results_log_group"] == ""
    assert ids["ready"] is False


def test_each_create_follows_a_saved_intent_that_carries_its_client_token(state):
    seed_state()
    evaluations = FakeEvaluations()
    run_discovery(FakeDiscoverySession(evaluations))
    tokens = set()
    for prefix, method, name_argument in (
        ("evaluator", "create_evaluator", "evaluatorName"),
        ("online_config", "create_online_evaluation_config", "onlineEvaluationConfigName"),
    ):
        intent = evaluations.snapshots[method]
        assert intent is not None and evaluations.modes[method] == 0o600
        token = intent[f"{prefix}_client_token"]
        assert str(uuid.UUID(token, version=4)) == token
        assert evaluations.arguments(method)["clientToken"] == token
        assert intent[f"{prefix}_name"] == evaluations.arguments(method)[name_argument]
        assert datetime.fromisoformat(intent[f"{prefix}_requested_at"]).tzinfo is not None
        assert not intent.get(f"{prefix}_id") and intent["ready"] is False
        tokens.add(token)
    assert len(tokens) == 2


def lose_a_create(kind: str) -> dict:
    """Run discovery until ``kind``'s create response is lost; return the saved record."""
    seed_state()
    with pytest.raises(ReadTimeoutError):
        run_discovery(FakeDiscoverySession(FakeEvaluations(lose={kind})))
    record = deploy.read_state("discovery-ids.json")
    prefix = KINDS[kind][0]
    assert record[f"{prefix}_client_token"] and not record.get(f"{prefix}_id")
    assert record["ready"] is False
    return record


@pytest.mark.parametrize("kind", ["evaluator", "online"])
def test_a_lost_create_response_is_adopted_by_its_exact_name_on_rerun(state, kind):
    record = lose_a_create(kind)
    prefix, create = KINDS[kind]
    rerun = FakeEvaluations(listed={kind: [*DECOYS[kind], MATCHES[kind]]})
    ids = run_discovery(FakeDiscoverySession(rerun))
    adopted = f"{deploy.EVALUATOR_NAME if kind == 'evaluator' else deploy.ONLINE_CONFIG_NAME}-lost"
    assert ids["ready"] is True and ids[f"{prefix}_id"] == adopted
    assert ids[f"{prefix}_client_token"] == record[f"{prefix}_client_token"]
    assert create not in rerun.names()
    listing = [name for name in rerun.names() if name.startswith("list_")]
    assert len(listing) == 3, "every page is read"
    get = "get_evaluator" if kind == "evaluator" else "get_online_evaluation_config"
    identifier = "evaluatorId" if kind == "evaluator" else "onlineEvaluationConfigId"
    assert all(arguments[identifier] == adopted for name, arguments in rerun.calls if name == get)


@pytest.mark.parametrize("kind", ["evaluator", "online"])
def test_a_create_that_never_landed_is_retried_with_the_same_client_token(state, kind):
    record = lose_a_create(kind)
    prefix, create = KINDS[kind]
    rerun = FakeEvaluations(listed={kind: DECOYS[kind]})
    ids = run_discovery(FakeDiscoverySession(rerun))
    assert rerun.arguments(create)["clientToken"] == record[f"{prefix}_client_token"]
    assert ids[f"{prefix}_client_token"] == record[f"{prefix}_client_token"]
    assert ids[f"{prefix}_requested_at"] == record[f"{prefix}_requested_at"]
    names = rerun.names()
    assert max(i for i, name in enumerate(names) if name.startswith("list_")) < names.index(create)
    assert ids["ready"] is True


OTHER_ARN = ECHO_ARN.replace(":f", ":other")
OTHER_ROLE_ARN = EVALUATION_ROLE_ARN.replace("evaluation", "other")
SESSION_FILTER = [{"key": "session.id", "operator": "Equals", "value": {"stringValue": "s"}}]


@pytest.mark.parametrize(
    ("kind", "change", "field", "expected", "observed"),
    [
        ("evaluator", {"evaluator_name": "mee_echo_old"}, "name", "mee_echo", "mee_echo_old"),
        ("evaluator", {"evaluator_description": "x"}, "description", EVALUATOR_DESCRIPTION, "x"),
        ("evaluator", {"level": "TRACE"}, "level", "SESSION", "TRACE"),
        ("evaluator", {"level": None}, "level", "SESSION", None),
        ("evaluator", {"lambda_arn": OTHER_ARN}, "lambda", ECHO_ARN, OTHER_ARN),
        ("evaluator", {"lambda_timeout": 300}, "lambda timeout", 60, 300),
        (
            "online",
            {"online_name": "mee_echo_online_v2"},
            "name",
            "mee_echo_online",
            "mee_echo_online_v2",
        ),
        ("online", {"online_description": "x"}, "description", ONLINE_DESCRIPTION, "x"),
        ("online", {"sampling": 50.0}, "sampling percentage", 100.0, 50.0),
        ("online", {"sampling": None}, "sampling percentage", 100.0, None),
        ("online", {"filters": SESSION_FILTER}, "filters", [], SESSION_FILTER),
        (
            "online",
            {"services": ["agenteats_mee.OTHER"]},
            "services",
            [SERVICE],
            ["agenteats_mee.OTHER"],
        ),
        (
            "online",
            {"log_groups": [RUNTIME_LOG_GROUP]},
            "log groups",
            sorted([RUNTIME_LOG_GROUP, "aws/spans"]),
            [RUNTIME_LOG_GROUP],
        ),
        (
            "online",
            {"online_evaluator": "mee_echo-other"},
            "evaluators",
            ["mee_echo-abc"],
            ["mee_echo-other"],
        ),
        (
            "online",
            {"execution_role": OTHER_ROLE_ARN},
            "execution role",
            EVALUATION_ROLE_ARN,
            OTHER_ROLE_ARN,
        ),
    ],
    ids=[
        "evaluator-name",
        "evaluator-description",
        "level",
        "level-missing",
        "lambda",
        "lambda-timeout",
        "online-name",
        "online-description",
        "sampling",
        "sampling-missing",
        "filters",
        "services",
        "log-groups",
        "evaluators",
        "execution-role",
    ],
)
def test_an_adopted_resource_with_other_settings_is_refused(
    state, kind, change, field, expected, observed
):
    lose_a_create(kind)
    prefix = KINDS[kind][0]
    rerun = FakeEvaluations(listed={kind: [*DECOYS[kind], MATCHES[kind]]}, **change)
    printed = f"{field} expected {expected!r}, observed {observed!r}"
    with pytest.raises(guards.TargetMismatch, match=re.escape(printed)) as raised:
        run_discovery(FakeDiscoverySession(rerun))
    ids = deploy.read_state("discovery-ids.json")
    assert ids[f"{prefix}_id"].endswith("-lost") and ids["ready"] is False
    assert f"{prefix}_status" not in ids
    message = str(raised.value)
    assert f"DeleteEvaluator {ids['evaluator_id']}" in message
    if kind == "online":
        assert message.index(f"DeleteOnlineEvaluationConfig {ids['online_config_id']}") < (
            message.index("DeleteEvaluator")
        )
    assert not any(name.startswith("create_") for name in rerun.names())


@pytest.mark.parametrize(
    "omitted", sorted(OPTIONAL_IN_GET | {"omit_evaluators"}), ids=lambda name: name
)
def test_a_setting_the_get_may_omit_is_not_compared_when_it_is_absent(state, omitted):
    seed_state()
    change = {omitted: True} if omitted == "omit_evaluators" else {omitted: None}
    ids = run_discovery(FakeDiscoverySession(FakeEvaluations(**change)))
    assert ids["ready"] is True


def test_an_empty_filter_list_matches_a_request_without_filters(state):
    seed_state()
    ids = run_discovery(FakeDiscoverySession(FakeEvaluations(filters=[])))
    assert ids["ready"] is True


@pytest.mark.parametrize("kind", ["evaluator", "online"])
def test_two_resources_with_the_exact_name_are_refused(state, kind):
    record = lose_a_create(kind)
    second = dict(MATCHES[kind])
    id_field = "evaluatorId" if kind == "evaluator" else "onlineEvaluationConfigId"
    second[id_field] += "-2"
    session = FakeDiscoverySession(
        FakeEvaluations(listed={kind: [MATCHES[kind], *DECOYS[kind], second]})
    )
    with pytest.raises(guards.TargetMismatch, match="2 resources") as raised:
        run_discovery(session)
    assert MATCHES[kind][id_field] in str(raised.value) and second[id_field] in str(raised.value)
    assert not any(name.startswith("create_") for name in session.evaluations.names())
    assert session.cfn.calls == []
    assert deploy.read_state("discovery-ids.json") == record


def test_discovery_refuses_a_ready_record_and_names_the_teardown_order(state):
    seed_state()
    run_discovery(FakeDiscoverySession(FakeEvaluations()))
    again = FakeDiscoverySession(FakeEvaluations())
    with pytest.raises(guards.TargetMismatch, match="ready") as raised:
        run_discovery(again)
    message = str(raised.value)
    assert message.index("DeleteOnlineEvaluationConfig mee_echo_online-abc") < message.index(
        "DeleteEvaluator mee_echo-abc"
    )
    assert again.cfn.calls == [] and again.evaluations.calls == []


@pytest.mark.parametrize(
    "content",
    [b'{"evaluator_id": "mee_echo-abc", "evalu', b"", b"[1, 2]", b"null", b"\xff\xfe"],
    ids=["truncated", "empty", "list", "null", "binary"],
)
def test_a_corrupt_discovery_record_is_refused_with_its_recovery(state, content):
    seed_state()
    (state / "discovery-ids.json").write_bytes(content)
    session = FakeDiscoverySession(FakeEvaluations())
    with pytest.raises(deploy.UnprovenDeployment) as raised:
        run_discovery(session)
    message = str(raised.value)
    assert str(state / "discovery-ids.json") in message
    for name in ("ListOnlineEvaluationConfigs", "ListEvaluators", "mee_echo_online", "mee_echo"):
        assert name in message
    assert message.index("DeleteOnlineEvaluationConfig") < message.index("DeleteEvaluator")
    assert "rerun discovery" in message
    assert session.cfn.calls == [] and session.evaluations.calls == []
    assert (state / "discovery-ids.json").read_bytes() == content


def time_out_the_online_configuration() -> dict:
    """Run discovery until the online configuration's deadline; return the saved record."""
    seed_state()
    first = FakeEvaluations(online=(("CREATING", "DISABLED"),))
    with pytest.raises(deploy.UnprovenDeployment, match="Rerun discovery to keep waiting"):
        run_discovery(FakeDiscoverySession(first))
    record = deploy.read_state("discovery-ids.json")
    assert record["evaluator_id"] and record["online_config_id"] and record["ready"] is False
    return record


@pytest.mark.parametrize(
    ("first", "creates"),
    [
        ({"online": (("CREATING", "DISABLED"),)}, []),
        ({"evaluator": ("CREATING",)}, ["create_online_evaluation_config"]),
    ],
    ids=["online-deadline", "evaluator-deadline"],
)
def test_a_rerun_after_a_deadline_reaches_ready_without_creating_again(state, first, creates):
    seed_state()
    with pytest.raises(deploy.UnprovenDeployment, match="Rerun discovery to keep waiting"):
        run_discovery(FakeDiscoverySession(FakeEvaluations(**first)))
    record = deploy.read_state("discovery-ids.json")
    rerun = FakeEvaluations()
    ids = run_discovery(FakeDiscoverySession(rerun))
    assert ids["ready"] is True
    assert [name for name in rerun.names() if name.startswith("create_")] == creates
    assert not any(name.startswith("list_") for name in rerun.names())
    for key in ("evaluator_id", "evaluator_client_token", "evaluator_requested_at"):
        assert ids[key] == record[key]
    if not creates:
        assert ids["online_config_id"] == record["online_config_id"]
        assert ids["online_config_client_token"] == record["online_config_client_token"]


@pytest.mark.parametrize(
    ("kind", "gone", "remaining"),
    [
        ("evaluator", "mee_echo-abc", "DeleteOnlineEvaluationConfig mee_echo_online-abc"),
        ("online", "mee_echo_online-abc", "DeleteEvaluator mee_echo-abc"),
    ],
    ids=["evaluator", "online"],
)
def test_a_recorded_resource_that_no_longer_exists_is_refused_with_the_next_step(
    state, kind, gone, remaining
):
    record = time_out_the_online_configuration()
    rerun = FakeEvaluations(missing={kind})
    with pytest.raises(deploy.UnprovenDeployment, match="ResourceNotFoundException") as raised:
        run_discovery(FakeDiscoverySession(rerun))
    message = str(raised.value)
    assert gone in message and "rerun discovery to read it again" in message
    assert f"to start over: {remaining}, then remove discovery-ids.json" in message
    assert message.count("Delete") == 1, "the missing resource needs no delete"
    for prefix in ("evaluator", "online_config"):
        assert record[f"{prefix}_client_token"] not in message
    assert not any(name.startswith("create_") for name in rerun.names())
    assert deploy.read_state("discovery-ids.json") == record


@pytest.mark.parametrize("kind", ["evaluator", "online"])
def test_a_create_refused_as_a_conflict_keeps_its_intent_and_a_rerun_adopts(state, kind):
    seed_state()
    prefix, create = KINDS[kind]
    with pytest.raises(deploy.UnprovenDeployment, match="ConflictException") as raised:
        run_discovery(FakeDiscoverySession(FakeEvaluations(conflict={kind})))
    record = deploy.read_state("discovery-ids.json")
    assert record[f"{prefix}_client_token"] and not record.get(f"{prefix}_id")
    message = str(raised.value)
    assert "Rerun discovery" in message and "adopts" in message
    assert record[f"{prefix}_client_token"] not in message
    rerun = FakeEvaluations(listed={kind: [*DECOYS[kind], MATCHES[kind]]})
    ids = run_discovery(FakeDiscoverySession(rerun))
    assert ids["ready"] is True and ids[f"{prefix}_id"].endswith("-lost")
    assert create not in rerun.names()


def test_a_teardown_resolves_an_intent_without_an_id_before_the_record_is_removed(state):
    record = lose_a_create("online")
    rerun = FakeEvaluations(listed={"online": DECOYS["online"]}, lambda_arn=OTHER_ARN)
    with pytest.raises(guards.TargetMismatch, match="lambda expected") as raised:
        run_discovery(FakeDiscoverySession(rerun))
    message = str(raised.value)
    resolve = message.index("ListOnlineEvaluationConfigs for the exact name mee_echo_online")
    assert resolve < message.index("DeleteOnlineEvaluationConfig any it lists")
    assert resolve < message.index("DeleteEvaluator mee_echo-abc")
    assert "once no mee_echo_online is listed, remove discovery-ids.json" in message
    assert ", then remove discovery-ids.json" not in message
    for prefix in ("evaluator", "online_config"):
        assert record[f"{prefix}_client_token"] not in message


def write_halt(state: Path) -> None:
    (state / "phase0").mkdir(parents=True, exist_ok=True)
    (state / "phase0" / guards.HALT_NAME).write_text(
        json.dumps({"reason": "message content in aws/spans"})
    )


def test_discovery_refuses_while_a_halt_is_recorded(state):
    seed_state()
    write_halt(state)
    session = FakeDiscoverySession(FakeEvaluations())
    with pytest.raises(guards.TargetMismatch, match="message content in aws/spans"):
        run_discovery(session)
    assert session.cfn.calls == [] and session.evaluations.calls == []
    assert not (state / "discovery-ids.json").exists()


def test_main_refuses_discovery_before_any_aws_call_while_a_halt_is_recorded(state, monkeypatch):
    for name, value in VALUES.items():
        monkeypatch.setenv(name, value)
    seed_state()
    write_halt(state)
    sessions: list[RecordingSession] = []

    def session():
        sessions.append(RecordingSession(rehearsal_runtime()))
        return sessions[-1]

    monkeypatch.setattr(deploy.boto3, "Session", session)
    with pytest.raises(guards.TargetMismatch, match="HALT"):
        deploy.main(["discovery", "--service-name", SERVICE])
    assert sessions == []


@pytest.mark.parametrize(
    "service",
    [
        "ae_e1234.DEFAULT",
        "agenteats_dba_agent.DEFAULT",
        "agenteats_mee_other.DEFAULT",
        "svc",
        "ae_e1234.agenteats_mee.DEFAULT",
        "xagenteats_mee.DEFAULT",
    ],
)
def test_discovery_refuses_a_service_that_is_not_the_experiment_runtime(state, service):
    seed_state()
    session = FakeDiscoverySession(FakeEvaluations())
    with pytest.raises(guards.TargetMismatch, match=re.escape("'agenteats_mee.'")):
        deploy.discovery(session, service)
    assert session.cfn.calls == [] and session.evaluations.calls == []
    assert not (state / "discovery-ids.json").exists()


class FakeStackSession:
    def __init__(self, cfn):
        self.cfn = cfn

    def client(self, name):
        return {"cloudformation": self.cfn}[name]


def parameter(arguments: dict, key: str) -> str:
    return {item["ParameterKey"]: item["ParameterValue"] for item in arguments["Parameters"]}[key]


def mutating(cfn) -> list[tuple[str, str]]:
    return [call for call in cfn.calls if call[0] in ("create", "update")]


def test_runtime_refuses_an_empty_image_when_the_live_stack_has_a_runtime(state):
    cfn = FakeCloudFormation(exists=True, outputs={"RuntimeArn": RUNTIME_ARN})
    assert not (state / "runtime-outputs.json").exists()
    for argv in (["runtime"], ["runtime", "--preflight-minutes", "30"]):
        with pytest.raises(guards.TargetMismatch, match=re.escape('--image-uri "$MEE_IMAGE_URI"')):
            deploy.run_runtime(FakeStackSession(cfn), VALUES, deploy.parse(argv))
    assert mutating(cfn) == []


def test_runtime_refuses_an_empty_image_even_when_the_local_file_lacks_the_runtime(state):
    seed_state()
    cfn = FakeCloudFormation(exists=True, outputs={"RuntimeArn": RUNTIME_ARN})
    with pytest.raises(guards.TargetMismatch):
        deploy.run_runtime(FakeStackSession(cfn), VALUES, deploy.parse(["runtime"]))
    assert mutating(cfn) == []


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("Throttling", "Rate exceeded"),
        ("AccessDenied", "Stack with id dat432-mee-runtime does not exist"),
    ],
)
def test_runtime_propagates_a_describe_error_that_is_not_a_missing_stack(state, code, message):
    class Failing(FakeCloudFormation):
        def describe_stacks(self, StackName):
            if not self.calls:
                self.calls.append(("describe", StackName))
                raise client_error(code, message, "DescribeStacks")
            return super().describe_stacks(StackName)

    cfn = Failing(exists=True)
    with pytest.raises(ClientError, match=code):
        deploy.run_runtime(FakeStackSession(cfn), VALUES, deploy.parse(["runtime"]))
    assert mutating(cfn) == []


def test_runtime_allows_an_empty_image_when_the_live_stack_has_no_runtime(state):
    cfn = FakeCloudFormation(exists=True, outputs={"UserPoolId": "pool-1"})
    deploy.run_runtime(FakeStackSession(cfn), VALUES, deploy.parse(["runtime"]))
    assert parameter(cfn.arguments["update"], "ImageUri") == ""


def test_runtime_ignores_a_stale_local_runtime_when_the_stack_is_gone(state):
    seed_state(RuntimeArn=RUNTIME_ARN)
    cfn = FakeCloudFormation(exists=False)
    deploy.run_runtime(FakeStackSession(cfn), VALUES, deploy.parse(["runtime"]))
    assert parameter(cfn.arguments["create"], "ImageUri") == ""


def test_runtime_deploys_without_an_image_only_before_the_runtime_exists(state):
    cfn = FakeCloudFormation(exists=False)
    deploy.run_runtime(FakeStackSession(cfn), VALUES, deploy.parse(["runtime"]))
    assert parameter(cfn.arguments["create"], "ImageUri") == ""
    argv = ["runtime", "--image-uri", IMAGE, "--preflight-minutes", "30"]
    deploy.run_runtime(FakeStackSession(cfn), VALUES, deploy.parse(argv))
    assert parameter(cfn.arguments["update"], "ImageUri") == IMAGE


def test_participant_keeps_the_password_local(state):
    pool_name = "dat432-mee-runtime-participants"

    class Cognito:
        class exceptions:
            class UsernameExistsException(Exception):
                pass

        calls = []

        def describe_user_pool(self, **arguments):
            return {"UserPool": {"Name": pool_name}}

        def admin_create_user(self, **arguments):
            raise self.exceptions.UsernameExistsException

        def admin_set_user_password(self, **arguments):
            self.calls.append(arguments)

    cognito = Cognito()
    deploy.write_state("runtime-outputs.json", {"UserPoolId": "pool-1"})
    deploy.participant(type("Session", (), {"client": lambda self, name: cognito})())
    saved = deploy.read_state("participant.json")
    assert (
        saved["username"] == "mee-participant" and saved["password"] == cognito.calls[0]["Password"]
    )
    assert (state / "participant.json").stat().st_mode & 0o777 == 0o600


def test_participant_refuses_a_pool_that_is_not_the_experiments(state):
    calls = []

    class Cognito:
        def describe_user_pool(self, **arguments):
            return {"UserPool": {"Name": "eval-skills-e1234-users"}}

        def __getattr__(self, name):
            return lambda **arguments: calls.append(name)

    deploy.write_state("runtime-outputs.json", {"UserPoolId": "pool-1"})
    session = type("Session", (), {"client": lambda self, name: Cognito()})()
    with pytest.raises(guards.TargetMismatch, match="User pool name"):
        deploy.participant(session)
    assert calls == [] and not (state / "participant.json").exists()


def test_main_refuses_before_any_command_when_the_caller_account_differs(monkeypatch):
    for name, value in VALUES.items():
        monkeypatch.setenv(name, value)
    ran = []

    class Session:
        region_name = "us-east-1"

        def client(self, name):
            return type(
                "Sts", (), {"get_caller_identity": lambda self: {"Account": "210987654321"}}
            )()

    monkeypatch.setattr(deploy.boto3, "Session", Session)
    monkeypatch.setitem(deploy.COMMANDS, "archive", lambda *args: ran.append(args))
    with pytest.raises(guards.TargetMismatch, match="Caller account"):
        deploy.main(["archive"])
    assert ran == []


def test_main_refuses_another_region(monkeypatch):
    for name, value in VALUES.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(
        deploy.boto3, "Session", lambda: type("S", (), {"region_name": "us-west-2"})()
    )
    with pytest.raises(guards.TargetMismatch, match="Region"):
        deploy.main(["check"])


class RecordingSession:
    """Answers the read-only target checks and records every call; any other call fails."""

    region_name = "us-east-1"

    def __init__(self, runtime: dict):
        self.calls: list[tuple[str, str]] = []
        self.answers = {
            "get_caller_identity": {"Account": ACCOUNT, "Arn": MAINTAINER_SESSION},
            "get_role": {"Role": {"Arn": VALUES["MEE_MAINTAINER_ROLE_ARN"]}},
            "get_agent_runtime": runtime,
            "get_gateway": GATEWAY,
        }

    def client(self, service: str):
        session = self

        class Client:
            def __getattr__(self, method: str):
                def call(**_arguments):
                    session.calls.append((service, method))
                    if method not in session.answers:
                        raise AssertionError(f"{service}.{method} ran after a target mismatch")
                    return session.answers[method]

                return call

        return Client()


@pytest.mark.parametrize(
    "argv",
    [
        ["archive"],
        ["runtime", "--image-uri", IMAGE],
        ["cedar"],
        ["participant"],
        ["discovery", "--service-name", SERVICE],
    ],
    ids=lambda argv: argv[0],
)
def test_main_stops_before_the_command_when_a_rehearsal_target_differs(argv, state, monkeypatch):
    for name, value in VALUES.items():
        monkeypatch.setenv(name, value)
    seed_state()
    other_cluster = VALUES["MEE_CLUSTER_ARN"].replace("e1234", "e9999")
    session = RecordingSession(rehearsal_runtime(AURORA_CLUSTER_ARN=other_cluster))
    monkeypatch.setattr(deploy.boto3, "Session", lambda: session)
    with pytest.raises(guards.TargetMismatch, match="MEE_CLUSTER_ARN"):
        deploy.main(argv)
    assert session.calls == [
        ("sts", "get_caller_identity"),
        ("iam", "get_role"),
        ("bedrock-agentcore-control", "get_agent_runtime"),
        ("bedrock-agentcore-control", "get_gateway"),
    ]


class FakeBucket:
    def __init__(self, corrupt: bool = False, logging: dict | None = None):
        self.corrupt, self.puts, self.objects = corrupt, [], {}
        self.logging = (
            {"TargetBucket": "dat432-mee-archive-logs-x", "TargetPrefix": "archive/"}
            if logging is None
            else logging
        )

    def get_bucket_logging(self, Bucket):
        assert Bucket == "dat432-mee-archive-x"
        return {"LoggingEnabled": self.logging} if self.logging else {}

    def put_object(self, **arguments):
        self.puts.append(arguments)
        self.objects[arguments["Key"]] = arguments["Body"]

    def get_object(self, Bucket, Key):
        body = self.objects[Key] + (b"x" if self.corrupt else b"")
        return {"Body": type("Body", (), {"read": lambda self: body})()}


class FakeArchiveSession:
    def __init__(self, bucket):
        self.bucket = bucket
        self.cfn = FakeCloudFormation(
            exists=False,
            outputs={
                "ArchiveBucket": "dat432-mee-archive-x",
                "ArchiveKeyArn": "arn:k",
                "AccessLogsBucket": "dat432-mee-archive-logs-x",
            },
        )

    def client(self, name):
        return {"cloudformation": self.cfn, "s3": self.bucket}[name]


def test_archive_probes_the_bucket_with_its_key_and_records_the_result(state):
    bucket = FakeBucket()
    deploy.run_archive(FakeArchiveSession(bucket), VALUES, None)
    (put,) = bucket.puts
    assert put["Key"] == "phase0/_probe.json" and put["Bucket"] == "dat432-mee-archive-x"
    assert put["ServerSideEncryption"] == "aws:kms" and put["SSEKMSKeyId"] == "arn:k"
    assert deploy.read_state("archive-outputs.json")["probe"] == "ok"


@pytest.mark.parametrize(
    "logging",
    [{}, {"TargetBucket": "someone-elses-bucket", "TargetPrefix": "archive/"}],
    ids=["not-logging", "other-target"],
)
def test_archive_fails_and_records_nothing_when_it_does_not_log_to_its_log_bucket(state, logging):
    with pytest.raises(deploy.UnprovenDeployment, match="LoggingConfiguration"):
        deploy.run_archive(FakeArchiveSession(FakeBucket(logging=logging)), VALUES, None)
    assert not (state / "archive-outputs.json").exists()


def test_archive_fails_and_records_nothing_when_the_probe_reads_back_other_bytes(state):
    with pytest.raises(deploy.UnprovenDeployment, match="different bytes"):
        deploy.run_archive(FakeArchiveSession(FakeBucket(corrupt=True)), VALUES, None)
    assert not (state / "archive-outputs.json").exists()


@pytest.mark.parametrize(
    ("arn", "role_arn", "match"),
    [
        (
            f"arn:aws:sts::{ACCOUNT}:assumed-role/Other/s",
            f"arn:aws:iam::{ACCOUNT}:role/Other",
            "MEE_MAINTAINER_ROLE_ARN",
        ),
        (
            f"arn:aws:sts::{ACCOUNT}:assumed-role/Admin/s",
            f"arn:aws:iam::{ACCOUNT}:role/other-path/Admin",
            "MEE_MAINTAINER_ROLE_ARN",
        ),
        (f"arn:aws:iam::{ACCOUNT}:user/me", "", "assumed-role"),
    ],
    ids=["other-role", "other-path", "not-assumed"],
)
def test_main_refuses_a_caller_that_is_not_the_maintainer_role_before_any_stack_call(
    monkeypatch, arn, role_arn, match
):
    for name, value in VALUES.items():
        monkeypatch.setenv(name, value)
    cfn = FakeCloudFormation(exists=False)

    class Session:
        region_name = "us-east-1"

        def client(self, name):
            sts = type(
                "Sts", (), {"get_caller_identity": lambda self: {"Account": ACCOUNT, "Arn": arn}}
            )()
            iam = type(
                "Iam", (), {"get_role": lambda self, RoleName: {"Role": {"Arn": role_arn}}}
            )()
            return {"sts": sts, "iam": iam, "cloudformation": cfn}[name]

    monkeypatch.setattr(deploy.boto3, "Session", Session)
    with pytest.raises(guards.TargetMismatch, match=match):
        deploy.main(["archive"])
    assert cfn.calls == []


def test_discovery_refuses_a_bucket_or_log_group_that_is_not_the_experiments(state):
    for runtime, archive in [
        ({}, {"ArchiveBucket": "eval-skills-e1234-assets"}),
        ({"RuntimeLogGroup": "/aws/bedrock-agentcore/runtimes/ae_e1234-abc-DEFAULT"}, {}),
    ]:
        seed_state(**runtime)
        if archive:
            deploy.write_state("archive-outputs.json", {"ArchiveKeyArn": "arn:k2"} | archive)
        session = FakeDiscoverySession(FakeEvaluations())
        with pytest.raises(guards.TargetMismatch):
            deploy.discovery(session, SERVICE)
        assert session.cfn.calls == [] and session.evaluations.calls == []
