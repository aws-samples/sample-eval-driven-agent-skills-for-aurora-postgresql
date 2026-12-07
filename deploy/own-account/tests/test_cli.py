"""Preflight refusals and command wiring, with real git in a scratch repository."""

import contextlib
import subprocess
from pathlib import Path

import aws
import build
import preflight
import pytest
from fakes import FakeSession, client_error

import deploy

PINS = {name: "x" for name in build.PIN_NAMES}


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A clone whose origin is a local bare repository, with one pushed commit."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    seed = tmp_path / "seed"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    (seed / "a.txt").write_text("a")
    git(seed, "add", "a.txt")
    git(seed, "commit", "-q", "-m", "one")
    git(seed, "remote", "add", "origin", str(origin))
    git(seed, "push", "-q", "origin", "main")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    monkeypatch.setattr(build, "REPO", clone)
    return clone


def finding(findings: list[aws.Finding], name: str) -> aws.Finding:
    return next(item for item in findings if item.name == name)


def test_a_clean_published_checkout_passes(checkout: Path) -> None:
    head = build.head_revision(checkout)
    url = preflight.origin_url(checkout)
    findings = preflight.tree_finding(checkout, head, "fail")
    findings.append(preflight.fetchable_finding(checkout, head, url))
    assert {item.status for item in findings} == {"ok"}


def test_a_dirty_tree_is_refused_naming_the_files(checkout: Path) -> None:
    (checkout / "scratch.txt").write_text("x")
    found = finding(
        preflight.tree_finding(checkout, build.head_revision(checkout), "fail"), "clean tree"
    )
    assert found.status == "fail"
    assert "commit or remove changes: scratch.txt" in found.detail


def test_a_dry_run_downgrades_state_a_real_run_would_refuse(checkout: Path) -> None:
    (checkout / "scratch.txt").write_text("x")
    url = preflight.origin_url(checkout)
    findings = preflight.local_findings(checkout, build.head_revision(checkout), url, dry_run=True)
    assert finding(findings, "clean tree").status == "warn"


def test_a_revision_other_than_head_is_refused(checkout: Path) -> None:
    git(checkout, "commit", "-q", "--allow-empty", "-m", "two")
    older = git(checkout, "rev-parse", "HEAD~1")
    found = finding(preflight.tree_finding(checkout, older, "fail"), "revision")
    assert found.status == "fail"
    assert f"git checkout {older}" in found.detail


def test_an_unknown_revision_is_refused(checkout: Path) -> None:
    url = preflight.origin_url(checkout)
    found = preflight.fetchable_finding(checkout, "f" * 40, url)
    assert found.status == "fail"
    assert "unknown to this checkout" in found.detail


def test_an_unpushed_commit_is_a_warning(checkout: Path) -> None:
    git(checkout, "commit", "-q", "--allow-empty", "-m", "local only")
    head = build.head_revision(checkout)
    found = preflight.fetchable_finding(checkout, head, preflight.origin_url(checkout))
    assert found.status == "warn"
    assert "is not on the remote" in found.detail


def test_a_pushed_ancestor_of_a_remote_branch_is_reachable(checkout: Path) -> None:
    older = build.head_revision(checkout)
    git(checkout, "commit", "-q", "--allow-empty", "-m", "two")
    git(checkout, "push", "-q", "origin", "HEAD:main")
    found = preflight.fetchable_finding(checkout, older, preflight.origin_url(checkout))
    assert found.status == "ok"
    assert found.name == "revision reachable on the remote"
    assert git(checkout, "for-each-ref", "refs/own-account-check") == ""


def test_the_remote_is_read_without_credentials_or_prompts(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[list[str], dict | None]] = []
    real = build.run

    def spy(command, env=None):
        seen.append((list(command), env))
        return real(command, env)

    monkeypatch.setattr(build, "run", spy)
    head = build.head_revision(checkout)
    preflight.fetchable_finding(checkout, head, preflight.origin_url(checkout))
    remote = [c for c in seen if "ls-remote" in c[0]]
    assert remote
    assert "credential.helper=" in remote[0][0]
    assert remote[0][1] == {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": ""}


def test_an_unreadable_remote_is_a_warning(checkout: Path, tmp_path: Path) -> None:
    head = build.head_revision(checkout)
    found = preflight.fetchable_finding(checkout, head, str(tmp_path / "missing.git"))
    assert found.status == "warn"
    assert "not readable without sign-in" in found.detail


@pytest.mark.parametrize(
    "url",
    [
        "github.com:aws-samples/repo.git",
        "ssh://github.com/aws-samples/repo.git",
        "http://example.com/repo.git",
        "git://example.com/repo.git",
    ],
)
def test_a_remote_an_ssh_key_or_cleartext_login_could_open_is_a_warning(
    checkout: Path, url: str
) -> None:
    head = build.head_revision(checkout)
    found = preflight.fetchable_finding(checkout, head, url)
    assert found.status == "warn"
    assert "https://" in found.detail


def test_anonymous_urls_are_https_file_or_local_paths(tmp_path: Path) -> None:
    assert preflight.anonymous_url("https://github.com/aws-samples/repo.git")
    assert preflight.anonymous_url(f"file://{tmp_path}")
    assert preflight.anonymous_url(str(tmp_path))
    assert not preflight.anonymous_url("github.com:aws-samples/repo.git")


def test_missing_tools_are_reported() -> None:
    findings = preflight.tool_findings(which=lambda name: None if name == "zip" else "/bin/" + name)
    assert finding(findings, "tool zip").status == "fail"
    assert finding(findings, "tool git").status == "ok"


def fake_aws(args, responses=None):
    session = FakeSession(responses)
    return aws.Aws(
        args.region,
        args.profile,
        dry_run=args.dry_run,
        session_factory=session,
        say=print,
        sleep=lambda s: None,
    ), session


def test_deploy_refuses_a_dirty_tree_with_exit_one(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    (checkout / "scratch.txt").write_text("x")
    session = FakeSession(
        {
            ("sts", "get_caller_identity"): {"Account": "123456789012", "Arn": "arn:x"},
            ("cloudformation", "describe_stacks"): client_error(
                "ValidationException", "does not exist"
            ),
        }
    )
    monkeypatch.setattr(
        deploy, "make_aws", lambda args: aws.Aws(args.region, None, session_factory=session)
    )
    code = deploy.main(["deploy", "--region", "us-east-1"])
    captured = capsys.readouterr()
    assert code == 1
    assert "commit or remove changes" in captured.out
    assert "preflight failed" in captured.err
    assert "create_stack" not in [m for _, m in session.operations()]


def test_a_dry_run_builds_prints_the_calls_and_creates_nothing(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, tmp_path: Path
) -> None:
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "eval-skills-main.yml").write_text("x")
    built: list[Path] = []

    def fake_build(directory, revision, **kwargs):
        built.append(directory)
        return PINS, {}

    monkeypatch.setattr(build, "build_assets", fake_build)
    monkeypatch.setattr(deploy.build, "read_pins", lambda directory, revision: None)
    monkeypatch.setattr(preflight, "tool_findings", lambda: [])
    code = deploy.main(
        ["deploy", "--region", "us-west-2", "--dry-run", "--assets-dir", str(assets)]
    )
    captured = capsys.readouterr()
    out = captured.out
    assert code == 0, captured.err + out
    assert built == [assets]
    for call in (
        "sts.get_caller_identity",
        "s3.create_bucket",
        "s3.put_object",
        "cloudformation.create_stack",
    ):
        assert call in out
    assert "LocationConstraint" in out


def test_status_and_teardown_need_a_region() -> None:
    for command in ("status", "teardown", "deploy", "check", "publish"):
        with pytest.raises(SystemExit) as raised:
            deploy.parser().parse_args([command])
        assert raised.value.code == 2


def test_teardown_confirms_by_typing_the_stack_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    session = FakeSession({("sts", "get_caller_identity"): {"Account": "123456789012", "Arn": "a"}})
    monkeypatch.setattr(
        deploy, "make_aws", lambda args: aws.Aws(args.region, None, session_factory=session)
    )
    monkeypatch.setattr(deploy, "stdin_is_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "wrong")
    assert deploy.main(["teardown", "--region", "us-east-1"]) == 1
    assert "nothing was deleted" in capsys.readouterr().err
    assert "delete_stack" not in [m for _, m in session.operations()]


def test_a_bad_bucket_name_is_refused(monkeypatch: pytest.MonkeyPatch, capsys, tmp_path) -> None:
    monkeypatch.setattr(deploy, "run_check", lambda args, client: "123456789012")

    @contextlib.contextmanager
    def fake_assets(args, timer):
        yield tmp_path, PINS

    monkeypatch.setattr(deploy, "assets_for", fake_assets)
    code = deploy.main(["publish", "--region", "us-east-1", "--bucket", "BAD_NAME", "--dry-run"])
    assert code == 1
    assert "not a valid S3 name" in capsys.readouterr().err
