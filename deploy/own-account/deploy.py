#!/usr/bin/env python3
"""Deploy DAT432, Build eval-driven skills for Aurora PostgreSQL operations, in your own account.

Subcommands: check, publish, deploy, status, teardown. ``--dry-run`` prints every AWS call and
makes none; ``deploy --dry-run`` still builds the assets locally, in a throwaway directory.
"""

import argparse
import shlex
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import aws
import build
import patching
import preflight
import record
from botocore.exceptions import BotoCoreError, ClientError

TEARDOWN_HELP = (
    "delete the stack, then list what a stack delete leaves behind (the ECR repository, the "
    "results bucket and key, the Logs resource policy, the Aurora log group and the assets "
    "bucket); "
    "with --delete-bucket also remove all of those, except an assets bucket this tool did not "
    "create"
)


class UsageError(Exception):
    """The command line cannot be honoured as given (exit code 2)."""


def parser() -> argparse.ArgumentParser:
    """The command line: five subcommands sharing one set of options."""
    root = argparse.ArgumentParser(description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)
    for name, text in (
        ("check", "preflight checks; creates missing service-linked roles"),
        ("publish", "build the assets if needed and upload them to a private bucket"),
        ("deploy", "check, build, publish, then create the stack and wait"),
        ("status", "stack status, outputs, bucket and elapsed time"),
        ("teardown", TEARDOWN_HELP),
    ):
        cmd = sub.add_parser(name, help=text, description=text)
        cmd.add_argument("--region", required=True, choices=aws.REGIONS)
        cmd.add_argument("--stack-name", default=aws.DEFAULT_STACK)
        cmd.add_argument("--bucket", help="assets bucket (default: derived from account, Region)")
        cmd.add_argument("--profile", help="boto3 profile name")
        cmd.add_argument("--dry-run", action="store_true", help="print AWS calls, make none")
        if name in ("check", "publish", "deploy"):
            cmd.add_argument("--repo-url", help="repository URL (default: origin)")
            cmd.add_argument("--source-revision", help="full commit SHA (default: HEAD)")
            cmd.add_argument("--assets-dir", type=Path, help="where assets are built")
        if name == "teardown":
            cmd.add_argument(
                "--delete-bucket",
                action="store_true",
                help="also remove what outlives the stack, and the assets bucket",
            )
            cmd.add_argument("--yes", action="store_true", help="skip the confirmation")
    return root


class Timer:
    """Print the seconds each named step takes and the total at the end."""

    def __init__(self) -> None:
        self.total = time.monotonic()

    def run(self, name: str, started: float) -> None:
        """Print a finished step."""
        print(f"{name}: {time.monotonic() - started:.1f} s", flush=True)

    def finish(self) -> None:
        """Print the elapsed time since the timer was created."""
        print(f"total: {time.monotonic() - self.total:.1f} s")


def stdin_is_terminal() -> bool:
    """Whether a person can answer a prompt."""
    return sys.stdin.isatty()


def revision_for(args: argparse.Namespace) -> str:
    """The commit to deploy: ``--source-revision`` or HEAD."""
    return str(args.source_revision or build.head_revision())


def cache_dir_for(args: argparse.Namespace) -> Path:
    """``--assets-dir`` or ``<checkout>/.local/own-account/<region>/assets``."""
    if args.assets_dir:
        return Path(args.assets_dir)
    return Path(build.REPO / record.LOCAL_STATE_DIR / str(args.region) / "assets")


def make_aws(args: argparse.Namespace) -> aws.Aws:
    """An ``Aws`` for the chosen Region, profile and dry-run setting."""
    return aws.Aws(args.region, args.profile, dry_run=args.dry_run)


def run_check(args: argparse.Namespace, client: aws.Aws) -> str:
    """Run local and AWS checks, print them and return the account ID.

    Raises:
        aws.AwsError: At least one check failed.
    """
    url = args.repo_url or preflight.origin_url()
    findings = preflight.local_findings(build.REPO, revision_for(args), url, dry_run=args.dry_run)
    remote, account = aws.check_aws(client, args.stack_name)
    remote.append(patching.check_launch_patching(client))
    if not aws.print_findings(findings + remote):
        raise aws.AwsError("preflight failed; fix the lines marked FAIL and run again")
    return account


@contextmanager
def assets_for(args: argparse.Namespace, timer: Timer) -> Iterator[tuple[Path, dict[str, str]]]:
    """Yield the asset directory and pins: a clean cached build, or a fresh one.

    A directory built from a dirty tree is never reused. A dry run that has no clean cache
    builds in a throwaway directory that is removed afterwards, so it cannot poison the cache.
    """
    revision = revision_for(args)
    directory = cache_dir_for(args)
    pins = build.read_pins(directory, revision)
    if pins is not None:
        print(f"using the assets already built for {revision[:12]} in {directory}")
        yield directory, pins
        return
    dirty = bool(build.dirty_paths())
    started = time.monotonic()
    if args.dry_run and not args.assets_dir:
        with tempfile.TemporaryDirectory(prefix="own-account-dry-run-") as scratch:
            built, _ = build.build_assets(Path(scratch), revision, dirty=True)
            timer.run("build", started)
            yield Path(scratch), built
        return
    built, _ = build.build_assets(directory, revision, dirty=dirty or args.dry_run)
    timer.run("build", started)
    yield directory, built


def publish(
    args: argparse.Namespace, client: aws.Aws, account: str, timer: Timer
) -> tuple[str, str, dict[str, str]]:
    """Build if needed and upload; return bucket, prefix and pins."""
    revision = revision_for(args)
    bucket = (
        aws.validated_bucket(args.bucket) if args.bucket else aws.bucket_name(account, args.region)
    )
    prefix = f"releases/{revision}/"
    with assets_for(args, timer) as (directory, pins):
        started = time.monotonic()
        aws.ensure_bucket(client, bucket, revision)
        files = [
            path
            for path in directory.iterdir()
            if path.is_file() and path.name not in (build.PINS_FILE, build.MARKER)
        ]
        aws.upload_assets(client, bucket, prefix, files)
        timer.run("upload", started)
    return bucket, prefix, pins


def account_of(client: aws.Aws) -> str:
    """The caller's account ID (a placeholder in a dry run)."""
    return str(client.identity()["Account"])


def command_deploy(args: argparse.Namespace) -> None:
    """check, build, publish and create the stack."""
    timer = Timer()
    client = make_aws(args)
    started = time.monotonic()
    account = run_check(args, client)
    timer.run("check", started)
    bucket, prefix, pins = publish(args, client, account, timer)
    started = time.monotonic()
    print(f"creating stack {args.stack_name}")
    aws.deploy_stack(
        client,
        args.stack_name,
        bucket,
        prefix,
        pins,
        revision=revision_for(args),
        record_path=record.record_path(build.REPO, args.region),
        diagnose=lambda workshop_id: patching.host_reboot_note(client, workshop_id),
    )
    timer.run("stack", started)
    timer.finish()


def command_status(args: argparse.Namespace) -> None:
    """Print stack status, output names, bucket presence and elapsed time."""
    client = make_aws(args)
    bucket = args.bucket or aws.bucket_name(account_of(client), args.region)
    info = aws.stack_status(client, args.stack_name, bucket)
    print(f"stack {args.stack_name}: {info['stack']}")
    print(f"outputs: {', '.join(info['outputs']) or 'none'}")
    print(f"bucket {bucket}: {'present' if info['bucket'] else 'absent'}")
    if info["elapsed_seconds"] is not None:
        print(f"elapsed since creation: {info['elapsed_seconds'] / 60:.1f} min")


def rerun_command(args: argparse.Namespace) -> str:
    """The teardown command that also removes what outlives the stack."""
    parts = [
        "python",
        "deploy/own-account/deploy.py",
        "teardown",
        "--region",
        args.region,
        "--stack-name",
        args.stack_name,
    ]
    for flag, value in (("--bucket", args.bucket), ("--profile", args.profile)):
        if value:
            parts += [flag, value]
    return shlex.join([*parts, "--delete-bucket"])


def stored_record(args: argparse.Namespace) -> record.StackRecord | None:
    """The record deploy saved for this stack, if it is for this stack."""
    try:
        found = record.load_record(record.record_path(build.REPO, args.region))
    except ValueError as error:
        raise aws.AwsError(str(error)) from error
    if found and (found.stack_name, found.region) == (args.stack_name, args.region):
        return found
    return None


def command_teardown(args: argparse.Namespace) -> None:
    """Delete the stack; remove or list what it leaves behind; optionally drop the bucket."""
    if not (args.yes or args.dry_run) and not stdin_is_terminal():
        raise UsageError("teardown needs a confirmation and stdin is not a terminal; pass --yes")
    client = make_aws(args)
    bucket = args.bucket or aws.bucket_name(account_of(client), args.region)
    if not (args.yes or args.dry_run):
        answer = input(f"Delete stack {args.stack_name} in {args.region}? Type its name: ")
        if answer.strip() != args.stack_name:
            raise aws.AwsError("confirmation did not match; nothing was deleted")
    started = time.monotonic()
    lines = aws.teardown(
        client,
        args.stack_name,
        bucket,
        delete_bucket=args.delete_bucket,
        record=stored_record(args),
        rerun=rerun_command(args),
    )
    for line in lines:
        print(f"  {line}")
    if args.delete_bucket and not args.dry_run:
        record.record_path(build.REPO, args.region).unlink(missing_ok=True)
    print(f"teardown: {time.monotonic() - started:.1f} s")


def command_publish(args: argparse.Namespace) -> None:
    """Preflight, build if needed and upload."""
    timer = Timer()
    client = make_aws(args)
    account = run_check(args, client)
    bucket, prefix, _ = publish(args, client, account, timer)
    print(f"published to s3://{bucket}/{prefix}")


def command_check(args: argparse.Namespace) -> None:
    """Preflight only."""
    run_check(args, make_aws(args))
    print("all checks passed")


COMMANDS = {
    "check": command_check,
    "publish": command_publish,
    "deploy": command_deploy,
    "status": command_status,
    "teardown": command_teardown,
}


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point; returns the process exit code (1 refusal, 2 usage, 130 interrupted)."""
    args = parser().parse_args(argv)
    try:
        COMMANDS[args.command](args)
    except UsageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(
            "\ninterrupted. A stack that was already created keeps going in CloudFormation; run "
            f"`python deploy/own-account/deploy.py status --region {args.region} "
            f"--stack-name {args.stack_name}` to see it.",
            file=sys.stderr,
        )
        return 130
    except (aws.AwsError, build.BuildError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except ClientError as error:
        print(f"error: AWS refused the request: {error}", file=sys.stderr)
        return 1
    except BotoCoreError as error:
        print(f"error: {error}; check your credentials and --profile", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
