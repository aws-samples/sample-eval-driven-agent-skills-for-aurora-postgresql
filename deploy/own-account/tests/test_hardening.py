"""Reviewer-driven behaviours: waits, rollback, records, teardown semantics, bucket safety."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aws
import build
import pytest
from aws import Aws, AwsError
from fakes import FakeSession, client_error
from record import StackRecord, load_record, record_path, save_record

import deploy

STACK = "eval-skills-own-account"
STACK_ID = (
    "arn:aws:cloudformation:us-east-1:123456789012:stack/s/9f3c1a2b-0000-4000-8000-000000000000"
)
PINS = {name: "x" for name in build.PIN_NAMES}
GONE = client_error("ValidationException", "Stack with id eval-skills-own-account does not exist")


class Clock:
    """A clock that only moves when the fake sleep is called."""

    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def __call__(self) -> float:
        return self.now


def make(responses: dict | None = None, *, dry_run: bool = False, clock: Clock | None = None):
    session = FakeSession(responses)
    clock = clock or Clock()
    lines: list[str] = []
    client = Aws(
        "us-east-1",
        None,
        dry_run=dry_run,
        session_factory=session,
        say=lines.append,
        sleep=clock.sleep,
        clock=clock,
    )
    return client, session, lines


def stack_with(statuses: list[str]) -> Any:
    """describe_stacks answering each status in turn, then the last one forever."""
    remaining = list(statuses)

    def describe(**kw: Any) -> dict:
        status = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        return {"Stacks": [{"StackId": STACK_ID, "StackStatus": status, "Outputs": []}]}

    return describe


# -- 3. rollback states are not terminal ---------------------------------------------------


def test_rollback_in_progress_keeps_waiting_until_rollback_complete() -> None:
    describe = stack_with(
        ["CREATE_IN_PROGRESS", "ROLLBACK_IN_PROGRESS", "ROLLBACK_IN_PROGRESS", "ROLLBACK_COMPLETE"]
    )
    client, session, _ = make(
        {
            ("cloudformation", "describe_stacks"): describe,
            ("cloudformation", "describe_stack_events"): {"StackEvents": []},
        }
    )
    status = aws.wait_for_stack(client, STACK, "CREATE_COMPLETE", 120)
    assert status == "ROLLBACK_COMPLETE"
    polls = [m for _, m in session.operations() if m == "describe_stacks"]
    assert len(polls) == 4


@pytest.mark.parametrize("final", ["CREATE_FAILED", "ROLLBACK_FAILED", "CREATE_COMPLETE"])
def test_terminal_create_states_end_the_wait(final: str) -> None:
    client, _, _ = make(
        {
            ("cloudformation", "describe_stacks"): stack_with(["CREATE_IN_PROGRESS", final]),
            ("cloudformation", "describe_stack_events"): {"StackEvents": []},
        }
    )
    assert aws.wait_for_stack(client, STACK, "CREATE_COMPLETE", 120) == final


def test_delete_waits_through_in_progress_and_stops_at_delete_failed() -> None:
    client, _, _ = make(
        {
            ("cloudformation", "describe_stacks"): stack_with(
                ["DELETE_IN_PROGRESS", "DELETE_FAILED"]
            ),
            ("cloudformation", "describe_stack_events"): {"StackEvents": []},
        }
    )
    assert aws.wait_for_stack(client, STACK, "DELETE_COMPLETE", 60) == "DELETE_FAILED"


# -- wait deadline -----------------------------------------------------------------------


def test_the_create_wait_gives_up_after_its_deadline_and_says_the_stack_keeps_going() -> None:
    client, _, _ = make(
        {
            ("cloudformation", "describe_stacks"): stack_with(["CREATE_IN_PROGRESS"]),
            ("cloudformation", "describe_stack_events"): {"StackEvents": []},
        }
    )
    with pytest.raises(AwsError, match=r"still CREATE_IN_PROGRESS after 120 minutes.*status"):
        aws.wait_for_stack(client, STACK, "CREATE_COMPLETE", aws.CREATE_TIMEOUT_MINUTES)


def test_the_default_deadlines_are_120_and_60_minutes() -> None:
    assert (aws.CREATE_TIMEOUT_MINUTES, aws.DELETE_TIMEOUT_MINUTES) == (120, 60)


def test_ctrl_c_exits_130_and_says_the_stack_keeps_going(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def interrupted(args: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setitem(deploy.COMMANDS, "deploy", interrupted)
    code = deploy.main(["deploy", "--region", "us-west-2", "--stack-name", "mine"])
    err = capsys.readouterr().err
    assert code == 130
    assert "keeps going" in err
    assert "status --region us-west-2 --stack-name mine" in err


# -- nested failure reasons ----------------------------------------------------------------


def test_a_nested_stack_failure_is_followed_to_its_first_real_reason() -> None:
    nested_arn = "arn:aws:cloudformation:us-east-1:1:stack/db/11111111-2222-3333-4444-555555555555"
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    parent = [
        {
            "EventId": "p1",
            "Timestamp": t0,
            "LogicalResourceId": "DatabaseStack",
            "ResourceStatus": "CREATE_FAILED",
            "ResourceStatusReason": f"Embedded stack {nested_arn} was not successfully created: "
            "The following resource(s) failed to create: [DatabaseCluster].",
        }
    ]
    page_one = {
        "StackEvents": [
            {
                "EventId": "n3",
                "Timestamp": t0,
                "LogicalResourceId": "Other",
                "ResourceStatus": "CREATE_FAILED",
                "ResourceStatusReason": "Resource creation cancelled",
            }
        ],
        "NextToken": "more",
    }
    page_two = {
        "StackEvents": [
            {
                "EventId": "n1",
                "Timestamp": t0,
                "LogicalResourceId": "DatabaseCluster",
                "ResourceStatus": "CREATE_FAILED",
                "ResourceStatusReason": "DB engine version 18.4 not supported in this Region",
            }
        ]
    }

    def events(**kw: Any) -> dict:
        if kw["StackName"] == nested_arn:
            return page_two if kw.get("NextToken") == "more" else page_one
        return {"StackEvents": parent}

    client, _, _ = make({("cloudformation", "describe_stack_events"): events})
    failures = aws.failed_resources(client, STACK)
    assert failures == [
        "DatabaseStack > DatabaseCluster: DB engine version 18.4 not supported in this Region"
    ]


# -- delete_objects errors -------------------------------------------------------------------


def test_empty_bucket_raises_when_delete_objects_reports_errors() -> None:
    client, _, _ = make(
        {
            ("s3", "list_object_versions"): {"Versions": [{"Key": "k", "VersionId": "v"}]},
            ("s3", "delete_objects"): {"Errors": [{"Key": "k", "Code": "AccessDenied"}]},
        }
    )
    with pytest.raises(AwsError, match=r"k: AccessDenied"):
        aws.empty_bucket(client, "bkt")


# -- service-linked roles -------------------------------------------------------------------


def test_an_existing_service_linked_role_is_not_created_again() -> None:
    client, session, _ = make()
    findings = aws.check_service_linked_roles(client)
    assert [f.status for f in findings] == ["ok"] * 3
    assert "create_service_linked_role" not in [m for _, m in session.operations()]
    assert {p["RoleName"] for s, m, p in session.log if m == "get_role"} == {
        "AWSServiceRoleForRDS",
        "AWSServiceRoleForCloudFrontVPCOrigin",
        "AWSServiceRoleForCloudWatchApplicationSignals",
    }


def test_an_absent_role_is_created_and_denial_fails_with_the_permission_to_add() -> None:
    absent = client_error("NoSuchEntity")
    client, session, _ = make({("iam", "get_role"): absent})
    assert {f.status for f in aws.check_service_linked_roles(client)} == {"ok"}
    assert len([m for _, m in session.operations() if m == "create_service_linked_role"]) == 3
    client, _, _ = make(
        {
            ("iam", "get_role"): absent,
            ("iam", "create_service_linked_role"): client_error("AccessDenied"),
        }
    )
    findings = aws.check_service_linked_roles(client)
    assert {f.status for f in findings} == {"fail"}
    assert "iam:CreateServiceLinkedRole" in findings[0].detail


def test_a_denied_get_role_is_only_a_warning() -> None:
    client, _, _ = make({("iam", "get_role"): client_error("AccessDenied")})
    assert {f.status for f in aws.check_service_linked_roles(client)} == {"warn"}


# -- bucket safety --------------------------------------------------------------------------


def _blocked(**flags: bool) -> dict:
    settings = dict.fromkeys(
        ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"), True
    )
    settings.update(flags)
    return {"PublicAccessBlockConfiguration": settings}


def test_an_existing_bucket_is_verified_and_its_policy_is_never_overwritten() -> None:
    client, session, _ = make({("s3", "get_public_access_block"): _blocked()})
    assert aws.ensure_bucket(client, "mine", "r" * 40) is False
    ops = [m for _, m in session.operations()]
    assert "get_public_access_block" in ops
    assert not [m for m in ops if m.startswith("put_") or m == "create_bucket"]


def test_an_existing_bucket_without_full_public_access_block_is_refused() -> None:
    for answer in (
        _blocked(BlockPublicPolicy=False),
        client_error("NoSuchPublicAccessBlockConfiguration"),
    ):
        client, session, _ = make({("s3", "get_public_access_block"): answer})
        with pytest.raises(AwsError, match="Block Public Access"):
            aws.ensure_bucket(client, "mine", "r" * 40)
        assert "put_bucket_policy" not in [m for _, m in session.operations()]


def test_a_new_bucket_gets_the_full_configuration() -> None:
    client, session, _ = make({("s3", "head_bucket"): client_error("404")})
    assert aws.ensure_bucket(client, "new", "r" * 40) is True
    ops = [m for _, m in session.operations()]
    for expected in (
        "create_bucket",
        "put_public_access_block",
        "put_bucket_encryption",
        "put_bucket_policy",
        "put_bucket_tagging",
    ):
        assert expected in ops


def test_the_bucket_policy_denies_every_non_tls_request_on_both_resources() -> None:
    policy = aws.tls_only_policy("bkt")
    (statement,) = policy["Statement"]
    assert statement["Effect"] == "Deny"
    assert statement["Principal"] == "*"
    assert statement["Action"] == "s3:*"
    assert statement["Resource"] == ["arn:aws:s3:::bkt", "arn:aws:s3:::bkt/*"]
    assert statement["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}


# -- parameters -----------------------------------------------------------------------------


def test_create_stack_parameters_are_all_declared_by_the_parent_template() -> None:
    template = build.load_template(build.TEMPLATES / "eval-skills-main.yml")
    declared = set(template["Parameters"])
    passed = {p["ParameterKey"] for p in aws.stack_parameters("b", "releases/r/", PINS)}
    assert passed <= declared
    required = {k for k, v in template["Parameters"].items() if "Default" not in v}
    assert required <= passed


# -- 4. stack record and 5. teardown semantics ----------------------------------------------------


def record(**retained: Any) -> StackRecord:
    return StackRecord(
        stack_id=STACK_ID,
        workshop_id="e9f3c1a2b",
        stack_name=STACK,
        region="us-east-1",
        bucket="bkt",
        prefix="releases/r/",
        revision="r" * 40,
        retained={
            "repositories": ["repo-1"],
            "keys": ["key-1"],
            "buckets": ["results-1"],
            "log_group": "/aws/rds/cluster/eval-skills-e9f3c1a2b/postgresql",
            "policy_name": "TransactionSearchXRayAccess-e9f3c1a2b",
            **retained,
        },
    )


def gone_responses() -> dict:
    return {
        ("cloudformation", "describe_stacks"): GONE,
        ("s3", "list_object_versions"): {},
        ("s3", "get_bucket_tagging"): {"TagSet": [aws.BUCKET_TAG]},
    }


def test_the_record_round_trips_and_names_the_per_region_file(tmp_path: Path) -> None:
    path = record_path(tmp_path, "us-west-2")
    assert path == tmp_path / ".local/own-account/us-west-2/stack.json"
    assert load_record(path) is None
    save_record(record(), path)
    assert load_record(path) == record()
    assert set(json.loads(path.read_text())) >= {
        "stack_id",
        "workshop_id",
        "stack_name",
        "bucket",
        "prefix",
        "revision",
        "retained",
    }


def test_deploy_records_the_stack_right_after_create_and_the_retained_names_after(
    tmp_path: Path,
) -> None:
    responses = tree_responses_for_record()
    client, _, _ = make(responses)
    path = tmp_path / "stack.json"
    aws.deploy_stack(client, STACK, "bkt", "releases/r/", PINS, revision="r" * 40, record_path=path)
    saved = load_record(path)
    assert saved is not None
    assert saved.stack_id == STACK_ID
    assert saved.workshop_id == "e9f3c1a2b"
    assert (saved.bucket, saved.prefix, saved.revision) == ("bkt", "releases/r/", "r" * 40)
    assert saved.retained["repositories"] == ["repo-1"]
    assert saved.retained["buckets"] == ["results-1"]
    assert saved.retained["keys"] == ["key-1"]
    assert saved.retained["policy_name"] == "TransactionSearchXRayAccess-e9f3c1a2b"
    assert saved.retained["log_group"] == "/aws/rds/cluster/eval-skills-e9f3c1a2b/postgresql"


def tree_responses_for_record() -> dict:
    resources = {
        STACK: [("CodeEditorStack", "AWS::CloudFormation::Stack", "editor")],
        "editor": [
            ("LiveAgentStack", "AWS::CloudFormation::Stack", "agent"),
            ("EvaluationsStack", "AWS::CloudFormation::Stack", "evals"),
        ],
        "agent": [("Images", "AWS::ECR::Repository", "repo-1")],
        "evals": [
            ("ResultsKey", "AWS::KMS::Key", "key-1"),
            ("ResultsBucket", "AWS::S3::Bucket", "results-1"),
        ],
    }

    def listing(**kw: Any) -> dict:
        return {
            "StackResourceSummaries": [
                {"LogicalResourceId": a, "ResourceType": b, "PhysicalResourceId": c}
                for a, b, c in resources[kw["StackName"]]
            ]
        }

    return {
        ("cloudformation", "create_stack"): {"StackId": STACK_ID},
        ("cloudformation", "describe_stacks"): stack_with(["CREATE_COMPLETE"]),
        ("cloudformation", "describe_stack_events"): {"StackEvents": []},
        ("cloudformation", "list_stack_resources"): listing,
    }


def test_a_gone_stack_with_a_record_still_removes_what_was_recorded() -> None:
    client, session, _ = make(gone_responses())
    out = aws.teardown(client, STACK, "bkt", delete_bucket=True, record=record(), rerun="cmd")
    calls = {m: p for s, m, p in session.log}
    ops = [m for _, m in session.operations()]
    assert "delete_stack" not in ops
    assert calls["delete_repository"] == {"repositoryName": "repo-1", "force": True}
    assert calls["schedule_key_deletion"]["KeyId"] == "key-1"
    assert calls["delete_resource_policy"] == {
        "policyName": "TransactionSearchXRayAccess-e9f3c1a2b"
    }
    assert "delete_log_group" in ops
    assert [p["Bucket"] for s, m, p in session.log if m == "delete_bucket"] == ["results-1", "bkt"]
    assert not any("could not resolve" in line for line in out)


def test_a_gone_stack_without_a_record_reports_what_it_cannot_resolve_and_does_the_bucket() -> None:
    client, session, _ = make(gone_responses())
    out = aws.teardown(client, STACK, "bkt", delete_bucket=True, record=None, rerun="cmd")
    ops = [m for _, m in session.operations()]
    assert "delete_repository" not in ops
    assert "delete_resource_policy" not in ops
    assert [p["Bucket"] for s, m, p in session.log if m == "delete_bucket"] == ["bkt"]
    text = "\n".join(out)
    assert "could not resolve" in text
    assert "ECR repository" in text


def test_without_delete_bucket_teardown_only_lists_what_outlives_the_stack() -> None:
    client, session, _ = make(gone_responses())
    cmd = "deploy.py teardown --region us-east-1 --delete-bucket"
    out = aws.teardown(client, STACK, "bkt", delete_bucket=False, record=record(), rerun=cmd)
    ops = [m for _, m in session.operations()]
    for removal in (
        "delete_repository",
        "schedule_key_deletion",
        "delete_resource_policy",
        "delete_log_group",
        "delete_bucket",
        "delete_objects",
    ):
        assert removal not in ops
    text = "\n".join(out)
    for listed in (
        "repo-1",
        "results-1",
        "key-1",
        "TransactionSearchXRayAccess-e9f3c1a2b",
        "/aws/rds/cluster/eval-skills-e9f3c1a2b/postgresql",
        "bkt",
        cmd,
    ):
        assert listed in text


def test_with_delete_bucket_teardown_removes_everything_it_listed() -> None:
    client, session, _ = make(gone_responses())
    aws.teardown(client, STACK, "bkt", delete_bucket=True, record=record(), rerun="cmd")
    ops = [m for _, m in session.operations()]
    for removal in (
        "delete_repository",
        "schedule_key_deletion",
        "delete_resource_policy",
        "delete_log_group",
        "delete_bucket",
    ):
        assert removal in ops


@pytest.mark.parametrize(
    "tags", [client_error("NoSuchTagSet"), {"TagSet": [{"Key": "Workshop", "Value": "another"}]}]
)
def test_teardown_never_touches_a_bucket_the_tool_did_not_create(tags: Any) -> None:
    """``--bucket`` may name a team's own bucket, whose other objects must survive."""
    responses = {
        **gone_responses(),
        ("s3", "get_bucket_tagging"): tags,
        ("s3", "list_object_versions"): {"Versions": [{"Key": "backup.dump", "VersionId": "1"}]},
    }
    client, session, _ = make(responses)
    kept = record(buckets=[])
    out = aws.teardown(client, STACK, "team-bucket", delete_bucket=True, record=kept)
    touched = [m for _, m, p in session.log if p.get("Bucket") == "team-bucket"]
    assert touched == ["get_bucket_tagging"]
    assert any("team-bucket: left as it is" in line for line in out)


def test_a_second_deploy_keeps_what_the_first_left_for_the_teardown(tmp_path: Path) -> None:
    path = tmp_path / "stack.json"
    save_record(record(repositories=["old-repo"], keys=[], buckets=[]), path)
    client, _, _ = make(tree_responses_for_record())
    aws.deploy_stack(client, STACK, "bkt", "releases/r/", PINS, record_path=path)
    saved = load_record(path)
    assert saved is not None and saved.retained["repositories"] == ["repo-1"]
    client, session, _ = make(gone_responses())
    listed = aws.teardown(client, STACK, "bkt", delete_bucket=False, record=saved, rerun="cmd")
    assert "ECR repository old-repo" in listed and "ECR repository repo-1" in listed
    aws.teardown(client, STACK, "bkt", delete_bucket=True, record=saved)
    removed = [p["repositoryName"] for _, m, p in session.log if m == "delete_repository"]
    assert removed == ["repo-1", "old-repo"]


def test_the_teardown_help_matches_the_two_paths() -> None:
    text = deploy.parser().format_help()
    sub = next(a for a in deploy.parser()._actions if hasattr(a, "choices") and a.choices)
    help_text = sub.choices["teardown"].format_help()
    assert "outlive" in help_text
    assert "--delete-bucket" in help_text
    assert text


def test_teardown_without_a_terminal_and_without_yes_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setattr(deploy, "stdin_is_terminal", lambda: False)
    monkeypatch.setattr(deploy, "make_aws", lambda args: pytest.fail("must not reach AWS"))
    assert deploy.main(["teardown", "--region", "us-east-1"]) == 2
    assert "pass --yes" in capsys.readouterr().err


# -- 2. dry run must not poison the cache ------------------------------------------------------


def test_assets_built_from_a_dirty_tree_are_never_reused(tmp_path: Path) -> None:
    revision = "d" * 40
    launcher = "editor-launcher-0123456789abcdef.zip"
    for name in build.expected_assets(revision, launcher):
        (tmp_path / name).write_bytes(b"x")
    pins = {**PINS, "SourceRevision": revision, "EditorLauncherArchiveName": launcher}
    build.write_pins(tmp_path, pins)
    build.write_marker(tmp_path, dirty=False)
    assert build.read_pins(tmp_path, revision) is not None
    build.write_marker(tmp_path, dirty=True)
    assert build.read_pins(tmp_path, revision) is None


def test_a_dry_run_builds_in_a_throwaway_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build, "REPO", tmp_path)
    monkeypatch.setattr(build, "head_revision", lambda repo=None: "d" * 40)
    monkeypatch.setattr(build, "read_pins", lambda directory, revision: None)
    monkeypatch.setattr(build, "dirty_paths", lambda repo=None: ["dirty.txt"])
    seen: list[Path] = []

    def fake_build(directory: Path, revision: str, **kw: Any) -> tuple[dict, dict]:
        seen.append(directory)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "marker").write_text("x")
        return PINS, {}

    monkeypatch.setattr(build, "build_assets", fake_build)
    args = deploy.parser().parse_args(["deploy", "--region", "us-east-1", "--dry-run"])
    with deploy.assets_for(args, deploy.Timer()) as (directory, _):
        assert directory.exists()
        assert not str(directory).startswith(str(tmp_path / ".local"))
    assert not directory.exists()
    assert not (tmp_path / ".local").exists()


def test_a_dry_run_into_an_explicit_assets_dir_marks_it_dirty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build, "REPO", tmp_path)
    monkeypatch.setattr(build, "head_revision", lambda repo=None: "d" * 40)
    monkeypatch.setattr(build, "read_pins", lambda directory, revision: None)
    monkeypatch.setattr(build, "dirty_paths", lambda repo=None: [])
    calls: list[dict[str, Any]] = []

    def fake_build(directory: Path, revision: str, **kw: Any) -> tuple[dict, dict]:
        calls.append({"directory": directory, **kw})
        return PINS, {}

    monkeypatch.setattr(build, "build_assets", fake_build)
    explicit = tmp_path / "explicit"
    args = deploy.parser().parse_args(
        ["deploy", "--region", "us-east-1", "--dry-run", "--assets-dir", str(explicit)]
    )
    with deploy.assets_for(args, deploy.Timer()) as (directory, _):
        assert directory == explicit
    assert calls == [{"directory": explicit, "dirty": True}]


def test_a_real_run_builds_into_the_cache_and_records_whether_the_tree_was_dirty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build, "REPO", tmp_path)
    monkeypatch.setattr(build, "head_revision", lambda repo=None: "d" * 40)
    monkeypatch.setattr(build, "read_pins", lambda directory, revision: None)
    monkeypatch.setattr(build, "dirty_paths", lambda repo=None: [])
    flags: list[bool] = []

    def fake_build(directory: Path, revision: str, **kw: Any) -> tuple[dict, dict]:
        flags.append(kw["dirty"])
        return PINS, {}

    monkeypatch.setattr(build, "build_assets", fake_build)
    args = deploy.parser().parse_args(["deploy", "--region", "us-east-1"])
    with deploy.assets_for(args, deploy.Timer()) as (directory, _):
        assert directory == tmp_path / ".local/own-account/us-east-1/assets"
    assert flags == [False]


# -- diagnostics environment ---------------------------------------------------------------


def probe(version=(3, 13), strands="1.51.0", missing=()):
    return lambda python: {"version": list(version), "strands": strands, "missing": list(missing)}


def test_the_diagnostics_interpreter_must_be_313_with_the_pinned_packages() -> None:
    import preflight

    install = "-m pip install -r deploy/own-account/requirements.txt"
    ok = preflight.diagnostics_finding("/py", probe(), pin="1.51.0")
    assert ok.status == "ok"
    for bad in (
        probe(version=(3, 12)),
        probe(missing=["pgparse"]),
        probe(strands="1.50.0"),
        probe(strands=None, missing=["strands"]),
    ):
        found = preflight.diagnostics_finding("/py", bad, pin="1.51.0")
        assert found.status == "fail"
        assert install in found.detail


def test_requirements_pin_what_the_diagnostics_build_checks() -> None:
    lines = (Path(build.REPO) / "deploy/own-account/requirements.txt").read_text().split()
    lock = (build.REPO / "agents/agentcore-diagnostics/requirements.txt").read_text()
    for name in ("strands-agents", "pgparse", "sqlparse"):
        pin = next(word for word in lines if word.lower().startswith(name + "=="))
        assert f"\n{pin} " in lock or f"\n{pin}\n" in lock, pin
