"""The AWS layer against a scripted fake session; no network, no credentials."""

import hashlib
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aws
import pytest
from aws import Aws, AwsError
from fakes import FakeSession, client_error

STACK_ID = (
    "arn:aws:cloudformation:us-east-1:123456789012:stack/s/9f3c1a2b-0000-4000-8000-000000000000"
)
PINS = {
    "SourceRevision": "a" * 40,
    "SourceArchiveSha256": "b" * 64,
    "InfrastructureRevision": "c" * 64,
    "DiagnosticsCodeSha256": "A" * 43 + "=",
    "ExecutorCodeSha256": "A" * 43 + "=",
    "EditorLauncherArchiveName": "editor-launcher-0123456789abcdef.zip",
    "EditorLauncherCodeSha256": "A" * 43 + "=",
}


def make(responses: dict | None = None, region: str = "us-east-1", dry_run: bool = False):
    session = FakeSession(responses)
    lines: list[str] = []
    client = Aws(
        region,
        "p",
        dry_run=dry_run,
        session_factory=session,
        say=lines.append,
        sleep=lambda seconds: None,
    )
    return client, session, lines


def test_bucket_name_rule_and_length() -> None:
    assert aws.bucket_name("123456789012", "us-west-2") == (
        "eval-skills-own-account-123456789012-us-west-2"
    )
    assert len(aws.bucket_name("123456789012", "us-west-2")) <= 63
    for bad in ("Upper", "a" * 64, "ab", "x..y", "-lead"):
        with pytest.raises(AwsError, match="not a valid S3 name"):
            aws.validated_bucket(bad)


def test_only_the_two_regions_are_accepted() -> None:
    with pytest.raises(AwsError, match="us-east-1, us-west-2"):
        Aws("eu-west-1")


def test_workshop_id_is_e_plus_the_uuid_head() -> None:
    assert aws.workshop_id(STACK_ID) == "e9f3c1a2b"
    with pytest.raises(AwsError, match="stack UUID"):
        aws.workshop_id("arn:aws:cloudformation:us-east-1:1:stack/s/nope")


def test_the_parent_url_uses_the_regions_s3_host() -> None:
    assert aws.parent_template_url("b", "us-east-1", "releases/x/") == (
        "https://b.s3.amazonaws.com/releases/x/eval-skills-main.yml"
    )
    assert aws.parent_template_url("b", "us-west-2", "releases/x/") == (
        "https://b.s3.us-west-2.amazonaws.com/releases/x/eval-skills-main.yml"
    )


def test_stack_parameters_carry_the_location_archive_and_six_pins() -> None:
    parameters = aws.stack_parameters("bkt", "releases/r/", PINS)
    keys = [p["ParameterKey"] for p in parameters]
    assert keys[:3] == ["AssetsBucketName", "AssetsBucketPrefix", "SourceArchiveName"]
    assert keys[3:] == list(PINS)
    assert (
        dict((p["ParameterKey"], p["ParameterValue"]) for p in parameters)["AssetsBucketPrefix"]
        == "releases/r/"
    )


def test_create_stack_sends_the_capabilities_and_parameters() -> None:
    client, session, _ = make(
        {
            ("cloudformation", "describe_stacks"): {
                "Stacks": [{"StackStatus": "CREATE_COMPLETE", "Outputs": []}]
            },
            ("cloudformation", "describe_stack_events"): {"StackEvents": []},
        }
    )
    aws.deploy_stack(client, "stk", "bkt", "releases/r/", PINS)
    call = next(p for s, m, p in session.log if m == "create_stack")
    assert call["StackName"] == "stk"
    assert call["Capabilities"] == [
        "CAPABILITY_IAM",
        "CAPABILITY_NAMED_IAM",
        "CAPABILITY_AUTO_EXPAND",
    ]
    assert call["TemplateURL"] == "https://bkt.s3.amazonaws.com/releases/r/eval-skills-main.yml"
    assert {p["ParameterKey"] for p in call["Parameters"]} >= set(PINS)


def test_a_failed_stack_lists_the_failed_resources() -> None:
    event = {
        "EventId": "1",
        "Timestamp": datetime.now(UTC),
        "LogicalResourceId": "DatabaseStack",
        "ResourceStatus": "CREATE_FAILED",
        "ResourceStatusReason": "quota",
    }
    client, _, _ = make(
        {
            ("cloudformation", "describe_stacks"): {
                "Stacks": [{"StackStatus": "ROLLBACK_COMPLETE"}]
            },
            ("cloudformation", "describe_stack_events"): {"StackEvents": [event]},
        }
    )
    with pytest.raises(AwsError, match="DatabaseStack: quota"):
        aws.deploy_stack(client, "stk", "bkt", "p/", PINS)


def test_events_print_once_and_the_password_never() -> None:
    now = datetime.now(UTC)
    first = {"EventId": "1", "Timestamp": now, "LogicalResourceId": "A", "ResourceStatus": "X"}
    second = {
        "EventId": "2",
        "Timestamp": now + timedelta(seconds=1),
        "LogicalResourceId": "B",
        "ResourceStatus": "Y",
        "ResourceStatusReason": "why",
    }
    calls = {"n": 0}

    def status() -> str:
        calls["n"] += 1
        return "CREATE_IN_PROGRESS" if calls["n"] == 1 else "CREATE_COMPLETE"

    events = iter([[first], [second, first]])
    client, _, lines = make(
        {
            ("cloudformation", "describe_stacks"): lambda **kw: {
                "Stacks": [
                    {
                        "StackStatus": status(),
                        "Outputs": [
                            {"OutputKey": "AgentEatsURL", "OutputValue": "https://x"},
                            {"OutputKey": "AgentEatsPassword", "OutputValue": "hunter2"},
                        ],
                    }
                ]
            },
            ("cloudformation", "describe_stack_events"): lambda **kw: {"StackEvents": next(events)},
        }
    )
    aws.deploy_stack(client, "stk", "bkt", "p/", PINS)
    text = "\n".join(lines)
    assert text.count(" A X") == 1
    assert "B Y: why" in text
    assert "https://x" in text
    assert "hunter2" not in text
    assert "AgentEatsPassword: read it from" in text


def test_the_bucket_is_created_private_in_the_stacks_region() -> None:
    client, session, _ = make({("s3", "head_bucket"): client_error("404")}, region="us-west-2")
    aws.ensure_bucket(client, "bkt", "r" * 40)
    ops = session.operations()
    assert ops[:2] == [("s3", "head_bucket"), ("s3", "create_bucket")]
    created = next(p for s, m, p in session.log if m == "create_bucket")
    assert created["CreateBucketConfiguration"] == {"LocationConstraint": "us-west-2"}
    block = next(p for s, m, p in session.log if m == "put_public_access_block")
    assert all(block["PublicAccessBlockConfiguration"].values())
    assert len(block["PublicAccessBlockConfiguration"]) == 4
    encryption = next(p for s, m, p in session.log if m == "put_bucket_encryption")
    assert "AES256" in str(encryption)
    policy = next(p for s, m, p in session.log if m == "put_bucket_policy")["Policy"]
    assert '"aws:SecureTransport": "false"' in policy
    assert "put_bucket_versioning" not in [m for _, m in ops]


def test_us_east_1_sends_no_location_constraint() -> None:
    client, session, _ = make({("s3", "head_bucket"): client_error("404")})
    aws.ensure_bucket(client, "bkt", "r" * 40)
    created = next(p for s, m, p in session.log if m == "create_bucket")
    assert "CreateBucketConfiguration" not in created


def test_upload_sets_content_types_and_verifies_each_object(tmp_path: Path) -> None:
    files = {"a.yml": b"y", "b.json": b"{}", "c.zip": b"z", "README.md": b"m"}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    stored: dict[str, bytes] = {}

    def put(**kw):
        stored[kw["Key"]] = kw["Body"]
        return {}

    def get(**kw):
        return {"Body": io.BytesIO(stored[kw["Key"]])}

    client, session, _ = make({("s3", "put_object"): put, ("s3", "get_object"): get})
    aws.upload_assets(client, "bkt", "releases/r/", [tmp_path / n for n in files])
    types = {p["Key"]: p["ContentType"] for s, m, p in session.log if m == "put_object"}
    assert types == {
        "releases/r/README.md": "text/markdown",
        "releases/r/a.yml": "application/x-yaml",
        "releases/r/b.json": "application/json",
        "releases/r/c.zip": "application/zip",
    }


def test_a_read_back_mismatch_stops_the_upload(tmp_path: Path) -> None:
    (tmp_path / "a.zip").write_bytes(b"real")
    client, _, _ = make({("s3", "get_object"): lambda **kw: {"Body": io.BytesIO(b"corrupt")}})
    with pytest.raises(AwsError, match="does not match"):
        aws.upload_assets(client, "bkt", "p/", [tmp_path / "a.zip"])
    assert hashlib.sha256(b"real").hexdigest() != hashlib.sha256(b"corrupt").hexdigest()


def test_model_access_fails_only_on_a_clear_no() -> None:
    client, _, _ = make(
        {
            ("bedrock", "get_foundation_model_availability"): {
                "authorizationStatus": "NOT_AUTHORIZED"
            }
        }
    )
    assert {f.status for f in aws.check_models(client)} == {"fail"}
    client, session, _ = make(
        {("bedrock", "get_foundation_model_availability"): client_error("ValidationException")}
    )
    assert {f.status for f in aws.check_models(client)} == {"warn"}
    assert session.log[0][2]["modelId"] == "anthropic.claude-opus-5"


def test_an_existing_stack_is_refused() -> None:
    client, _, _ = make(
        {("cloudformation", "describe_stacks"): {"Stacks": [{"StackStatus": "CREATE_COMPLETE"}]}}
    )
    assert aws.check_stack_absent(client, "s").status == "fail"
    client, _, _ = make(
        {
            ("cloudformation", "describe_stacks"): client_error(
                "ValidationException", "Stack with id s does not exist"
            )
        }
    )
    assert aws.check_stack_absent(client, "s").status == "ok"


def test_status_reports_stack_bucket_and_elapsed() -> None:
    created = datetime.now(UTC) - timedelta(minutes=10)
    client, _, _ = make(
        {
            ("cloudformation", "describe_stacks"): {
                "Stacks": [
                    {
                        "StackStatus": "CREATE_COMPLETE",
                        "CreationTime": created,
                        "Outputs": [{"OutputKey": "CodeEditorURL", "OutputValue": "u"}],
                    }
                ]
            }
        }
    )
    info = aws.stack_status(client, "s", "b")
    assert info["stack"] == "CREATE_COMPLETE"
    assert info["outputs"] == ["CodeEditorURL"]
    assert info["bucket"] is True
    assert 590 < info["elapsed_seconds"] < 700


def tree_responses() -> dict:
    """A parent with a code editor stack holding the live agent, evaluations and database."""
    resources = {
        "eval-skills-own-account": [
            ("DatabaseStack", "AWS::CloudFormation::Stack", "db-stack"),
            ("CodeEditorStack", "AWS::CloudFormation::Stack", "editor-stack"),
        ],
        "db-stack": [("DatabaseCluster", "AWS::RDS::DBCluster", "eval-skills-e9f3c1a2b")],
        "editor-stack": [
            ("LiveAgentStack", "AWS::CloudFormation::Stack", "agent-stack"),
            ("EvaluationsStack", "AWS::CloudFormation::Stack", "eval-stack"),
        ],
        "agent-stack": [
            ("Images", "AWS::ECR::Repository", "repo-1"),
            ("LogsKey", "AWS::KMS::Key", "deleted-with-stack"),
        ],
        "eval-stack": [
            ("ResultsKey", "AWS::KMS::Key", "key-1"),
            ("ResultsBucket", "AWS::S3::Bucket", "results-1"),
        ],
    }

    def listing(**kw):
        return {
            "StackResourceSummaries": [
                {"LogicalResourceId": a, "ResourceType": b, "PhysicalResourceId": c}
                for a, b, c in resources[kw["StackName"]]
            ]
        }

    return {
        ("cloudformation", "describe_stacks"): lambda **kw: {"Stacks": [{"StackId": STACK_ID}]},
        ("cloudformation", "list_stack_resources"): listing,
        ("s3", "list_object_versions"): {"Versions": [{"Key": "k", "VersionId": "v"}]},
        ("s3", "get_bucket_tagging"): {"TagSet": [aws.BUCKET_TAG]},
    }


def test_teardown_resolves_first_then_deletes_then_cleans_up() -> None:
    responses = tree_responses()
    statuses = iter(["DELETE_IN_PROGRESS"])

    def describe(**kw):
        try:
            return {"Stacks": [{"StackId": STACK_ID, "StackStatus": next(statuses)}]}
        except StopIteration:
            raise client_error("ValidationException", "Stack does not exist") from None

    responses[("cloudformation", "describe_stacks")] = describe
    responses[("cloudformation", "describe_stack_events")] = {"StackEvents": []}
    client, session, _ = make(responses)
    lines = aws.teardown(client, "eval-skills-own-account", "bkt", delete_bucket=True)
    ops = session.operations()
    assert ops.index(("cloudformation", "list_stack_resources")) < ops.index(
        ("cloudformation", "delete_stack")
    )
    assert ops.index(("cloudformation", "delete_stack")) < ops.index(("ecr", "delete_repository"))
    repo = next(p for s, m, p in session.log if m == "delete_repository")
    assert repo == {"repositoryName": "repo-1", "force": True}
    key = next(p for s, m, p in session.log if m == "schedule_key_deletion")
    assert key == {"KeyId": "key-1", "PendingWindowInDays": 7}
    assert next(p for s, m, p in session.log if m == "delete_resource_policy") == {
        "policyName": "TransactionSearchXRayAccess-e9f3c1a2b"
    }
    assert next(p for s, m, p in session.log if m == "delete_log_group") == {
        "logGroupName": "/aws/rds/cluster/eval-skills-e9f3c1a2b/postgresql"
    }
    deleted = [p["Bucket"] for s, m, p in session.log if m == "delete_bucket"]
    assert deleted == ["results-1", "bkt"]
    assert not any("deleted-with-stack" in str(call) for call in session.log)
    assert "Transaction Search" in lines[-1]


def _gone_after_delete():
    calls = {"n": 0}

    def describe(**kw):
        calls["n"] += 1
        if calls["n"] > 1:
            raise client_error("ValidationException", "Stack does not exist")
        return {"Stacks": [{"StackId": STACK_ID, "StackStatus": "DELETE_IN_PROGRESS"}]}

    return describe


def test_a_failed_delete_stops_before_removing_anything_else() -> None:
    responses = tree_responses()
    responses[("cloudformation", "describe_stacks")] = lambda **kw: {
        "Stacks": [{"StackId": STACK_ID, "StackStatus": "DELETE_FAILED"}]
    }
    responses[("cloudformation", "describe_stack_events")] = {
        "StackEvents": [
            {
                "EventId": "1",
                "Timestamp": datetime.now(UTC),
                "LogicalResourceId": "Vpc",
                "ResourceStatus": "DELETE_FAILED",
                "ResourceStatusReason": "dependency",
            }
        ]
    }
    client, session, _ = make(responses)
    with pytest.raises(AwsError, match="Vpc: dependency"):
        aws.teardown(client, "eval-skills-own-account", "bkt", delete_bucket=True)
    assert "delete_repository" not in [m for _, m in session.operations()]
    assert "delete_bucket" not in [m for _, m in session.operations()]


def test_already_removed_retained_resources_are_not_errors() -> None:
    responses = tree_responses()
    responses[("cloudformation", "describe_stacks")] = _gone_after_delete()
    responses[("cloudformation", "describe_stack_events")] = {"StackEvents": []}
    responses[("ecr", "delete_repository")] = client_error("RepositoryNotFoundException")
    responses[("kms", "schedule_key_deletion")] = client_error("KMSInvalidStateException")
    responses[("logs", "delete_resource_policy")] = client_error("ResourceNotFoundException")
    responses[("logs", "delete_log_group")] = client_error("ResourceNotFoundException")
    client, _, _ = make(responses)
    lines = aws.teardown(client, "eval-skills-own-account", "bkt", delete_bucket=True)
    assert any("already gone" in line for line in lines)
    assert any("already pending" in line for line in lines)


def test_a_dry_run_prints_every_call_and_makes_none() -> None:
    client, session, lines = make(dry_run=True)
    aws.check_aws(client, "stk")
    aws.ensure_bucket(client, "bkt", "r" * 40)
    aws.teardown(client, "stk", "bkt", delete_bucket=True)
    aws.deploy_stack(client, "stk", "bkt", "p/", PINS)
    assert session.log == []
    assert session.created == []
    printed = "\n".join(lines)
    for call in (
        "sts.get_caller_identity",
        "iam.create_service_linked_role",
        "s3.create_bucket",
        "cloudformation.create_stack",
        "cloudformation.delete_stack",
    ):
        assert call in printed
