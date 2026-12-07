#!/usr/bin/env python3
# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "boto3==1.43.67",
#     "botocore==1.43.67",
#     "s3transfer==0.19.2",
# ]
# ///
"""Record, and read back, whether a DAT432 event box is ready for the day.

The box records itself: the sign-in association runs ``--record`` once AgentEats is
signed in, and a bootstrap or sign-in failure runs ``--record --failed REASON``, each
detached and capped so it can never hold provisioning. A record holds its UTC time, one
line per check and a final verdict: ``READY FOR LAB 1``, or the first check that failed
or warned. It goes to ``/var/lib/eval-skills/readiness.json`` (root only, never shown to
participants) and to CloudWatch Logs, ``/aws/eval-skills/readiness``, one stream per
instance.

From a laptop, with an event account's Ops credentials:

    uv run scripts/event_readiness.py                    # the latest record
    uv run scripts/event_readiness.py --live             # record again on the box (SSM)
    uv run scripts/event_readiness.py --accounts DIR     # one row per account file
    uv run scripts/event_readiness.py --accounts DIR --live
    uv run scripts/event_readiness.py --accounts DIR --live --save FILE [--teams CSV]
    uv run scripts/event_readiness.py --recheck FILE [--teams CSV]

``DIR`` holds one ``*.env`` file per account: the facilitator console's Ops-role credential
block pasted as is, then ``printf '\\nAWS_DEFAULT_REGION=<region>\\n' >> FILE`` (the block has no
final newline), each file readable by its owner only.
The files are parsed, never sourced, and the credentials never reach a command line.
Without ``--live`` nothing is written anywhere. ``--live`` runs the same read-only checks
on the box, but only where no lab has a live run: the checks open database sessions, a
temporary replication slot and a database-log line that a lab's agent could see. A box
with a lab in progress is reported and left alone, so during the session, read the
records without ``--live``.

A row that would read ready, in the fleet view and in the single-account form from a laptop, is
also checked through CloudFront with two plain GETs that need no token: AgentEats' ``/login`` (a
redirect to the Cognito sign-in) and the Code Editor's ``/healthz``. Only the domains are kept;
no URL is printed.
Before those probes, the same rows read the account's VPC Block Public Access (two Describe calls,
never a change): a mode other than ``off`` cuts the CloudFront VPC origins of both participant
URLs unless an ``allow-bidirectional`` exclusion covers the host's VPC, so such a row is red.

``--save FILE`` (with ``--accounts``) keeps the run in a file only its owner can read: per
account the ID, Region, row status, verdict, record time, stack status and the CloudFront
hostnames of the storefront and the Code Editor, and nothing else (no credentials, token, URL
or file name). ``--recheck FILE`` reads that file with no AWS credentials, probes the saved
hostnames again exactly as above, and prints the same table. A saved run older than
``--max-age-hours`` reads STALE on every row. ``--save`` creates the file's folder (mode 0700)
before any account is read.

``--teams CSV`` (Workshop Studio's Teams download) works with ``--accounts`` and ``--recheck``.
The CSV holds each team's join URL, so it must be mode 0600 (``chmod 600``), and it is read and
checked before any account is read. Only its "AWS account ID" and "Team name" columns are read; an
account ID that lost its leading zeros is zero-filled to 12 digits. A team whose account is not in
the run reads ``not in this run`` (``not in the saved run`` under ``--recheck``), a team with no
account reads ``no AWS account in the Teams CSV``, and a run account that is not a team reads
``not a team of this event``. A saved run never holds those team rows.

Exit status: 0 when every record is ready (the single-account form: when the record is
ready, a STALE record keeping its status), 1 otherwise, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import math
import os
import platform
import re
import secrets
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

READY = "READY FOR LAB 1"
LOG_GROUP = "/aws/eval-skills/readiness"
RECORD_PATH = Path("/var/lib/eval-skills/readiness.json")
BOOTSTRAP_MARKER = Path("/var/lib/eval-skills/bootstrap-ready")
WORKSHOP = Path("/workshop")
PARTICIPANT = "participant"
PARTICIPANT_HOME = "/home/participant"
DEFAULT_CAP_SECONDS = 180
DEFAULT_MAX_AGE_HOURS = 24.0
MAX_AGE_HOURS = 72.0
MAX_PARALLEL_ACCOUNTS = 8
SSM_WAIT_SECONDS = 420
#: How far back, and through how many pages, a laptop reads the readiness log group.
LOOKBACK_DAYS = 14
MAX_LOG_PAGES = 100
#: How far ahead of the laptop's clock a record may be before it is malformed, not fresh.
FUTURE_SLACK_SECONDS = 300
#: The longest record text a row shows; control characters become spaces.
SHOWN_CHARS = 120
#: Unicode categories never shown: controls, format characters (bidi overrides, zero widths),
#: surrogates, private use and unassigned code points, as DAT410 and DAT416 strip them.
INVISIBLE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})
LOG_PROBE_SECONDS = 90
#: The Runtime platform version every template pins (test_runtime_platform_version.py).
PLATFORM_VERSION = "V1"
#: What a Runtime on another platform needs. A stack update changes it only when the template's
#: value changes, so under a template that already pins V1 it is a no-op.
RUNTIME_FIX = (
    f"Fix: if this Runtime's stack template sets PlatformVersion: {PLATFORM_VERSION}, the Runtime "
    "was changed outside CloudFormation and a stack update will not move it back: ask the "
    "maintainer. If the template has no PlatformVersion, update the stack with "
    "deploy/templates/eval-skills-live-agent.yml; CloudFormation moves the Runtime to "
    f"{PLATFORM_VERSION} in place."
)
#: How run_checks names the Runtime check when it raises or the cap stops it (the shared text).
RUNTIME_UNFINISHED = "AgentCore Runtime platform check did not finish"
#: How the root stack describes itself, to report a stack that never recorded.
STACK_DESCRIPTION = "eval-driven Aurora PostgreSQL"
RECORD_PREFIX = "record: "
SKIPPED_PREFIX = "skipped: "
#: Run states that may have workers, an incident or a comparison: the box is left alone.
#: ``unknown`` is a run whose pointer exists but whose state file does not match it yet.
LIVE_LAB_STATES = frozenset({"started", "incident", "unknown"})
#: The lab numbers a refusal names, the shared "lab in progress (Lab N)" form.
LAB_NUMBERS = {"midweek": 1, "friday": 2, "superbowl": 3}
#: How a lab whose run could not be read is recorded, followed by the exception's name.
UNREADABLE = "unreadable: "
#: The failure path can run before the bootstrap installs Python 3.13, on the AMI's own
#: Python 3.9, so the module avoids ``datetime.UTC`` and other 3.10+ runtime features.
UTC = timezone.utc  # noqa: UP017 - see the comment above
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
#: Credential keys a pasted console block may glue together when it lacks a final newline.
CREDENTIAL_KEYS = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_DEFAULT_REGION",
    "AWS_REGION",
)
ASSIGNMENT = re.compile(
    r"(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\s\"']*)"
)
GLUED = re.compile(r"(?:export)?(" + "|".join(CREDENTIAL_KEYS) + r")=")
ENGINE_DEFAULT = re.compile(
    r"AuroraEngineVersion:\s*\n\s+Type: String\s*\n\s+Default: \"([^\"]+)\""
)
COACH_PIN = re.compile(r"^PINNED_VERSION=\"?([0-9][^\"\s]*)\"?", re.MULTILINE)
#: The editor template, whose Mappings name each Region's pinned image and whose bootstrap names
#: the pinned JDK (test_host_image_pins.py holds them against the other copies).
EDITOR_TEMPLATE = Path("deploy/templates/eval-skills-code-editor.yml")
CORRETTO_RUNTIME_PIN = re.compile(r"^\s+CORRETTO_RUNTIME=(\S+)$", re.MULTILINE)
#: What an AWS Region looks like (``us-east-1``, ``us-gov-west-1``); anything else is never printed.
REGION = re.compile(r"[a-z]{2}(?:-[a-z]+)+-[0-9]{1,2}")
SSM_DONE = frozenset({"Success", "Failed", "Cancelled", "TimedOut", "Undeliverable", "Terminated"})


class UsageError(Exception):
    """A problem with how the script was called; exit status 2."""


class DuplicateKey(ValueError):
    """A key given twice where which value to use is unknown: a credential file's key with two
    values, or a saved run's JSON object with a repeated key."""


class NoEditorInstanceIdOutput(LookupError):
    """The stack's outputs name no editor instance, so no record can be matched to a host."""


class MalformedRecord(ValueError):
    """A readiness record that is not one, or whose time is missing, zone-less or in the future."""


class TooManyLogEvents(RuntimeError):
    """The readiness log group holds more pages than one account's sweep reads."""


# ── Records ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Line:
    """One check's outcome: ``ok``, ``WARN`` or ``FAIL``, its name and what it saw."""

    status: str
    name: str
    detail: str

    def render(self) -> str:
        return f"{self.status:<4} {self.name}: {self.detail}"


def ok(name: str, detail: str) -> Line:
    return Line("ok", name, detail)


def fail(name: str, detail: str) -> Line:
    return Line("FAIL", name, detail)


def verdict(lines: Iterable[Line]) -> str:
    """``READY`` when every line is ok, otherwise the first line that is not."""
    for line in lines:
        if line.status != "ok":
            return f"{line.name}: {line.detail}"
    return READY


def build_record(lines: list[Line], instance_id: str, region: str, now: datetime) -> dict:
    """The record a box writes: its time, instance, every line and the verdict."""
    final = verdict(lines)
    return {
        "recorded_at": now.astimezone(UTC).strftime(TIME_FORMAT),
        "instance_id": instance_id,
        "region": region,
        "lines": [line.render() for line in lines],
        "verdict": final,
        "ready": final == READY,
    }


def record_age_hours(record: dict, now: datetime) -> float:
    """Hours since the record was written.

    Raises:
        MalformedRecord: Its time is missing, not ``YYYY-MM-DDTHH:MM:SSZ``, or in the future.
    """
    try:
        recorded = datetime.strptime(record["recorded_at"], TIME_FORMAT).replace(tzinfo=UTC)
    except (KeyError, TypeError, ValueError) as error:
        raise MalformedRecord("recorded_at") from error
    seconds = (now - recorded).total_seconds()
    if seconds < -FUTURE_SLACK_SECONDS:
        raise MalformedRecord("recorded_at is in the future")
    return max(seconds, 0.0) / 3600


def describe_age(hours: float) -> str:
    """``3d 4h`` or ``26h``: the age a STALE flag names."""
    whole = int(hours)
    return f"{whole // 24}d {whole % 24}h" if whole >= 48 else f"{whole}h"


# ── Credential files ────────────────────────────────────────────────────────


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _split_glued(key: str, value: str) -> list[tuple[str, str]]:
    """Separate a key the console block glued onto the end of a credential value."""
    if not key.startswith("AWS_"):
        return [(key, value)]
    match = GLUED.search(value, 1)
    if match is None:
        return [(key, value)]
    return [(key, value[: match.start()]), *_split_glued(match[1], value[match.end() :])]


def parse_assignments(text: str) -> dict[str, str]:
    """``KEY=value`` assignments, with or without ``export``, quoted or not.

    The text is parsed, never sourced. A console block pasted without its final newline
    and followed by an appended ``AWS_DEFAULT_REGION=...`` line glues the region onto
    the session token; both quoted and unquoted forms are separated again.
    """
    values: dict[str, str] = {}
    for match in ASSIGNMENT.finditer(text):
        for key, value in _split_glued(match[1], _unquote(match[2])):
            value = _unquote(value)
            if key in CREDENTIAL_KEYS and values.get(key, value) != value:
                raise DuplicateKey(key)
            values[key] = value
    return values


def _readable_by_others(path: Path) -> bool:
    return bool(path.stat().st_mode & (stat.S_IRGRP | stat.S_IROTH))


def account_files(folder: Path) -> list[Path]:
    """The folder's ``*.env`` files in name order.

    Raises:
        UsageError: The folder is missing, holds no ``*.env`` file, or one of them is
            readable by group or others, so no account is read.
    """
    if not folder.is_dir():
        raise UsageError(f"{folder} is not a folder")
    files = sorted(folder.glob("*.env"))
    if not files:
        raise UsageError(f"{folder} holds no *.env credential files")
    for path in files:
        if _readable_by_others(path):
            raise UsageError(f"{path} is readable by group or others; run chmod 600 on it")
    return files


# ── The box: running the checks ─────────────────────────────────────────────


def run_command(command: list[str], timeout: float) -> subprocess.CompletedProcess:
    """Run a fixed command; ``TimeoutExpired`` comes back as exit status 124."""
    try:
        return subprocess.run(  # noqa: S603 - fixed argv built in this module, no shell
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", f"timed out after {timeout:.0f} s")


@dataclass
class Box:
    """What every check reads: the box's ``.env``, the cap's deadline and its clients."""

    env: dict[str, str]
    deadline: float
    session: Any
    run: Callable[[list[str], float], subprocess.CompletedProcess] = run_command

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def client(self, service: str) -> Any:
        from botocore.config import Config

        config = Config(connect_timeout=5, read_timeout=15, retries={"max_attempts": 2})
        return self.session.client(service, config=config)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Leave a redirect unfollowed, so its status and ``Location`` come back as answered."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def http_status(url: str, timeout: float, headers: dict | None = None) -> tuple[int, dict]:
    """The status and headers of one local GET, redirects not followed.

    Header names come back lower case: Node writes `location`, and a plain dict of the
    response's headers keeps the sender's case, so a `Location` lookup missed it.
    """
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, headers=headers or {})  # noqa: S310 - fixed local URLs
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as error:
        return error.code, {k.lower(): v for k, v in error.headers.items()}


PG_KEYS = ("PGPORT", "PGDATABASE", "PGUSER", "PGSSLMODE", "PGSSLROOTCERT")


def participant_psql(box: Box, host: str, statements: list[str]) -> subprocess.CompletedProcess:
    """``psql`` as the participant meets it: a stripped shell whose password is ``.pgpass``."""
    command = [
        "/usr/bin/sudo",
        "-u",
        PARTICIPANT,
        "env",
        "-i",
        f"HOME={PARTICIPANT_HOME}",
        "PATH=/usr/bin:/bin",
        f"PGHOST={host}",
        "PGCONNECT_TIMEOUT=15",
        *[f"{key}={box.env[key]}" for key in PG_KEYS if box.env.get(key)],
        "psql",
        "-X",
        "-q",
        "-At",
        "-v",
        "ON_ERROR_STOP=1",
    ]
    for statement in statements:
        command += ["-c", statement]
    return box.run(command, min(45.0, max(box.remaining(), 1.0)))


def _psql_error(result: subprocess.CompletedProcess) -> str:
    text = (result.stderr or result.stdout or "").strip().splitlines()
    return (text[-1] if text else f"exit status {result.returncode}")[:240]


def check_setup(box: Box) -> list[Line]:
    if BOOTSTRAP_MARKER.exists():
        return [ok("setup", "the bootstrap's gates passed")]
    return [fail("setup", "the bootstrap did not finish (no bootstrap-ready marker)")]


LOGIN_URL = "http://127.0.0.1:3000/login"


SIGN_IN_PATH = "/oauth2/authorize"
COGNITO_SUFFIX = ".amazoncognito.com"


def is_cognito_sign_in(location: str) -> bool:
    """Whether a redirect target is the Cognito hosted sign-in.

    The template gives the user pool a prefix domain, so the host is
    ``<prefix>.auth.<region>.amazoncognito.com``. The box's record and the laptop's probe both
    accept exactly this: ``https``, that host suffix and the path ``/oauth2/authorize``.
    """
    try:
        target = urlsplit(location)
        host = target.hostname or ""
    except ValueError:
        return False
    if "@" in target.netloc or "\\" in location:  # a browser reads ``\`` as ``/``
        return False
    return (
        target.scheme == "https" and host.endswith(COGNITO_SUFFIX) and target.path == SIGN_IN_PATH
    )


def check_sign_in(box: Box | None, url: str = LOGIN_URL) -> list[Line]:
    status, headers = http_status(url, 10)
    if is_cognito_sign_in(headers.get("location", "")):
        return [ok("sign-in", "/login redirects to the Cognito hosted sign-in")]
    return [fail("sign-in", f"AgentEats sign-in is not configured (/login answered {status})")]


def check_services(box: Box) -> list[Line]:
    services = (
        ("AgentEats app", "http://127.0.0.1:3000/favicon.svg"),
        ("agent adapter", "http://127.0.0.1:9000/ping"),
        ("Code Editor", "http://127.0.0.1:8080/"),
    )
    for name, url in services:
        try:
            status, _ = http_status(url, 10)
        except OSError as error:
            return [fail("local services", f"{name} did not answer ({type(error).__name__})")]
        if status >= 500:
            return [fail("local services", f"{name} answered HTTP {status}")]
    return [ok("local services", "the app, the agent adapter and Code Editor answer")]


def backend_lines(ping: dict) -> list[Line]:
    """Aurora and both Bedrock models, from the backend's ``/ping``."""
    checks = ping.get("checks", {})
    lines = [
        ok("Aurora (backend)", "the backend reads the writer")
        if ping.get("database_ready") is True
        else fail("Aurora (backend)", str(checks.get("database", {}).get("detail", "not ready")))
    ]
    for key, name in (("agent_model", "Bedrock agent model"), ("judge_model", "Bedrock judge")):
        check = checks.get(key, {})
        if check.get("status") == "ok":
            lines.append(ok(name, f"{check.get('model_id', 'unnamed')} answered"))
        else:
            lines.append(fail(name, str(check.get("detail", check.get("status", "no check")))))
    return lines


def check_backend(box: Box) -> list[Line]:
    request = urllib.request.Request("http://127.0.0.1:8000/ping")
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - local
        return backend_lines(json.loads(response.read()))


def pinned_engine_version(template: Path) -> str | None:
    match = ENGINE_DEFAULT.search(template.read_text()) if template.exists() else None
    return match[1] if match else None


def engine_lines(result: subprocess.CompletedProcess, pinned: str | None) -> list[Line]:
    if result.returncode != 0:
        return [fail("participant psql", _psql_error(result))]
    observed = result.stdout.strip()
    lines = [ok("participant psql", "reaches the writer through ~/.pgpass")]
    if pinned is None:
        lines.append(fail("Aurora engine", f"{observed}, but the pinned version is unreadable"))
    elif observed != pinned:
        lines.append(fail("Aurora engine", f"{observed}, not the pinned {pinned}"))
    else:
        lines.append(ok("Aurora engine", f"{observed} (pinned {pinned})"))
    return lines


def check_writer(box: Box) -> list[Line]:
    result = participant_psql(
        box, box.env.get("PGHOST", ""), ["SELECT current_setting('server_version')"]
    )
    template = WORKSHOP / "deploy/templates/eval-skills-database.yml"
    return engine_lines(result, pinned_engine_version(template))


GUARD_STRINGS = "standard_conforming_strings"

#: The server's value for this session, then every role or database setting that names it.
GUARD_STRINGS_SQL = [
    "SHOW standard_conforming_strings",
    "SELECT coalesce(string_agg(format('%s for role %s in database %s', c,"
    " coalesce(r.rolname, 'any'), coalesce(d.datname, 'any')), '; '), 'none')"
    " FROM pg_db_role_setting s CROSS JOIN LATERAL unnest(s.setconfig) AS c"
    " LEFT JOIN pg_roles r ON r.oid = s.setrole"
    " LEFT JOIN pg_database d ON d.oid = s.setdatabase"
    " WHERE lower(split_part(c, '=', 1)) = 'standard_conforming_strings'",
]


def guard_strings_lines(result: subprocess.CompletedProcess) -> list[Line]:
    """The server reads string literals the way the agent's SQL guard does.

    The guard (``aurora_pg_guardrails.allowlist``) parses SQL as PostgreSQL does with
    ``standard_conforming_strings`` on. With it off, a backslash before a quote ends a
    ``'...'`` literal for the server but not for the guard, so the server could run SQL the
    guard never read. The agent cannot change the setting (the guard refuses ``SET`` and
    ``set_config`` for it), so the cluster default and any ``ALTER ROLE`` or
    ``ALTER DATABASE`` setting are what decide it. Aurora ships none of the latter.
    """
    if result.returncode != 0:
        return [fail(GUARD_STRINGS, f"could not be read: {_psql_error(result)}")]
    rows = result.stdout.strip().splitlines()
    if len(rows) < 2:
        return [fail(GUARD_STRINGS, f"answered '{result.stdout.strip()}'")]
    setting, overrides = rows[0], " ".join(rows[1:])
    problems = []
    if setting != "on":
        problems.append(f"this session reads it as {setting}")
    if overrides != "none":
        problems.append(f"a role or database sets it ({overrides})")
    if problems:
        return [
            fail(
                GUARD_STRINGS,
                "; ".join(problems) + ". The SQL guard parses with it on: turn it on in the"
                " cluster parameter group and RESET any role or database setting",
            )
        ]
    return [ok(GUARD_STRINGS, "on, and no role or database sets it, as the SQL guard assumes")]


def check_guard_strings(box: Box) -> list[Line]:
    result = participant_psql(box, box.env.get("PGHOST", ""), GUARD_STRINGS_SQL)
    return guard_strings_lines(result)


def check_reader(box: Box) -> list[Line]:
    host = box.env.get("PGHOST_READER", "")
    if not host:
        return [fail("reader endpoint", "no reader endpoint is configured")]
    result = participant_psql(box, host, ["SELECT pg_is_in_recovery()"])
    if result.returncode == 0 and result.stdout.strip() == "t":
        return [ok("reader endpoint", "answers as a replica over verify-full")]
    detail = _psql_error(result) if result.returncode else f"answered '{result.stdout.strip()}'"
    return [fail("reader endpoint", f"not a replica: {detail}")]


def wal2json_lines(
    probe: subprocess.CompletedProcess, after: subprocess.CompletedProcess
) -> list[Line]:
    """The temporary slot was seen with wal2json and decoded, and is gone afterwards.

    Its absence afterwards counts only because the same view showed it first.
    """
    rows = probe.stdout.strip().splitlines()
    if probe.returncode != 0 or len(rows) < 3:
        return [fail("wal2json", f"the temporary slot failed: {_psql_error(probe)}")]
    if rows[1] != "wal2json|t":
        return [fail("wal2json", f"pg_replication_slots showed '{rows[1]}', not wal2json|t")]
    if not rows[2].isdigit():
        return [fail("wal2json", f"decoding returned '{rows[2]}'")]
    if after.returncode != 0 or after.stdout.strip() != "0":
        return [fail("wal2json", "the temporary slot was still there after its session ended")]
    return [ok("wal2json", "a temporary slot decoded with wal2json and dropped itself")]


SLOT_NAME = re.compile(r"^eval_skills_readiness_[0-9a-f]{8}$")


def slot_statements(slot: str) -> tuple[list[str], str]:
    """The probe's statements, and the one that checks the slot is gone afterwards.

    ``slot`` is a name this module generates; anything else is refused, so the literal
    can never carry SQL.
    """
    if not SLOT_NAME.match(slot):
        raise ValueError(f"not a generated slot name: {slot!r}")
    # The name matched SLOT_NAME above, so each literal below carries no SQL.
    literal = f"'{slot}'"
    where = f"FROM pg_replication_slots WHERE slot_name = {literal}"
    create = "SELECT slot_name FROM pg_create_logical_replication_slot"
    probe = [
        "SET statement_timeout = '20s'",
        f"{create}({literal}, 'wal2json', true)",
        f"SELECT plugin, temporary {where}",
        f"SELECT count(*) FROM pg_logical_slot_peek_changes({literal}, NULL, 1)",  # noqa: S608
    ]
    return probe, f"SELECT count(*) {where}"


def check_wal2json(box: Box) -> list[Line]:
    probe_sql, gone_sql = slot_statements(f"eval_skills_readiness_{secrets.token_hex(4)}")
    probe = participant_psql(box, box.env.get("PGHOST", ""), probe_sql)
    after = participant_psql(box, box.env.get("PGHOST", ""), [gone_sql])
    return wal2json_lines(probe, after)


def cluster_log_group(cluster_arn: str) -> str:
    return f"/aws/rds/cluster/{cluster_arn.rsplit(':', 1)[-1]}/postgresql"


def check_database_log(box: Box) -> list[Line]:
    """A ``RAISE WARNING`` line reaches the database log in CloudWatch.

    The positive control before any reading of that log: the agent's log tool and the
    Friday lock waits read the same group, and a blind exporter would show no lines too.
    """
    group = cluster_log_group(box.env.get("AURORA_CLUSTER_ARN", ""))
    nonce = secrets.token_hex(6)
    started = int(time.time() * 1000) - 5000
    sql = f"DO $$ BEGIN RAISE WARNING 'eval-skills readiness probe %', '{nonce}'; END $$"
    result = participant_psql(box, box.env.get("PGHOST", ""), [sql])
    if result.returncode != 0:
        return [fail("database log", f"the probe did not run: {_psql_error(result)}")]
    logs = box.client("logs")
    waited = time.monotonic()
    limit = min(LOG_PROBE_SECONDS, max(box.remaining() - 15, 5))
    while time.monotonic() - waited < limit:
        events = logs.filter_log_events(
            logGroupName=group, startTime=started, filterPattern=f'"{nonce}"', limit=1
        ).get("events", [])
        if events:
            seconds = time.monotonic() - waited
            return [ok("database log", f"a probe line reached {group} in {seconds:.0f} s")]
        time.sleep(5)
    return [fail("database log", f"the probe line did not reach {group} within {limit:.0f} s")]


def readiness_file_lines(name: str, path: Path, pinned: str | None = None) -> list[Line]:
    """A component's own readiness file: ``ready``, and its pinned version when it has one."""
    if not path.exists():
        return [fail(name, f"{path.name} is missing")]
    data = json.loads(path.read_text())
    if data.get("status") != "ready":
        return [fail(name, f"{data.get('status', 'no status')} at {data.get('step', 'setup')}")]
    if pinned is not None and data.get("version") != pinned:
        return [fail(name, f"version {data.get('version')}, not the pinned {pinned}")]
    return [ok(name, f"ready{f' at {pinned}' if pinned else ''}")]


def check_executor_login(box: Box) -> list[Line]:
    path = WORKSHOP / ".local/readiness/executor-login.json"
    return readiness_file_lines("executor login", path)


def check_coach(box: Box) -> list[Line]:
    script = WORKSHOP / "scripts/install-coding-coach.sh"
    match = COACH_PIN.search(script.read_text()) if script.exists() else None
    path = WORKSHOP / ".local/readiness/coding-coach.json"
    return readiness_file_lines("coding coach", path, match[1] if match else None)


def _refusal_kind(outcome: Any) -> tuple[str | None, str | None]:
    return getattr(outcome, "kind", None), getattr(outcome, "by", None)


def _describe(outcome: Any) -> str:
    kind, by = _refusal_kind(outcome)
    if kind is not None:
        return f"{kind}{f' by {by}' if by else ''}: {str(getattr(outcome, 'reason', ''))[:120]}"
    if isinstance(outcome, dict):
        return "the executor allowed a probe"
    return f"{type(outcome).__name__}: {str(outcome)[:120]}"


def gateway_lines(allow: Any, deny: Any) -> list[Line]:
    """The Cedar DENY counts only when a permitted call, beside it, reached the executor.

    ``allow`` is the outcome of ``terminate_backend`` for ``eta`` (permitted, then refused
    by the executor because no run matches); ``deny`` is the same call for ``settlement``,
    which no permit allows.
    """
    name = "Gateway and Cedar"
    if _refusal_kind(allow) == ("DENIED", "policy"):
        return [fail(name, "Cedar denied a permitted call too, so a denial proves nothing")]
    if _refusal_kind(allow) != ("DENIED", "executor"):
        return [fail(name, f"the permitted probe did not reach the executor ({_describe(allow)})")]
    if _refusal_kind(deny) != ("DENIED", "policy"):
        return [fail(name, f"settlement termination was not denied by Cedar ({_describe(deny)})")]
    return [ok(name, "a permitted call reached the executor; settlement termination was denied")]


def _gateway_probe(client: Any, owner: str) -> Any:
    nonce = secrets.token_urlsafe(12)
    arguments = {
        "run_id": f"readiness-probe-{nonce}",
        "worker_run": "readiness-probe",
        "owner": owner,
        "backend_pid": 0,
        "backend_start": "1970-01-01T00:00:00+00:00",
        "registry_version": 0,
        "restart_count": 0,
        "nonce": nonce,
    }
    try:
        return client.call_tool("terminate_backend", arguments)
    except Exception as refusal:  # PolicyRefused, which this module imports late
        return refusal


def check_gateway(box: Box) -> list[Line]:
    sys.path.insert(0, str(WORKSHOP / "workshop/live"))
    import policy_gateway

    client = policy_gateway.GatewayClient(
        url=box.env.get("AGENTEATS_GATEWAY_URL", ""),
        region=box.env.get("AWS_REGION", ""),
        session=box.session,
    )
    return gateway_lines(_gateway_probe(client, "eta"), _gateway_probe(client, "settlement"))


def unread_runtime(name: str, reason: str) -> Line:
    """Readiness confirms V1 or the box is not ready: an unread version is not V1."""
    return fail(name, f"could not read the platform version ({reason})")


def runtime_lines(raw: dict, runtime_id: str) -> list[Line]:
    """The Runtime's own answer, in the line text DAT410, DAT416 and DAT432 share.

    Only ``READY`` on the pinned platform is ok. A missing ``platformVersion`` is not V1: an
    older client drops the field it does not know, which is why the raw response is read.
    """
    name = f"AgentCore Runtime {raw.get('agentRuntimeName') or runtime_id}"
    status = raw.get("status")
    if status != "READY":
        return [fail(name, f"status {status or 'unknown'}, not READY")]
    version = raw.get("platformVersion")
    if version is None:
        return [unread_runtime(name, "no platformVersion in the GetAgentRuntime response")]
    if version != PLATFORM_VERSION:
        return [fail(name, f"platform {version}, not the pinned {PLATFORM_VERSION}. {RUNTIME_FIX}")]
    return [ok(name, f"READY on platform {PLATFORM_VERSION}")]


def raw_runtime(client: Any, runtime_id: str) -> dict:
    """``GetAgentRuntime`` as the service sent it, before botocore drops unknown fields."""
    captured: dict[str, bytes] = {}

    def keep(response_dict: dict, **_: Any) -> None:
        captured["body"] = response_dict.get("body", b"")

    client.meta.events.register("before-parse.bedrock-agentcore-control.GetAgentRuntime", keep)
    client.get_agent_runtime(agentRuntimeId=runtime_id)
    return json.loads(captured.get("body") or b"{}")


def check_runtime(box: Box) -> list[Line]:
    arn = box.env.get("WORKSHOP_AGENTCORE_RUNTIME_ARN", "")
    if not arn:
        reason = "no Runtime ARN in .env; sign-in setup did not finish"
        return [unread_runtime("AgentCore Runtime", reason)]
    runtime_id = arn.rsplit("/")[-1]
    try:
        raw = raw_runtime(box.client("bedrock-agentcore-control"), runtime_id)
    except Exception as error:  # a failed read leaves the version unconfirmed: not ready
        return [unread_runtime(f"AgentCore Runtime {runtime_id}", error_code(error))]
    return runtime_lines(raw, runtime_id)


def check_database_insights(box: Box) -> list[Line]:
    response = box.client("pi").list_available_resource_metrics(
        ServiceType="RDS",
        Identifier=box.env.get("AURORA_WRITER_DBI_RESOURCE_ID", ""),
        MetricTypes=["db"],
        MaxResults=1,
    )
    if response.get("Metrics"):
        return [ok("Database Insights", "the writer's load metrics are readable")]
    return [fail("Database Insights", "the writer lists no load metrics")]


def cloudwatch_lines(writer: str, points: int) -> list[Line]:
    """The Live signals' CloudWatch read returns data for a metric that is always published.

    Aurora publishes the writer's ``CPUUtilization`` every minute with or without traffic, so an
    empty answer means CloudWatch cannot be read, not that nothing has happened yet.
    """
    name = "CloudWatch metrics"
    if points:
        return [ok(name, f"{writer} CPUUtilization: {points} datapoints in 15 minutes")]
    return [fail(name, f"no CPUUtilization datapoint for {writer} in 15 minutes")]


def check_cloudwatch(box: Box) -> list[Line]:
    writer = box.env.get("AURORA_WRITER_INSTANCE_ID", "")
    if not writer:
        return [fail("CloudWatch metrics", "no AURORA_WRITER_INSTANCE_ID in .env")]
    now = datetime.now(UTC)
    metric = {
        "Namespace": "AWS/RDS",
        "MetricName": "CPUUtilization",
        "Dimensions": [{"Name": "DBInstanceIdentifier", "Value": writer}],
    }
    response = box.client("cloudwatch").get_metric_data(
        MetricDataQueries=[
            {"Id": "cpu", "MetricStat": {"Metric": metric, "Period": 60, "Stat": "Average"}}
        ],
        StartTime=now - timedelta(minutes=15),
        EndTime=now,
    )
    points = sum(len(result.get("Values", [])) for result in response["MetricDataResults"])
    return cloudwatch_lines(writer, points)


def proxy_lines(proxy: dict, targets: list[dict]) -> list[Line]:
    """Midweek's Proxy is available and can reach every Aurora instance it routes to.

    A box records itself before anyone starts Midweek's traffic, and RDS Proxy may publish no
    CloudWatch metric until its first connection, so the Proxy's own state is the evidence: its
    status, and the health of each instance target, which RDS derives from the Proxy's own
    connections to that instance (``UNAVAILABLE`` carries a reason such as ``AUTH_FAILURE``).
    The cluster's ``TRACKED_CLUSTER`` entry has no role or health and is not judged.
    """
    name = "RDS Proxy"
    status = proxy.get("Status", "unknown")
    if status != "available":
        return [fail(name, f"{proxy.get('DBProxyName', 'the Proxy')} is {status}")]
    instances = [target for target in targets if target.get("Type") == "RDS_INSTANCE"]
    if not any(target.get("Role") == "READ_WRITE" for target in instances):
        return [fail(name, "no writer instance is registered as a target")]
    unhealthy = [
        f"{target.get('RdsResourceId', 'a target')} {health.get('State', 'unknown')}"
        f" ({health.get('Reason', 'no reason given')})"
        for target in instances
        if (health := target.get("TargetHealth", {})).get("State") != "AVAILABLE"
    ]
    if unhealthy:
        return [fail(name, "target not available: " + ", ".join(unhealthy))]
    return [ok(name, f"available, {len(instances)} of {len(instances)} instance targets AVAILABLE")]


def check_proxy(box: Box) -> list[Line]:
    proxy_name = box.env.get("MIDWEEK_PROXY_NAME", "")
    if not proxy_name:
        return [fail("RDS Proxy", "no MIDWEEK_PROXY_NAME in .env")]
    rds = box.client("rds")
    proxy = rds.describe_db_proxies(DBProxyName=proxy_name)["DBProxies"][0]
    targets = rds.describe_db_proxy_targets(DBProxyName=proxy_name)["Targets"]
    return proxy_lines(proxy, targets)


def pinned_host_image(template: Path, region: str) -> str | None:
    """The image ID the editor template's ``HostImage`` Mappings pin for a Region."""
    if not template.exists():
        return None
    pattern = rf"^    {re.escape(region)}:\n      Arm64: (ami-[0-9a-f]+)$"
    match = re.search(pattern, template.read_text(), re.MULTILINE)
    return match[1] if match else None


def host_image_lines(observed: str, region: str, machine: str, pinned: str | None) -> list[Line]:
    """The running image is the pinned one, on the architecture its binaries were built for."""
    if machine != "aarch64":
        return [fail("host image", f"architecture {machine}, not the pinned aarch64")]
    if pinned is None:
        return [fail("host image", f"{observed}, but the pinned image for {region} is unreadable")]
    if observed != pinned:
        return [fail("host image", f"{observed}, not the pinned {pinned} for {region}")]
    return [ok("host image", f"{observed} (pinned for {region}, {machine})")]


def check_host_image(box: Box) -> list[Line]:
    region = box.env.get("AWS_REGION") or imds("placement/region")
    pinned = pinned_host_image(WORKSHOP / EDITOR_TEMPLATE, region)
    return host_image_lines(imds("ami-id"), region, platform.machine(), pinned)


def jdk_release_runtime(java_home: Path) -> str | None:
    """``JAVA_RUNTIME_VERSION`` from a JDK's ``release`` file, or None when it has none."""
    release = java_home / "release"
    if not release.exists():
        return None
    match = re.search(r'^JAVA_RUNTIME_VERSION="([^"]+)"', release.read_text(), re.MULTILINE)
    return match[1] if match else None


def jdk_lines(observed: str | None, pinned: str | None) -> list[Line]:
    if pinned is None:
        return [fail("JDK", "the pinned JDK is unreadable in the editor template")]
    if observed is None:
        return [fail("JDK", "no JDK release file was found for javac")]
    if observed != pinned:
        return [fail("JDK", f"{observed}, not the pinned {pinned}")]
    return [ok("JDK", f"Corretto {observed} (pinned)")]


def check_jdk(box: Box) -> list[Line]:
    template = WORKSHOP / EDITOR_TEMPLATE
    match = CORRETTO_RUNTIME_PIN.search(template.read_text()) if template.exists() else None
    javac = shutil.which("javac")
    observed = jdk_release_runtime(Path(os.path.realpath(javac)).parent.parent) if javac else None
    return jdk_lines(observed, match[1] if match else None)


def observed_versions(box: Box) -> list[Line]:
    """What ran, recorded rather than assumed (version rule 5)."""
    revision = box.env.get("WORKSHOP_SOURCE_REVISION", "unknown")[:12]
    python = ".".join(str(part) for part in sys.version_info[:3])
    return [ok("versions", f"source {revision}, Python {python}")]


#: In the order a facilitator would want the first failure named.
CHECKS: tuple[tuple[str, Callable[[Box], list[Line]]], ...] = (
    ("setup", check_setup),
    ("sign-in", check_sign_in),
    ("local services", check_services),
    ("backend", check_backend),
    ("participant psql", check_writer),
    (GUARD_STRINGS, check_guard_strings),
    (RUNTIME_UNFINISHED, check_runtime),
    ("reader endpoint", check_reader),
    ("wal2json", check_wal2json),
    ("database log", check_database_log),
    ("executor login", check_executor_login),
    ("Gateway and Cedar", check_gateway),
    ("Database Insights", check_database_insights),
    ("RDS Proxy", check_proxy),
    ("CloudWatch metrics", check_cloudwatch),
    ("coding coach", check_coach),
    ("host image", check_host_image),
    ("JDK", check_jdk),
    ("versions", observed_versions),
)


def run_checks(
    box: Box, checks: Iterable[tuple[str, Callable[[Box], list[Line]]]] = CHECKS
) -> list[Line]:
    """Every check within the cap; one that raises or is not reached in time fails."""
    lines: list[Line] = []
    for name, check in checks:
        if box.remaining() <= 0:
            lines.append(fail(name, "not reached within the cap"))
            continue
        try:
            lines.extend(check(box))
        except Exception as error:  # a check that cannot run is a failing check
            lines.append(fail(name, f"{type(error).__name__}: {str(error)[:200]}"))
    return lines


# ── The box: writing the record ─────────────────────────────────────────────


def imds(path: str) -> str:
    token_request = urllib.request.Request(
        "http://169.254.169.254/latest/api/token",
        method="PUT",
        headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"},
    )
    with urllib.request.urlopen(token_request, timeout=2) as response:  # noqa: S310
        token = response.read().decode()
    request = urllib.request.Request(
        f"http://169.254.169.254/latest/meta-data/{path}",
        headers={"X-aws-ec2-metadata-token": token},
    )
    with urllib.request.urlopen(request, timeout=2) as response:  # noqa: S310
        return response.read().decode()


def write_local(record: dict) -> None:
    RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=RECORD_PATH.parent, prefix=".readiness-")
    with os.fdopen(handle, "w") as stream:
        json.dump(record, stream, indent=2)
    os.chmod(temporary, 0o600)
    os.replace(temporary, RECORD_PATH)


def put_cloudwatch(record: dict, region: str) -> str | None:
    """Send the record to its instance's stream; the error, if any, is returned."""
    event = {"timestamp": int(time.time() * 1000), "message": json.dumps(record)}
    try:
        import boto3

        logs = boto3.Session(region_name=region).client("logs")
        try:
            logs.create_log_stream(logGroupName=LOG_GROUP, logStreamName=record["instance_id"])
        except logs.exceptions.ResourceAlreadyExistsException:
            pass
        logs.put_log_events(
            logGroupName=LOG_GROUP, logStreamName=record["instance_id"], logEvents=[event]
        )
        return None
    except ImportError:
        return _put_with_cli(record, event, region)
    except Exception as error:
        return f"{type(error).__name__}: {str(error)[:200]}"


def _put_with_cli(record: dict, event: dict, region: str) -> str | None:
    """The same write through the AWS CLI, for a failure before the venv exists."""
    base = ["/usr/bin/aws", "logs", "--region", region]
    stream = ["--log-group-name", LOG_GROUP, "--log-stream-name", record["instance_id"]]
    run_command([*base, "create-log-stream", *stream], 30)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as payload:
        json.dump({"logEvents": [event]}, payload)
    try:
        result = run_command(
            [*base, "put-log-events", *stream, "--cli-input-json", f"file://{payload.name}"], 30
        )
    finally:
        os.unlink(payload.name)
    return None if result.returncode == 0 else (result.stderr.strip()[:200] or "aws cli failed")


def print_record(record: dict) -> None:
    recorded, instance = visible(record["recorded_at"]), visible(record["instance_id"])
    print(f"Recorded {recorded} on {instance} ({visible(record['region'])})")
    for line in record["lines"]:
        print(f"  {visible(line)}")
    print(visible(record["verdict"]))


def read_lab_states(workspace: Path) -> dict[str, str]:
    """Each lab's run state, read from the participant's own run files only.

    A run that cannot be read is ``unreadable: <ExceptionName>``, which leaves the box alone.
    """
    from workshop_backend.workspace_files import LABS, live_body

    states: dict[str, str] = {}
    for lab in LABS:
        try:
            states[lab] = str(live_body(workspace, lab).get("state"))
        except Exception as error:  # an unreadable run is treated as live, never risked
            states[lab] = f"{UNREADABLE}{type(error).__name__}"
    return states


def lab_in_progress(states: dict[str, str]) -> str | None:
    """What a refusal names, in the words DAT410 and DAT416 share, or ``None`` when no lab is live.

    The newest lab with a run that may be live, ``Lab N``; failing that, the first run that
    could not be read, ``lab state unreadable: <ExceptionName>``.
    """
    live = [LAB_NUMBERS[lab] for lab, state in states.items() if state in LIVE_LAB_STATES]
    if live:
        return f"Lab {max(live)}"
    unreadable = [state for state in states.values() if state.startswith(UNREADABLE)]
    return f"lab state {unreadable[0]}" if unreadable else None


def report_skipped(reason: str) -> int:
    """Leave a box with a lab in progress alone: no database session and no new record."""
    previous = json.loads(RECORD_PATH.read_text()) if RECORD_PATH.exists() else None
    print(f"{visible(reason)}: not rechecked, so nothing a lab reads was touched.")
    if previous:
        print_record(previous)
    print(SKIPPED_PREFIX + json.dumps({"skipped": reason, "previous": previous}))
    return 1


def busy_reason() -> str | None:
    """Why the checks must not run now, or ``None`` when no lab has a live run."""
    try:
        busy = lab_in_progress(read_lab_states(WORKSHOP / "my-work"))
    except ImportError as error:
        busy = f"lab state {UNREADABLE}{type(error).__name__}"
    return f"lab in progress ({busy})" if busy else None


def record_on_box(cap: float, failed: str | None) -> int:
    """``--record``: run the checks within ``cap`` seconds, or record ``failed``.

    The checks never run while a lab has a live run: they would add a session, a slot and
    a log line to the evidence that lab's agent reads.
    """
    if os.geteuid() != 0:
        raise UsageError("--record runs on the event box, as root")
    env_path = WORKSHOP / ".env"
    env = parse_assignments(env_path.read_text()) if env_path.exists() else {}
    region = env.get("AWS_REGION") or imds("placement/region")
    if failed is not None:
        lines = [fail("setup", failed.strip()[:500] or "failed")]
    else:
        if (reason := busy_reason()) is not None:
            return report_skipped(reason)
        import boto3

        box = Box(env, time.monotonic() + cap, boto3.Session(region_name=region))
        lines = run_checks(box)
    record = build_record(lines, imds("instance-id"), region, datetime.now(UTC))
    write_local(record)
    problem = put_cloudwatch(record, region)
    print_record(record)
    if problem:
        print(f"could not write {LOG_GROUP}: {problem}", file=sys.stderr)
    print(RECORD_PREFIX + json.dumps(record))
    return 0 if record["ready"] else 1


# ── The laptop: reading records ─────────────────────────────────────────────


def error_code(error: BaseException) -> str:
    """The AWS error code of a failed call, or the exception's own name."""
    response = getattr(error, "response", None)
    if isinstance(response, dict) and response.get("Error", {}).get("Code"):
        return str(response["Error"]["Code"])
    return type(error).__name__


class Ingested(dict):
    """A record with the time AWS received it (``ingested_at``), which the box cannot set.

    The box's own ``recorded_at`` comes from its clock. Only the log service's ingestion time
    can show that a record was written after a stack operation.
    """

    ingested_at: datetime | None = None

    def __init__(self, record: dict, ingested_at: datetime | None) -> None:
        super().__init__(record)
        self.ingested_at = ingested_at


def _ingested_at(event: dict) -> datetime | None:
    millis = event.get("ingestionTime")
    if not isinstance(millis, int):
        return None
    return datetime.fromtimestamp(millis / 1000, UTC)


def _received(event: dict) -> tuple[int, int]:
    """Sort key of a log event: when AWS received it, then the box's own time as a tiebreak."""
    ingested = event.get("ingestionTime")
    return (ingested if isinstance(ingested, int) else 0, event["timestamp"])


def latest_record(session: Any, instance_id: str | None = None) -> Ingested | None:
    """The newest record in the readiness log group, or ``None`` when there is none."""
    logs = session.client("logs")
    kwargs: dict[str, Any] = {
        "logGroupName": LOG_GROUP,
        "startTime": int((time.time() - LOOKBACK_DAYS * 86400) * 1000),
    }
    if instance_id:
        kwargs["logStreamNames"] = [instance_id]
    newest: dict | None = None
    try:
        pages = logs.get_paginator("filter_log_events").paginate(**kwargs)
        for count, page in enumerate(pages, start=1):
            if count > MAX_LOG_PAGES:
                raise TooManyLogEvents(f"more than {MAX_LOG_PAGES} pages in {LOG_GROUP}")
            for event in page.get("events", []):
                if newest is None or _received(event) >= _received(newest):
                    newest = event
    except logs.exceptions.ResourceNotFoundException:
        return None
    if newest is None:
        return None
    return Ingested(_parsed_record(newest["message"]), _ingested_at(newest))


def _parsed_record(message: str) -> dict:
    """A log event's record.

    Raises:
        MalformedRecord: The message is not a JSON object.
    """
    try:
        record = json.loads(message)
    except ValueError as error:
        raise MalformedRecord("not JSON") from error
    if not isinstance(record, dict):
        raise MalformedRecord("not a JSON object")
    return record


@dataclass(frozen=True)
class EditorInstance:
    """The running editor host and the network it sits in, from one ``describe_instances``."""

    instance_id: str
    vpc_id: str | None
    subnet_id: str | None


def _named_editor_running(ec2: Any, instance_id: str) -> EditorInstance | None:
    """The instance named ``instance_id`` when it is running, else ``None`` (stopped, or gone)."""
    try:
        reservations = ec2.describe_instances(InstanceIds=[instance_id])["Reservations"]
    except Exception as error:
        if error_code(error) == "InvalidInstanceID.NotFound":
            return None
        raise
    hosts = [item for group in reservations for item in group["Instances"]]
    running = [item for item in hosts if item.get("State", {}).get("Name") == "running"]
    if not running:
        return None
    return EditorInstance(instance_id, running[0].get("VpcId"), running[0].get("SubnetId"))


def parse_ssm_output(output: str) -> dict | None:
    """The record the box printed, or its ``skipped`` report when a lab was in progress."""
    for line in reversed(output.splitlines()):
        for prefix in (RECORD_PREFIX, SKIPPED_PREFIX):
            if line.startswith(prefix):
                return json.loads(line[len(prefix) :])
    return None


def live_record(session: Any, instance_id: str, cap: float) -> dict:
    """``--live``: run ``--record`` on the box through SSM Run Command, and return it.

    Raises:
        RuntimeError: The command did not finish in time or printed no record.
    """
    ssm = session.client("ssm")
    command = (
        f"cd {WORKSHOP} && {WORKSHOP}/.venv/bin/python scripts/event_readiness.py "
        f"--record --cap {int(cap)}"
    )
    sent = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": [command], "executionTimeout": [str(int(cap) + 60)]},
        Comment="eval-skills event readiness",
    )
    command_id = sent["Command"]["CommandId"]
    started = time.monotonic()
    while time.monotonic() - started < SSM_WAIT_SECONDS:
        time.sleep(5)
        try:
            result = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance_id)
        except ssm.exceptions.InvocationDoesNotExist:
            continue
        if result["Status"] in SSM_DONE:
            record = parse_ssm_output(result.get("StandardOutputContent", ""))
            if record is None:
                raise RuntimeError(f"SSM {result['Status']}, and the box printed no record")
            return record
    raise RuntimeError(f"SSM did not finish within {SSM_WAIT_SECONDS} s")


STACK_TYPE = "AWS::CloudFormation::Stack"
EDITOR_INSTANCE_OUTPUT = "EditorInstanceId"
#: The events that open an operation on the root. A rollback's own IN_PROGRESS events are not
#: starts: the failure that caused the rollback comes before them.
OPERATION_STARTS = frozenset({"CREATE_IN_PROGRESS", "UPDATE_IN_PROGRESS", "IMPORT_IN_PROGRESS"})
MAX_EVENT_PAGES = 20
#: The root reads further than a nested stack, because its latest operation start can lie
#: beneath the many events of a long update, and the first failure lies just above it.
MAX_ROOT_EVENT_PAGES = 50
MAX_NESTED_STACKS = 50
NO_STACK = "no workshop stack in this Region"


def _stack_events(cfn: Any, stack: str, max_pages: int = MAX_EVENT_PAGES) -> list[dict]:
    """A stack's newest events, at most ``max_pages`` pages; empty or short on an error.

    A nested stack that rolled back may be deleted by now, and the reason must still show for
    the root, so an unreadable stack gives what was read, never an exception.
    """
    events: list[dict] = []
    try:
        pages = cfn.get_paginator("describe_stack_events").paginate(StackName=stack)
        for count, page in enumerate(pages, start=1):
            events.extend(page["StackEvents"])
            if count >= max_pages:
                break
    except Exception:
        return events
    return events


def _since_last_start(events: list[dict], root_id: str) -> list[dict]:
    """The root's events from its latest operation start on, so an older failed update is out."""
    starts = [
        event["Timestamp"]
        for event in events
        if event.get("ResourceType") == STACK_TYPE
        and event.get("PhysicalResourceId") == root_id
        and event["ResourceStatus"] in OPERATION_STARTS
    ]
    return [e for e in events if not starts or e["Timestamp"] >= max(starts)]


def _failures(events: list[dict]) -> list[dict]:
    """Failed resource events, leaving out the ones a rollback only cancelled."""
    return [
        event
        for event in events
        if event["ResourceStatus"].endswith("FAILED")
        and "cancelled" not in event.get("ResourceStatusReason", "").lower()
    ]


def _current_failures(cfn: Any, root: dict) -> list[dict]:
    """Failed events of the root's current operation and of every nested stack it started.

    Nested stacks come from the root's own events (their ``PhysicalResourceId`` is the nested
    stack's ARN, which DescribeStackEvents reads even after a rollback deleted it).
    """
    root_events = _stack_events(cfn, root["StackName"], MAX_ROOT_EVENT_PAGES)
    events = _since_last_start(root_events, root["StackId"])
    cutoff = min((event["Timestamp"] for event in events), default=None)
    visited = {root["StackName"], root["StackId"]}
    read = 0
    failed: list[dict] = []
    while events:
        failed += _failures(events)
        queue = [
            event["PhysicalResourceId"]
            for event in events
            if event.get("ResourceType") == STACK_TYPE
            and event.get("PhysicalResourceId")
            and event["PhysicalResourceId"] not in visited
        ]
        events = []
        for nested in dict.fromkeys(queue):
            if read >= MAX_NESTED_STACKS:
                break
            read += 1
            visited.add(nested)
            events += [
                e for e in _stack_events(cfn, nested) if cutoff is None or e["Timestamp"] >= cutoff
            ]
    return failed


def _first_failure(cfn: Any, root: dict) -> str:
    """``<LogicalResourceId>: <reason>`` of the earliest failure of the root's current operation.

    Falls back to the root's own ``StackStatusReason``, then to an empty string.
    """
    failed = _current_failures(cfn, root)
    if failed:
        first = min(failed, key=lambda event: event["Timestamp"])
        reason = first.get("ResourceStatusReason", "")
        return f"{first['LogicalResourceId']}: {reason}" if reason else first["LogicalResourceId"]
    return root.get("StackStatusReason", "")


def _root_and_editor(cfn: Any) -> tuple[dict | None, str | None]:
    """The newest root workshop stack and the editor instance ID its outputs name, if any.

    One listing of the account's stacks. The root's own outputs and those of its nested stacks
    (``RootId`` is the root's) are searched for ``EditorInstanceId``.
    """
    stacks = [
        stack
        for page in cfn.get_paginator("describe_stacks").paginate()
        for stack in page["Stacks"]
    ]
    roots = [
        stack
        for stack in stacks
        if "ParentId" not in stack and STACK_DESCRIPTION in stack.get("Description", "")
    ]
    root = max(roots, key=lambda item: item["CreationTime"], default=None)
    if root is None:
        return None, None
    family = [root, *[s for s in stacks if s.get("RootId") == root["StackId"]]]
    named = [
        item["OutputValue"]
        for stack in family
        for item in stack.get("Outputs", [])
        if item["OutputKey"] == EDITOR_INSTANCE_OUTPUT
    ]
    return root, (named[0] if named else None)


class StackReader:
    """One account's newest root stack, listed once and read four ways.

    Status, time, outputs and editor host all come from the same listing, so they can never
    describe two different stacks. A failed listing is kept and raised again by each view.
    """

    def __init__(self, session: Any) -> None:
        self.session = session
        self._listing: tuple[dict | None, str | None] | None = None
        self._failure: Exception | None = None
        self._editor: dict[str, EditorInstance] = {}

    def _load(self) -> tuple[dict | None, str | None]:
        if self._failure is not None:
            raise self._failure
        if self._listing is None:
            try:
                self._listing = _root_and_editor(self.session.client("cloudformation"))
            except Exception as error:
                self._failure = error
                raise
        return self._listing

    def status(self) -> str:
        """The root's status, then its first failure when it failed; cut at 240 characters.

        The result is ``STATUS`` or ``STATUS: <first failure>``, or ``NO_STACK``.
        """
        root = self._load()[0]
        if root is None:
            return NO_STACK
        status = root["StackStatus"]
        cfn = self.session.client("cloudformation")
        failure = _first_failure(cfn, root) if _is_failed(status) else ""
        return f"{status}{f': {failure}' if failure else ''}"[:240]

    def since(self) -> datetime | None:
        """When the root took its current form, or ``None`` with no root.

        An ``UPDATE_*`` root counts from its ``LastUpdatedTime``, taken to be the start of the
        update. If it were the end, a record written during the update would read as
        predating it, which only keeps a row off ✅. Any other root counts from its
        ``CreationTime``: a fresh root carries a ``LastUpdatedTime`` about 30 s after creation,
        and using it there would call every record written after the setup stale.
        """
        root = self._load()[0]
        if root is None:
            return None
        updated = root.get("LastUpdatedTime")
        if root["StackStatus"].startswith("UPDATE_") and updated is not None:
            return max(updated, root["CreationTime"])
        return root["CreationTime"]

    def state(self) -> str:
        """The root's bare status (``NO_STACK`` with no root), with no failure reason read."""
        root = self._load()[0]
        return NO_STACK if root is None else root["StackStatus"]

    def outputs(self) -> dict[str, str]:
        """The root's outputs by key; empty when there is no root."""
        root = self._load()[0]
        return {item["OutputKey"]: item["OutputValue"] for item in (root or {}).get("Outputs", [])}

    def editor_instance(self) -> EditorInstance | None:
        """The editor instance a record must come from and its network, or ``None``.

        ``None`` when the instance is not running. The instance the nested editor stack's
        ``EditorInstanceId`` output names, and only when it runs. No tag lookup stands in for
        it: another host of the same workshop could be running and answer for a dead one. A
        running instance is read once, so its host and its network never cost two calls.

        Raises:
            NoEditorInstanceIdOutput: No output of the root or its nested stacks names one.
        """
        named = self._load()[1]
        if named is None:
            raise NoEditorInstanceIdOutput(f"no {EDITOR_INSTANCE_OUTPUT} output in the stack")
        if named not in self._editor:
            found = _named_editor_running(self.session.client("ec2"), named)
            if found is None:
                return None
            self._editor[named] = found
        return self._editor[named]

    def editor_host(self) -> str | None:
        """The ID of ``editor_instance``, or ``None`` when it is not running."""
        instance = self.editor_instance()
        return instance.instance_id if instance else None


#: Root stack states that let the record decide. Every other state keeps the row off ✅.
COMPLETE_STACK_STATES = frozenset({"CREATE_COMPLETE", "UPDATE_COMPLETE", "IMPORT_COMPLETE"})


def _is_failed(state: str) -> bool:
    """A root stack whose setup failed or rolled back, whatever the rollback's progress.

    A rollback deletes the box's log group and failure record, but CloudFormation keeps the
    status and the reason.
    """
    return "FAILED" in state or "ROLLBACK" in state


#: Unfinished root states a ready record may still be waiting on.
RUNNING_STACK_STATES = frozenset(
    {"CREATE_IN_PROGRESS", "UPDATE_IN_PROGRESS", "UPDATE_COMPLETE_CLEANUP_IN_PROGRESS"}
)
RUNNING_PREFIX = "⚠️ setup still running"
NO_STATUS = "no status"


def stack_gate(read_stack: Callable[[], str], has_record: bool) -> tuple[str | None, str]:
    """The row status the root stack forces, or ``None`` when its state lets the record decide.

    Returns:
        The forced status (``None`` for a COMPLETE root that is not a rollback), and the
        stack's own words for a row that has no record. With no record, an unfinished root
        reads ``no record (<status>)``.
    """
    try:
        why = read_stack()
    except Exception as error:  # the stack is context, not the answer, but never a ✅
        return f"⚠️ cannot read: {error_code(error)}", ""
    state = why.split(":", 1)[0]
    named = shown(why) or NO_STATUS
    if _is_failed(state):
        return f"❌ setup failed: {shown(why.partition(': ')[2] or why)}", why
    if state in COMPLETE_STACK_STATES:
        return None, why
    if not has_record:
        return f"⚠️ no record ({named})", why
    if state == NO_STACK:
        return f"⚠️ {NO_STACK}", why
    if state in RUNNING_STACK_STATES:
        return f"{RUNNING_PREFIX} ({state})", why
    return f"⚠️ setup not complete ({shown(state) or NO_STATUS})", why


@dataclass(frozen=True)
class SavedFacts:
    """What ``--save`` keeps beside a row: the stack's status, the verdict and two hostnames."""

    stack: str | None = None
    verdict: str | None = None
    storefront: str | None = None
    editor: str | None = None


@dataclass(frozen=True)
class Row:
    """One account's line in the fleet view."""

    account: str
    region: str
    instance: str
    recorded: str
    status: str
    ready: bool
    saved: SavedFacts | None = field(default=None, compare=False, repr=False)


def row_from_record(
    account: str,
    region: str,
    record: dict | None,
    max_age_hours: float,
    now: datetime,
    read_stack: Callable[[], str],
) -> Row:
    """The root stack's status first, then ✅ for a fresh ready record, ❌ or ⚠️ otherwise.

    A failed, rolled-back, unfinished, unreadable or missing root stack decides the row, even
    beside a READY record. A failing record still reads ❌ beside a stack that is only running.
    Only a COMPLETE root lets the record decide: ✅, ❌ with its verdict, STALE,
    MalformedRecord, or a lab in progress. With no record, a COMPLETE or unfinished root reads
    ``no record (<status>)``.
    """
    status, why = stack_gate(read_stack, record is not None)
    if status:
        if status.startswith(RUNNING_PREFIX):
            failing = _failing_row(account, region, record, max_age_hours, now)
            if failing:
                return failing
        return Row(account, region, "-", "-", status, False)
    if record is None:
        return Row(account, region, "-", "-", f"⚠️ no record ({shown(why) or NO_STATUS})", False)
    if record.get("skipped"):
        return skipped_row(account, region, record)
    return _record_row(account, region, record, max_age_hours, now)


def _failing_row(
    account: str, region: str, record: dict | None, max_age_hours: float, now: datetime
) -> Row | None:
    """The ❌ row of a fresh record with a failing verdict, which a running stack never hides."""
    if record is None or record.get("skipped"):
        return None
    row = _record_row(account, region, record, max_age_hours, now)
    return row if row.status.startswith("❌") else None


def invisible(character: str) -> bool:
    """Whether a character could hide, reorder or fake text on a terminal."""
    return unicodedata.category(character) in INVISIBLE_CATEGORIES


def visible(value: object) -> str:
    """Text with every invisible character (``invisible``) turned into a space."""
    return "".join(" " if invisible(c) else c for c in str(value))


def shown(value: object) -> str:
    """Record text as one bounded line of the table, every invisible character a space."""
    return visible(value)[:SHOWN_CHARS]


def _record_row(
    account: str, region: str, record: dict, max_age_hours: float, now: datetime
) -> Row:
    """✅ only for a fresh record whose ``ready`` is ``True`` and whose verdict is READY."""
    ready, verdict = record.get("ready"), record.get("verdict")
    try:
        if (
            not isinstance(ready, bool)
            or not isinstance(verdict, str)
            or ready != (verdict == READY)
        ):
            raise MalformedRecord("ready and verdict disagree")
        age = record_age_hours(record, now)
    except MalformedRecord:
        return Row(account, region, "-", "-", "⚠️ cannot read: MalformedRecord", False)
    recorded = record["recorded_at"].replace("T", " ")[:16]
    instance = shown(record.get("instance_id", "-"))
    if age > max_age_hours:
        return Row(account, region, instance, recorded, f"⚠️ STALE ({describe_age(age)})", False)
    if ready:
        return Row(account, region, instance, recorded, f"✅ {READY}", True)
    return Row(account, region, instance, recorded, f"❌ {shown(verdict)}", False)


def skipped_row(account: str, region: str, report: dict) -> Row:
    """A box ``--live`` left alone: the previous record's time, and why it was not rechecked."""
    previous = report.get("previous") or {}
    recorded = shown(previous.get("recorded_at", "-")).replace("T", " ")[:16]
    status = f"⚠️ {shown(report['skipped'])}, not rechecked"
    return Row(account, region, shown(previous.get("instance_id", "-")), recorded, status, False)


# The participant's browser path, read from the laptop with no token and no claim. The
# storefront and editor URLs are rebuilt from their domains alone: the editor's output carries
# its connection token, which is never kept, printed or put in an error.
STOREFRONT_OUTPUT = "AgentEatsURL"
EDITOR_OUTPUT = "CodeEditorURL"
WEB_TIMEOUT_SECONDS = 15
#: One attempt's hard limit, DNS and a blocked read included, which no socket timeout covers.
WEB_DEADLINE_SECONDS = 20
WEB_ATTEMPTS = 2
WEB_PAUSE_SECONDS = 5
#: Both probes of one account share this budget, as DAT410 and DAT416 do.
WEB_BUDGET_SECONDS = 60
#: An attempt is not started with less than this left of the budget.
WEB_MIN_ATTEMPT_SECONDS = 1
WEB_BODY_BYTES = 65536
WEB_AGENT = "dat432-event-readiness"
CLOUDFRONT_HOST = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.cloudfront\.net")


def _read_before(response: Any, deadline: float) -> bytes:
    """The start of a body, at most ``WEB_BODY_BYTES``, given up at the attempt's deadline."""
    body = b""
    while len(body) < WEB_BODY_BYTES:
        if time.monotonic() > deadline:
            raise TimeoutError("the answer did not finish in time")
        chunk = response.read(min(8192, WEB_BODY_BYTES - len(body)))
        if not chunk:
            break
        body += chunk
    return body


def https_get(url: str, timeout: float) -> tuple[int, dict, bytes]:
    """One HTTPS GET as a browser makes it, redirects not followed.

    ``timeout`` bounds each wait and, as a deadline, the whole read of the body.

    Returns:
        The status, the lower-cased headers and the start of the body.
    """
    deadline = time.monotonic() + timeout
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(  # noqa: S310 - https URLs built in this module
        url, headers={"User-Agent": WEB_AGENT, "Accept": "text/html,application/json"}
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            headers = {k.lower(): v for k, v in response.headers.items()}
            return response.status, headers, _read_before(response, deadline)
    except urllib.error.HTTPError as error:
        headers = {k.lower(): v for k, v in error.headers.items()}
        return error.code, headers, _read_before(error, deadline)


def web_error(error: BaseException) -> str:
    """A short reason for a request that got no answer; never the URL or the error's text."""
    cause = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(cause, TimeoutError | socket.timeout):
        return "timeout"
    if isinstance(cause, ssl.SSLError | ssl.CertificateError):
        return "TLS error"
    return "connection failed"


def _before_deadline(url: str, limit: float) -> tuple[int, dict, bytes]:
    """``https_get`` in a daemon thread, given up on after ``limit`` seconds.

    Raises:
        TimeoutError: The attempt did not finish in time; its thread is left to end by itself.
    """
    if limit <= 0:
        raise TimeoutError("no time left for an attempt")
    outcome: list[Any] = []

    def attempt() -> None:
        try:
            outcome.append((True, https_get(url, min(WEB_TIMEOUT_SECONDS, limit))))
        except BaseException as error:  # handed back to the caller's thread
            outcome.append((False, error))

    worker = threading.Thread(target=attempt, daemon=True)
    worker.start()
    worker.join(limit)
    if not outcome:
        raise TimeoutError("the attempt did not finish in time")
    succeeded, value = outcome[0]
    if not succeeded:
        raise value
    return value


def web_answer(
    url: str, accept: Callable[[int, dict, bytes], str | None], deadline: float | None = None
) -> str | None:
    """``None`` once the URL answers as ``accept`` wants, else why not; never the URL.

    A failure is tried once more after a short pause, so one dropped connection does not fail
    an account; no attempt runs past ``deadline`` (``time.monotonic()``), the account's budget.
    """
    if deadline is None:
        deadline = time.monotonic() + WEB_BUDGET_SECONDS
    why: str | None = None
    for attempt in range(WEB_ATTEMPTS):
        if attempt:
            time.sleep(min(WEB_PAUSE_SECONDS, max(deadline - time.monotonic(), 0)))
        remaining = deadline - time.monotonic()
        if remaining < WEB_MIN_ATTEMPT_SECONDS:
            return why or "timeout"  # the last real reason, when an attempt has run
        try:
            status, headers, body = _before_deadline(url, min(WEB_DEADLINE_SECONDS, remaining))
        except Exception as error:  # the reason is the row, and the error text may hold a URL
            why = web_error(error)
            continue
        why = accept(status, headers, body)
        if why is None:
            return None
    return why


def sign_in_redirect(status: int, headers: dict, _body: bytes) -> str | None:
    """AgentEats' ``/login`` sends an anonymous browser to the Cognito hosted sign-in.

    The box's own ``check_sign_in`` accepts the same answer (``is_cognito_sign_in``). Through
    CloudFront this also proves CloudFront, nginx and the app server answer.
    """
    if status != 302:
        return f"HTTP {status}"
    if is_cognito_sign_in(headers.get("location", "")):
        return None
    return "sign-in is not the Cognito page"


def editor_health(status: int, _headers: dict, body: bytes) -> str | None:
    """The Code Editor's ``/healthz`` answers 200 with JSON holding ``hasActiveConnections``.

    The value is information only: a participant already in the editor makes it true.
    """
    if status != 200:
        return f"HTTP {status}"
    try:
        answer = json.loads(body)
    except ValueError:
        return "health is not JSON"
    if isinstance(answer, dict) and "hasActiveConnections" in answer:
        return None
    return "not the Code Editor's health"


def web_domain(outputs: dict[str, str], key: str) -> str | None:
    """The CloudFront domain of an output's https URL; its path, query and token are dropped.

    Both outputs name a CloudFront distribution's domain (``eval-skills-code-editor.yml``). A
    value with another scheme, userinfo, a port or a host that is not one reads as missing.
    """
    try:
        parts = urlsplit(outputs.get(key, ""))
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or port is not None or "@" in parts.netloc:
        return None
    return host if CLOUDFRONT_HOST.fullmatch(host) else None


def browser_problem(read_outputs: Callable[[], dict[str, str]]) -> str | None:
    """The shared ❌ status when the participant's browser path does not answer, else ``None``.

    Plain HTTPS GETs from the laptop, with no token and no sign-in, so no team is claimed:
    the storefront's ``/login`` (CloudFront, nginx and the app server) and the Code Editor's
    ``/healthz`` (CloudFront, nginx and the editor). DAT432 has no unauthenticated route that
    reaches the backend or Aurora through CloudFront, so the database is the box's record.
    """
    outputs = read_outputs()
    deadline = time.monotonic() + WEB_BUDGET_SECONDS
    storefront = web_domain(outputs, STOREFRONT_OUTPUT)
    if storefront is None:
        why = f"no usable {STOREFRONT_OUTPUT}"
    else:
        why = web_answer(f"https://{storefront}/login", sign_in_redirect, deadline)
    if why:
        return f"❌ storefront does not answer ({why})"
    editor = web_domain(outputs, EDITOR_OUTPUT)
    if editor is None:
        why = f"no usable {EDITOR_OUTPUT}"
    else:
        why = web_answer(f"https://{editor}/healthz", editor_health, deadline)
    return f"❌ Code Editor does not answer ({why})" if why else None


PREDATES_STACK = "⚠️ no record (the newest record predates this stack)"
FROM_OTHER_INSTANCE = "⚠️ no record (the newest record is from another instance)"
NO_EDITOR = "❌ Code Editor instance not running"


def current_record_problem(
    record: dict,
    read_since: Callable[[], datetime | None],
    read_host: Callable[[], str | None],
) -> str | None:
    """The status for a ready record that is not the current stack's, else ``None``.

    An in-place update that replaces only the editor keeps the log group, so the old host's
    READY record outlives it. The record must have been received by AWS after the stack's
    current form began (``StackReader.since``; the box's own clock is never trusted for this,
    and a record with no ingestion time cannot be shown current) and come from the editor host
    running now (``StackReader.editor_host``); a record that names no instance cannot be
    matched. Nothing is retried: a call that fails reads
    ``cannot read`` and never ✅.
    """
    try:
        since = read_since()
        ingested = getattr(record, "ingested_at", None)
        if since is not None and (ingested is None or ingested < since):
            return PREDATES_STACK
        host = read_host()
    except Exception as error:
        return f"⚠️ cannot read: {error_code(error)}"
    if host is None:
        return NO_EDITOR
    return None if record.get("instance_id") == host else FROM_OTHER_INSTANCE


def current_row(
    row: Row,
    record: dict | None,
    read_since: Callable[[], datetime | None],
    read_host: Callable[[], str | None],
) -> Row:
    """A ready row stays ready only when its record is the current stack's and host's."""
    problem = (
        current_record_problem(record, read_since, read_host) if row.ready and record else None
    )
    return replace(row, status=problem, ready=False) if problem else row


def browser_row(row: Row, read_outputs: Callable[[], dict[str, str]]) -> Row:
    """A ready row stays ✅ only when the participant's browser path answers."""
    problem = browser_problem(read_outputs) if row.ready else None
    return replace(row, status=problem, ready=False) if problem else row


# ── VPC Block Public Access ─────────────────────────────────────────────────

BPA_NAME = "vpc-bpa"
BPA_LABEL = "VPC Block Public Access"
#: An exclusion in one of these states is in force.
BPA_ACTIVE_EXCLUSION_STATES = frozenset({"create-complete", "update-complete"})
#: An exclusion in one of these states may or may not be in force: it is neither refused nor
#: trusted, and the browser probes decide. The states left over (``delete-in-progress``,
#: ``delete-complete``, ``disable-complete``) do not cover the host.
BPA_UNSETTLED_EXCLUSION_STATES = frozenset(
    {
        "create-in-progress",
        "update-in-progress",
        "create-failed",
        "update-failed",
        "disable-in-progress",
    }
)
#: Only a bidirectional exclusion lets CloudFront reach a VPC origin; ``allow-egress`` does not.
BPA_CLOUDFRONT_MODE = "allow-bidirectional"


class BpaUnreadable(Exception):
    """The Block Public Access answer lacked a field the verdict needs."""


class BpaPagesUnbounded(Exception):
    """The exclusion listing kept returning a next-page token past ``MAX_LOG_PAGES``."""


@dataclass(frozen=True)
class BpaResult:
    """The verdict of the Block Public Access read.

    ``status`` is the row status it forces, or ``None`` when the browser probes may go on.
    ``note`` is the line the single-account form prints (``ok`` or ``WARN``), or ``None``.
    ``deferred`` is why the state is unknown (``unread: <code>`` for a Describe call that failed,
    ``exclusion <state>`` for an exclusion that is not settled): the browser probes decide the row,
    and ``deferred_kind`` is its fixed form for a row that stays ready.
    """

    status: str | None
    note: Line | None = None
    deferred: str | None = None

    @property
    def deferred_kind(self) -> str | None:
        """``unread`` or ``exclusion unsettled``: the fixed words a ready row shows."""
        if self.deferred is None:
            return None
        return "unread" if self.deferred.startswith("unread") else "exclusion unsettled"


def bpa_exclusions(ec2: Any) -> list[dict]:
    """Every Block Public Access exclusion of the account in this Region, all pages.

    Raises:
        BpaPagesUnbounded: The listing never ended.
    """
    found: list[dict] = []
    token: str | None = None
    for _ in range(MAX_LOG_PAGES):
        page = ec2.describe_vpc_block_public_access_exclusions(
            **({"NextToken": token} if token else {})
        )
        found.extend(page.get("VpcBlockPublicAccessExclusions", []))
        token = page.get("NextToken")
        if not token:
            return found
    raise BpaPagesUnbounded("the exclusion listing did not end")


def _exclusion_scope(exclusion: dict, instance: EditorInstance) -> str | None:
    """``vpc`` or ``subnet`` when the exclusion names the host's VPC or subnet, else ``None``."""
    resource = str(exclusion.get("ResourceArn", "")).rpartition(":")[2]
    if instance.vpc_id and resource == f"vpc/{instance.vpc_id}":
        return "vpc"
    if instance.subnet_id and resource == f"subnet/{instance.subnet_id}":
        return "subnet"
    return None


def _host_exclusions(exclusions: list[dict], instance: EditorInstance) -> list[tuple[str, dict]]:
    """The exclusions that name the host's VPC or subnet, each with its scope."""
    return [(scope, item) for item in exclusions if (scope := _exclusion_scope(item, instance))]


def _bpa_unreachable(options: dict, mode: str, region: str, egress_only: bool) -> str:
    """The ❌ status for a mode with no exclusion that lets CloudFront in."""
    text = (
        f"❌ {BPA_LABEL} {mode} in {region} with no exclusion for the workshop VPC: "
        "CloudFront cannot reach the participant URLs."
    )
    if egress_only:
        text += " An allow-egress exclusion does not let CloudFront in."
    elif mode == "block-bidirectional":
        text += " Bootstrap, SSM and the agent's AWS calls are cut too."
    if options.get("ExclusionsAllowed") == "not-allowed":
        text += " It cannot be excluded in this account."
    return text + " Report it to the owner."


def _bpa_reason_note(options: dict) -> Line | None:
    """The ``WARN`` line that carries the setting's free-text ``Reason``, or ``None`` with none."""
    reason = shown(options.get("Reason") or "")
    return Line("WARN", BPA_NAME, f"Reason: {reason}") if reason else None


def _bpa_off_note(options: dict) -> Line:
    detail = ", ".join(
        f"{key} {shown(options.get(key))}" for key in ("State", "ManagedBy", "ExclusionsAllowed")
    )
    return ok(BPA_NAME, f"off ({detail})")


def bpa_verdict(
    options: dict, exclusions: list[dict], instance: EditorInstance, region: str
) -> BpaResult:
    """The Block Public Access verdict for the editor host's VPC and subnet.

    In order: a setting that is changing, the mode ``off``, an ``allow-bidirectional``
    exclusion on the VPC, one on the subnet only, an exclusion not yet settled (the probes decide),
    then no exclusion that helps.

    Raises:
        BpaUnreadable: The options name no mode.
    """
    mode = options.get("InternetGatewayBlockMode")
    if not isinstance(mode, str) or not mode:
        raise BpaUnreadable("no InternetGatewayBlockMode")
    shown_mode, shown_region = shown(mode), shown(region)
    if options.get("State") == "update-in-progress":
        return BpaResult(f"⚠️ {BPA_LABEL} is changing (mode {shown_mode}); read again")
    if mode == "off":
        return BpaResult(None, _bpa_off_note(options))
    host = _host_exclusions(exclusions, instance)
    scopes = {
        scope
        for scope, item in host
        if item.get("InternetGatewayExclusionMode") == BPA_CLOUDFRONT_MODE
        and item.get("State") in BPA_ACTIVE_EXCLUSION_STATES
    }
    if "vpc" in scopes:
        note = f"{shown_mode} in {shown_region}, the workshop VPC has an exclusion"
        return BpaResult(None, Line("WARN", BPA_NAME, f"{note} ({BPA_CLOUDFRONT_MODE})"))
    if "subnet" in scopes:
        return BpaResult(
            f"⚠️ {BPA_LABEL} {shown_mode} in {shown_region}: only a subnet exclusion covers "
            "the workshop host, so a replacement host may land in an uncovered subnet"
        )
    unsettled = [
        item for _scope, item in host if item.get("State") in BPA_UNSETTLED_EXCLUSION_STATES
    ]
    if unsettled:
        state = shown(unsettled[0].get("State"))
        note = f"{shown_mode}, exclusion {state}; the URL probes decide"
        return BpaResult(None, Line("WARN", BPA_NAME, note), f"exclusion {state}")
    egress_only = any(item.get("State") in BPA_ACTIVE_EXCLUSION_STATES for _scope, item in host)
    status = _bpa_unreachable(options, shown_mode, shown_region, egress_only)
    return BpaResult(status, _bpa_reason_note(options))


def vpc_bpa_result(
    read_ec2: Callable[[], Any],
    read_instance: Callable[[], EditorInstance | None],
    region: str,
) -> BpaResult:
    """Read the account's Block Public Access and judge it for the running editor host.

    Two Describe calls and nothing else: this never creates or deletes an exclusion and never
    changes the mode. A Describe call that fails is not a verdict: the result is ``unread`` with
    the error code, and the browser probes, which test both URLs directly, decide the row. The
    Ops role's permission for the two calls is unobserved on a DAT432 event, and a denied read
    must not make a working account not ready.
    """
    try:
        instance = read_instance()
    except Exception as error:
        return BpaResult(f"⚠️ cannot read: {shown(error_code(error))}")
    if instance is None:
        return BpaResult(NO_EDITOR)
    try:
        ec2 = read_ec2()
        options = ec2.describe_vpc_block_public_access_options().get(
            "VpcBlockPublicAccessOptions", {}
        )
        mode = options.get("InternetGatewayBlockMode")
        exclusions = [] if mode == "off" else bpa_exclusions(ec2)
        return bpa_verdict(options, exclusions, instance, options.get("AwsRegion") or region)
    except Exception as error:
        code = shown(error_code(error))
        note = f"cannot read ({code}); the URL probes decide"
        return BpaResult(None, Line("WARN", BPA_NAME, note), f"unread: {code}")


READY_DEFERRED_PREFIX = f"✅ {READY} (VPC BPA "


def with_deferred_bpa(problem: str | None, deferred: str | None) -> str | None:
    """A browser problem, naming an unread or unsettled Block Public Access as an open cause."""
    if problem and deferred:
        return f"{problem} (VPC BPA {deferred}, cause unknown)"
    return problem


def bpa_browser_row(
    row: Row,
    read_ec2: Callable[[], Any],
    read_instance: Callable[[], EditorInstance | None],
    read_outputs: Callable[[], dict[str, str]],
) -> Row:
    """A ready row stays ✅ only when Block Public Access leaves CloudFront a path and it answers.

    A readable Block Public Access that cuts CloudFront fails the row before any probe. An
    unreadable one, or an exclusion not yet settled, lets the probes decide: a row they pass
    stays ✅ and says so (``✅ READY FOR LAB 1 (VPC BPA unread)``).
    """
    if not row.ready:
        return row
    result = vpc_bpa_result(read_ec2, read_instance, row.region)
    if result.status:
        return replace(row, status=result.status, ready=False)
    problem = with_deferred_bpa(browser_problem(read_outputs), result.deferred)
    if problem:
        return replace(row, status=problem, ready=False)
    if result.deferred:
        return replace(row, status=f"{READY_DEFERRED_PREFIX}{result.deferred_kind})")
    return row


def _account_session(values: dict[str, str]) -> Any:
    import boto3

    return boto3.Session(
        aws_access_key_id=values["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=values["AWS_SECRET_ACCESS_KEY"],
        aws_session_token=values.get("AWS_SESSION_TOKEN"),
        region_name=values.get("AWS_DEFAULT_REGION") or values.get("AWS_REGION"),
    )


def _region(values: dict[str, str]) -> str:
    return values.get("AWS_DEFAULT_REGION") or values.get("AWS_REGION") or ""


def credentials_problem(values: dict[str, str]) -> str | None:
    """Why a file's credentials cannot be used, naming a key and never quoting a value."""
    missing = [key for key in CREDENTIAL_KEYS[:2] if not values.get(key)]
    if not _region(values):
        missing.append("AWS_DEFAULT_REGION")
    if missing:
        return f"no {missing[0]}"
    if not REGION.fullmatch(_region(values)):
        return "AWS_DEFAULT_REGION is not a Region"
    return None


def _file_row(path: Path, problem: str, region: str = "-") -> Row:
    return Row("-", region, "-", "-", f"⚠️ cannot read: {problem} ({shown(path.name)})", False)


@dataclass(frozen=True)
class OpenAccount:
    """An account file whose credentials work: its session, account ID and Region."""

    session: Any
    account: str
    region: str


def open_account(path: Path) -> OpenAccount | Row:
    """One account file's session and ID, or the row for why it cannot be used.

    A failure prints only its error code or exception name, never its message, which could
    quote a credential.
    """
    try:
        values = parse_assignments(path.read_text(encoding="utf-8"))
    except Exception as error:  # an unreadable file, or one key given two values
        return _file_row(path, error_code(error))
    problem = credentials_problem(values)
    if problem:
        return _file_row(path, problem)
    region = _region(values)
    try:
        session = _account_session(values)
        account = session.client("sts").get_caller_identity()["Account"]
    except Exception as error:
        return _file_row(path, error_code(error), region)
    return OpenAccount(session, account, region)


def read_open_account(opened: OpenAccount, live: bool, max_age_hours: float, cap: float) -> Row:
    """An open account's row; nothing here raises, so one bad account never hides another."""
    session, account, region = opened.session, opened.account, opened.region
    stack = StackReader(session)
    record = None
    try:
        record = latest_record(session)
        if live:
            record = _live_record(session, stack, None, cap)
        now = datetime.now(UTC)
        row = row_from_record(account, region, record, max_age_hours, now, stack.status)
        row = current_row(row, record, stack.since, stack.editor_host)
        row = bpa_browser_row(
            row, lambda: session.client("ec2"), stack.editor_instance, stack.outputs
        )
    except Exception as error:
        record = None
        row = Row(account, region, "-", "-", f"⚠️ cannot read: {error_code(error)}", False)
    return replace(row, saved=_saved_facts(stack, record))


def _saved_facts(stack: StackReader, record: dict | None) -> SavedFacts:
    """The stack's status and the two CloudFront domains, each read only if it can be."""
    verdict = record.get("verdict") if isinstance(record, dict) else None
    try:
        state: str | None = stack.state()
    except Exception:  # the row already says the stack could not be read
        state = None
    try:
        outputs = stack.outputs()
    except Exception:
        outputs = {}
    return SavedFacts(
        stack=state,
        verdict=shown(verdict) if isinstance(verdict, str) else None,
        storefront=web_domain(outputs, STOREFRONT_OUTPUT),
        editor=web_domain(outputs, EDITOR_OUTPUT),
    )


def _live_record(session: Any, stack: StackReader, instance_id: str | None, cap: float) -> Ingested:
    """``--live`` on ``instance_id``, or on the editor running now, never the old record's.

    The result counts as received now: it was written by the run just made.

    Raises:
        LookupError: No editor host is running.
    """
    target = instance_id or stack.editor_host()
    if target is None:
        raise LookupError("no running eval-skills editor host")
    return Ingested(live_record(session, target, cap), datetime.now(UTC))


def read_account(path: Path, live: bool, max_age_hours: float, cap: float) -> Row:
    """One account file's row, from opening it to reading its record and stack."""
    opened = open_account(path)
    if isinstance(opened, Row):
        return opened
    return read_open_account(opened, live, max_age_hours, cap)


HEADERS = ("Account", "Region", "Instance", "Recorded (UTC)", "Status")


def render_table(rows: list[Row]) -> list[str]:
    """The fleet view: one row per account, then ``N of M ready``."""
    cells = [
        HEADERS,
        *[
            tuple(str(cell) for cell in (r.account, r.region, r.instance, r.recorded, r.status))
            for r in rows
        ],
    ]
    widths = [max(len(cell[index]) for cell in cells) for index in range(4)]
    lines = [
        "  ".join(cell[index].ljust(widths[index]) for index in range(4)) + "  " + cell[4]
        for cell in cells
    ]
    lines.append(f"{sum(row.ready for row in rows)} of {len(rows)} ready")
    return lines


SAME_ACCOUNT = "⚠️ same account as "
SAME_ACCOUNT_SAVED = "same account as another file"


def mark_repeated_accounts(files: list[Path], rows: list[Row]) -> list[Row]:
    """One account, one ✅: a later file for an account already listed is not ready.

    The first file by name keeps its row. A later file keeps its own row too, with its
    status replaced, so the facilitator sees which file to delete.
    """
    first: dict[str, str] = {}
    marked = []
    for path, row in zip(files, rows, strict=True):
        if row.account == "-":
            marked.append(row)
        elif row.account in first:
            status = f"{SAME_ACCOUNT}{shown(first[row.account])}"
            marked.append(replace(row, status=status, ready=False))
        else:
            first[row.account] = path.name
            marked.append(row)
    return marked


def live_run_flags(opened: list[OpenAccount | Row], live: bool) -> list[bool]:
    """Per file, whether it may run ``--live``: only the first file of each account."""
    seen: set[str] = set()
    flags = []
    for item in opened:
        first = isinstance(item, OpenAccount) and item.account not in seen
        if isinstance(item, OpenAccount):
            seen.add(item.account)
        flags.append(live and first)
    return flags


def sweep(files: list[Path], live: bool, max_age_hours: float, cap: float) -> list[Row]:
    """One row per account file: opened, read (``--live`` only on an account's first file)."""
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL_ACCOUNTS) as pool:
        opened = list(pool.map(open_account, files))
        flags = live_run_flags(opened, live)

        def finish(pair: tuple[OpenAccount | Row, bool]) -> Row:
            item, run_live = pair
            if isinstance(item, Row):
                return item
            return read_open_account(item, run_live, max_age_hours, cap)

        rows = list(pool.map(finish, zip(opened, flags, strict=True)))
    return mark_repeated_accounts(files, rows)


def fleet(
    folder: Path,
    live: bool,
    max_age_hours: float,
    cap: float,
    *,
    save: Path | None = None,
    teams: Path | None = None,
) -> int:
    """``--accounts``: exit 0 only when every row is ✅ and there is at least one.

    Every input is checked before any account is read, so a bad Teams CSV or save path wastes
    no sweep: the CSV (``read_teams``), the account files, then the save file's folder
    (``prepare_save_folder``). With ``teams``, the table also marks each account that is not a
    team and lists each team that has no row. With ``save``, the run's own rows (never a team
    row) are written after the table (``write_saved``); a file that cannot be written is named
    on stderr and exits 1, the table already printed.
    """
    team_list = read_teams(teams) if teams else None
    files = account_files(folder)
    if save:
        prepare_save_folder(save)
    rows = sweep(files, live, max_age_hours, cap)
    table_rows = rows if team_list is None else with_teams(rows, team_list)
    for line in render_table(table_rows):
        print(line)
    code = 0 if table_rows and all(row.ready for row in table_rows) else 1
    return code if save is None else max(code, _save_run(save, rows))


def _save_run(save: Path, rows: list[Row]) -> int:
    """Write the run; 0 when saved, 1 (with the error's code on stderr) when it could not be."""
    try:
        write_saved(save, saved_run(rows, datetime.now(UTC)))
    except UsageError as error:  # a fixed text with no path or content
        print(f"cannot save: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"cannot save: {error_code(error)}", file=sys.stderr)
        return 1
    print(f"saved {len(rows)} rows to {visible(save)}")
    return 0


# ── A saved run, and the morning recheck without credentials ────────────────

SAVE_FORMAT = 1
MAX_SAVED_BYTES = 8 * 1024 * 1024
ACCOUNT_DIGITS = 12
ACCOUNT_ID = re.compile("[0-9]{" + str(ACCOUNT_DIGITS) + "}")
RECORD_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")
RECORDED = re.compile(r"-|" + RECORD_TIME.pattern)
STACK_STATE = re.compile(r"[A-Z_]{1,60}")
#: The only status forms a saved file keeps, each cut before any text a record, CloudFormation
#: or a file name could add. A form not listed here saves as ``UNKNOWN_STATUS``.
STATUS_FORMS = (
    "❌ setup failed",
    "❌ storefront does not answer",
    "❌ Code Editor does not answer",
    "❌ Code Editor instance not running",
    f"❌ {BPA_LABEL}",
    f"⚠️ {BPA_LABEL}",
    "⚠️ setup still running",
    "⚠️ setup not complete",
    "⚠️ no workshop stack in this Region",
    "⚠️ no record",
    "⚠️ STALE",
    "⚠️ lab in progress",
    "⚠️ cannot read",
)
UNKNOWN_STATUS = "not ready"
#: What a saved file keeps of a failing box check: never its name or its detail.
BOX_NOT_READY = "the box's record is not ready"
TEXT = re.compile(r".{0,400}", re.DOTALL)
UNOPENED_STATUS = "cannot read an account file"
SAVED_READY = f"✅ {READY}"
NOT_READY_SAVED = "⚠️ not ready at the saved run ({})"
STALE_SAVED = "⚠️ saved run STALE ({}); run --accounts"
NOT_A_TEAM = "⚠️ not a team of this event"
NOT_IN_SAVED = "⚠️ not in the saved run ({})"
BAD_SAVED_ROW = "⚠️ cannot read: MalformedSavedRun"
NOT_IN_RUN = "⚠️ not in this run ({})"
NO_TEAM_ACCOUNT = "⚠️ no AWS account in the Teams CSV ({})"
SAVED_KEYS = frozenset(
    {"account", "region", "ready", "status", "verdict", "recorded", "stack", "storefront", "editor"}
)
ACCOUNT_COLUMN = "AWS account ID"
TEAM_COLUMN = "Team name"


def without_icon(form: str) -> str:
    """A row's status without its leading ✅, ❌ or ⚠️ (a saved file keeps the words only)."""
    return form.split(" ", 1)[1] if form[:1] in "✅❌⚠" and " " in form else form


def status_category(status: str) -> str:
    """A row's status as the saved file keeps it: a fixed form, no icon and no free text.

    ``❌ setup failed: <reason>`` keeps only ``setup failed`` (``STATUS_FORMS`` without the icon);
    a failing box check (``❌ <check>: <detail>``) is ``BOX_NOT_READY``, with neither the check's
    name nor its detail; a lab in progress keeps its ``, not rechecked``; anything else is
    ``UNKNOWN_STATUS``.
    """
    if status == SAVED_READY or status.startswith(READY_DEFERRED_PREFIX):
        return READY
    for form in STATUS_FORMS:
        if status.startswith(form) and not status[len(form) :][:1].isalnum():
            skipped = form == "⚠️ lab in progress" and status.endswith(", not rechecked")
            return without_icon(form) + (", not rechecked" if skipped else "")
    return BOX_NOT_READY if status.startswith("❌ ") else UNKNOWN_STATUS


def verdict_category(verdict: str | None) -> str | None:
    """The READY verdict, or ``BOX_NOT_READY`` for any failing one, never a check's name."""
    if verdict is None or verdict == READY:
        return verdict
    return BOX_NOT_READY


def saved_entry(row: Row) -> dict:
    """One row as the saved file keeps it: fixed forms only, no free text, name or URL.

    The status is cut to ``status_category``. A row with no account (an unusable file) saves
    ``UNOPENED_STATUS``; a repeated account's row saves no account and ``SAME_ACCOUNT_SAVED``,
    so a saved file never lists an account twice. The record time is kept only when it is
    ``YYYY-MM-DD HH:MM``, else ``-``.
    """
    facts = row.saved or SavedFacts()
    account = row.account if ACCOUNT_ID.fullmatch(row.account) else None
    status = status_category(row.status)
    if row.status.startswith(SAME_ACCOUNT):
        account, status = None, SAME_ACCOUNT_SAVED
    elif account is None:
        status = UNOPENED_STATUS
    stack = facts.stack if facts.stack and STACK_STATE.fullmatch(facts.stack) else None
    return {
        "account": account,
        "region": row.region if REGION.fullmatch(row.region) else None,
        "ready": row.ready,
        "status": status,
        "verdict": verdict_category(facts.verdict),
        "recorded": row.recorded if RECORDED.fullmatch(row.recorded) else "-",
        "stack": stack,
        "storefront": facts.storefront,
        "editor": facts.editor,
    }


def saved_run(rows: list[Row], now: datetime) -> str:
    """The text of a saved run: its UTC time, the tool and one entry per row."""
    document = {
        "format": SAVE_FORMAT,
        "tool": WEB_AGENT,
        "saved_at": now.astimezone(UTC).strftime(TIME_FORMAT),
        "accounts": [saved_entry(row) for row in rows],
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def check_save_path(path: Path) -> None:
    """Refuse a path ``--save`` must not write.

    Raises:
        UsageError: The path is a symlink, a folder or no regular file.
    """
    if path.is_symlink():
        raise UsageError("--save: refusing a symbolic link")
    if path.exists() and not path.is_file():
        raise UsageError("--save: the path is not a regular file")


def prepare_save_folder(path: Path) -> None:
    """Refuse a path ``--save`` must not write, then create its folder (mode 0700) if missing.

    Done before any account is read, so a missing folder cannot waste a sweep. An existing
    folder keeps its mode.

    Raises:
        UsageError: See ``check_save_path``, or the folder cannot be created.
    """
    check_save_path(path)
    try:
        missing = [d for d in (path.parent, *path.parent.parents) if not d.exists()]
        for level in reversed(missing):
            level.mkdir(mode=0o700, exist_ok=True)
    except OSError as error:
        raise UsageError(f"--save: cannot create the folder ({error_code(error)})") from error
    if not path.parent.is_dir():
        raise UsageError("--save: the file's folder is not a folder")


def write_saved(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a 0600 temporary file in the same folder.

    The rename replaces the file whole, so a reader never sees half a run and the result is
    mode 0600 whatever the old file's mode was.

    Raises:
        UsageError: See ``check_save_path``.
    """
    check_save_path(path)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".saved-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


@dataclass(frozen=True)
class SavedRow:
    """A saved entry that passed ``valid_entry``."""

    account: str | None
    region: str | None
    ready: bool
    status: str
    recorded: str
    storefront: str | None
    editor: str | None


def _text_or_none(value: object, pattern: re.Pattern) -> bool:
    return value is None or (isinstance(value, str) and pattern.fullmatch(value) is not None)


def record_time(recorded: str) -> datetime | None:
    """A saved ``YYYY-MM-DD HH:MM`` record time as UTC, or ``None`` when it is not one."""
    try:
        return datetime.strptime(recorded, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    except ValueError:
        return None


def valid_entry(entry: object) -> SavedRow | None:
    """The entry as a ``SavedRow``, or ``None`` when any field is not what ``--save`` writes.

    A ready entry must read exactly ``READY`` as its status, with the READY verdict, an account
    and a real ``YYYY-MM-DD HH:MM`` record time: a ready row with no time can never pass a recheck.
    Host names are only bounded text here: ``web_domain`` decides whether one is usable.
    """
    if not isinstance(entry, dict) or not SAVED_KEYS <= set(entry):
        return None
    texts = (entry["verdict"], entry["stack"], entry["storefront"], entry["editor"])
    well_formed = (
        _text_or_none(entry["account"], ACCOUNT_ID)
        and _text_or_none(entry["region"], REGION)
        and isinstance(entry["ready"], bool)
        and isinstance(entry["status"], str)
        and TEXT.fullmatch(entry["status"]) is not None
        and isinstance(entry["recorded"], str)
        and RECORDED.fullmatch(entry["recorded"]) is not None
        and all(_text_or_none(text, TEXT) for text in texts)
    )
    if not well_formed:
        return None
    if entry["ready"] and not (
        entry["status"] == READY
        and entry["verdict"] == READY
        and entry["account"]
        and record_time(entry["recorded"]) is not None
    ):
        return None
    return SavedRow(
        entry["account"],
        entry["region"],
        entry["ready"],
        entry["status"],
        entry["recorded"],
        entry["storefront"],
        entry["editor"],
    )


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """``json.loads`` object hook: an object that repeats a key is refused, at any depth."""
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise DuplicateKey("a key appears twice")
    return dict(pairs)


_STR_OR_NONE = (str, type(None))
#: The fields a saved run has, each with the exact types it may hold (``type`` is compared, so a
#: ``bool`` is never an ``int``).
SAVED_TOP_TYPES = {"format": (int,), "tool": (str,), "saved_at": (str,), "accounts": (list,)}
SAVED_ENTRY_TYPES = {
    "account": _STR_OR_NONE,
    "region": _STR_OR_NONE,
    "ready": (bool,),
    "status": (str,),
    "verdict": _STR_OR_NONE,
    "recorded": (str,),
    "stack": _STR_OR_NONE,
    "storefront": _STR_OR_NONE,
    "editor": _STR_OR_NONE,
}


def has_exactly(value: object, types: dict[str, tuple[type, ...]]) -> bool:
    """Whether ``value`` is an object with exactly the keys of ``types``, each of its type."""
    return (
        isinstance(value, dict)
        and set(value) == set(types)
        and all(type(value[key]) in allowed for key, allowed in types.items())
    )


def check_shape(path: Path, saved: dict) -> None:
    """Refuse a saved file that is not exactly what ``--save`` writes.

    No missing or extra key at the top level or in an entry, each value of its type, and an
    account of exactly 12 digits (``null`` stays, for an unusable file's row).

    Raises:
        UsageError: Naming only the file.
    """
    if not has_exactly(saved, SAVED_TOP_TYPES):
        raise UsageError(f"--recheck: {visible(path)} is not a run saved by --save")
    for entry in saved["accounts"]:
        if not has_exactly(entry, SAVED_ENTRY_TYPES):
            raise UsageError(
                f"--recheck: {visible(path)} has an entry that is not what --save writes"
            )
        account = entry["account"]
        if account is not None and not ACCOUNT_ID.fullmatch(account):
            raise UsageError(f"--recheck: {visible(path)} has an account that is not 12 digits")


def open_regular(path: Path, option: str, mode: str = "rb", **text: Any) -> Any:
    """Open ``path`` for reading once it is a regular file, else a usage error naming ``option``.

    ``O_NONBLOCK`` keeps a named pipe from blocking the open before the check, and
    ``O_NOFOLLOW`` refuses a symbolic link (as DAT410 and DAT416 do): pass the file itself.

    Raises:
        UsageError: The path is a symbolic link or not a regular file.
        OSError: The path cannot be opened.
    """
    if path.is_symlink():
        raise UsageError(f"{option}: {visible(path)} is a symbolic link; pass the file itself")
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise UsageError(f"{option}: {visible(path)} is not a regular file")
        return os.fdopen(descriptor, mode, **text)
    except BaseException:
        os.close(descriptor)
        raise


def load_saved(path: Path, now: datetime) -> tuple[list[object], float]:
    """A saved run's entries and its age in hours.

    Raises:
        UsageError: The file is not a regular file, cannot be read, is not JSON, repeats a key, is
            not this tool's format (the integer 1), lacks or adds a key or holds a value of the
            wrong type (top level or entry), has an account that is not exactly 12 digits, or is
            dated in the future. Nothing of its content is quoted.
    """
    try:
        with open_regular(path, "--recheck") as handle:
            data = handle.read(MAX_SAVED_BYTES + 1)
    except OSError as error:
        raise UsageError(f"--recheck: cannot read {visible(path)} ({error_code(error)})") from error
    try:
        saved = (
            json.loads(data, object_pairs_hook=unique_keys)
            if len(data) <= MAX_SAVED_BYTES
            else None
        )
    except (ValueError, RecursionError):  # not JSON, not UTF-8, a repeated key, or too nested
        saved = None
    if not isinstance(saved, dict) or saved.get("format") != SAVE_FORMAT:
        raise UsageError(f"--recheck: {visible(path)} is not a run saved by --save")
    check_shape(path, saved)
    try:
        age = record_age_hours({"recorded_at": saved.get("saved_at")}, now)
    except MalformedRecord as error:
        raise UsageError(f"--recheck: {visible(path)} has no usable saved_at time") from error
    return saved["accounts"], age


def _team_columns(header: list[str]) -> tuple[int, int]:
    names = [cell.strip() for cell in header]
    missing = [name for name in (ACCOUNT_COLUMN, TEAM_COLUMN) if name not in names]
    if missing:
        raise UsageError("--teams: the CSV has no " + " or ".join(f'"{n}"' for n in missing))
    return names.index(ACCOUNT_COLUMN), names.index(TEAM_COLUMN)


def _team_account(cell: str, path: Path) -> str | None:
    """A CSV account cell as 12 digits: blank is ``None``; digits that lost zeros are filled."""
    if not cell:
        return None
    if cell.isascii() and cell.isdigit() and len(cell) <= ACCOUNT_DIGITS:
        return cell.zfill(ACCOUNT_DIGITS)
    raise UsageError(f"--teams: {visible(path)} has an AWS account ID that is not up to 12 digits")


def _team_cells(row: list[str], columns: tuple[int, int], path: Path) -> tuple[str | None, str]:
    """A CSV row's account (``None`` when blank) and shown team name; nothing else kept."""
    account, team = (row[i].strip() if i < len(row) else "" for i in columns)
    return _team_account(account, path), shown(team) or "unnamed team"


def _open_private(path: Path) -> Any:
    """Open a Teams CSV for reading once it is a regular file only its owner can access.

    It holds each team's join URL. The mode check sees permission bits only, not macOS
    extended ACLs.
    """
    handle = open_regular(path, "--teams", "r", encoding="utf-8-sig", newline="")
    if os.fstat(handle.fileno()).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        handle.close()
        raise UsageError(f"--teams: {visible(path)} is readable by group or others; chmod 600 it")
    return handle


def read_teams(path: Path) -> list[tuple[str | None, str]]:
    """Each team's account and name from Workshop Studio's Teams CSV, and no other column.

    The file also holds each team's join URL, which lets anyone join the event, so it must be
    mode 0600 and a regular file, a row is read by index and dropped, and no error quotes a
    row. A blank row is skipped; a team with no account keeps ``None``; an account ID of fewer
    than 12 digits is zero-filled (a spreadsheet drops leading zeros).

    Raises:
        UsageError: The file is wider than 0600, not a regular file, unreadable, empty,
            undecodable, malformed, lacks a column, lists no team, or has an account ID that is
            not up to 12 digits.
    """
    try:
        with _open_private(path) as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
            if header is None:
                raise UsageError("--teams: the file is empty")
            columns = _team_columns(header)
            teams = [
                _team_cells(row, columns, path)
                for row in reader
                if any(cell.strip() for cell in row)
            ]
    except OSError as error:
        raise UsageError(f"--teams: cannot read {visible(path)} ({error_code(error)})") from error
    except (UnicodeDecodeError, csv.Error) as error:
        raise UsageError("--teams: the file is not a readable CSV") from error
    if not teams:
        raise UsageError(f"--teams: {visible(path)} lists no teams")
    return teams


def unlisted_team_rows(
    teams: list[tuple[str | None, str]], seen: set[str], absent: str
) -> list[Row]:
    """A ⚠️ row per team with no account, or whose account is not among ``seen``."""
    rows = []
    for account, team in teams:
        if account is None:
            rows.append(Row("-", "-", "-", "-", NO_TEAM_ACCOUNT.format(team), False))
        elif account not in seen:
            rows.append(Row(account, "-", "-", "-", absent.format(team), False))
    return rows


def with_teams(rows: list[Row], teams: list[tuple[str | None, str]]) -> list[Row]:
    """``--accounts --teams``: mark each account that is not a team, then list the missing teams."""
    team_accounts = {account for account, _ in teams if account}
    marked = [
        replace(row, status=NOT_A_TEAM, ready=False)
        if row.account != "-" and row.account not in team_accounts
        else row
        for row in rows
    ]
    seen = {row.account for row in rows}
    return marked + unlisted_team_rows(teams, seen, NOT_IN_RUN)


def record_problem(item: SavedRow, now: datetime, max_age_hours: float) -> str | None:
    """STALE when a ready row's own record is older than the limit now, not only at the save.

    A time in the future (past the 5-minute slack) reads as ``MalformedSavedRun``.
    """
    recorded = record_time(item.recorded)
    if recorded is None:
        return BAD_SAVED_ROW
    try:
        age = record_age_hours({"recorded_at": recorded.strftime(TIME_FORMAT)}, now)
    except MalformedRecord:
        return BAD_SAVED_ROW
    return f"⚠️ STALE ({describe_age(age)})" if age > max_age_hours else None


def saved_problem(
    item: SavedRow, stale: str | None, teams: set[str] | None, record_stale: str | None
) -> str | None:
    """Why a saved row cannot be ✅ before any probe.

    In order: the saved file's own STALE, not a team, not ready at the save, and a ready
    record that is too old now.
    """
    if stale:
        return stale
    if teams is not None and item.account and item.account not in teams:
        return NOT_A_TEAM
    return record_stale or (None if item.ready else NOT_READY_SAVED.format(shown(item.status)))


def probe_saved(item: SavedRow) -> str | None:
    """The shared browser-path problem of a saved row's two hostnames, else ``None``."""
    outputs = {}
    if item.storefront:
        outputs[STOREFRONT_OUTPUT] = f"https://{item.storefront}/"
    if item.editor:
        outputs[EDITOR_OUTPUT] = f"https://{item.editor}/"
    try:
        return browser_problem(lambda: outputs)
    except Exception as error:  # one account's probe never hides another
        return f"⚠️ cannot read: {error_code(error)}"


def recheck_rows(
    items: list[SavedRow | None],
    stale: str | None,
    teams: list[tuple[str | None, str]] | None,
    now: datetime,
    max_age_hours: float,
) -> list[Row]:
    """A row per saved entry, probed when it can still be ✅, then a row per unsaved team."""
    team_accounts = None if teams is None else {a for a, _ in teams if a}
    rows, pending = [], []
    for item in items:
        if item is None:
            rows.append(Row("-", "-", "-", "-", BAD_SAVED_ROW, False))
            continue
        record_stale = record_problem(item, now, max_age_hours) if item.ready else None
        problem = saved_problem(item, stale, team_accounts, record_stale)
        status = problem or SAVED_READY
        rows.append(
            Row(item.account or "-", item.region or "-", "-", item.recorded, status, not problem)
        )
        if not problem:
            pending.append((len(rows) - 1, item))
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL_ACCOUNTS) as pool:
        problems = list(pool.map(probe_saved, [item for _, item in pending]))
    for (index, _item), why in zip(pending, problems):  # noqa: B905 - same length
        if why:
            rows[index] = replace(rows[index], status=why, ready=False)
    saved_accounts = {item.account for item in items if item and item.account}
    return rows + unlisted_team_rows(teams or [], saved_accounts, NOT_IN_SAVED)


def recheck(
    saved: Path, teams: Path | None, max_age_hours: float, now: datetime | None = None
) -> int:
    """``--recheck``: the saved run's table with a fresh browser-path probe, and no credentials.

    Exit 0 only when every row is ✅ and there is at least one. A ready row needs its own
    record to be within ``max_age_hours`` now, not only at the save.
    """
    now = now or datetime.now(UTC)
    team_rows = read_teams(teams) if teams else None
    entries, age = load_saved(saved, now)
    stale = STALE_SAVED.format(describe_age(age)) if age > max_age_hours else None
    items = [valid_entry(entry) for entry in entries]
    accounts = [item.account for item in items if item and item.account]
    if len(accounts) != len(set(accounts)):
        raise UsageError(f"--recheck: {visible(saved)} lists an account twice")
    rows = recheck_rows(items, stale, team_rows, now, max_age_hours)
    for line in render_table(rows):
        print(line)
    return 0 if rows and all(row.ready for row in rows) else 1


def on_box() -> bool:
    return (WORKSHOP / ".env").exists() and RECORD_PATH.parent.exists()


def _box_record() -> dict | None:
    """On the box, the record it last wrote (root's file)."""
    try:
        return json.loads(RECORD_PATH.read_text()) if RECORD_PATH.exists() else None
    except PermissionError as error:
        raise UsageError(f"{RECORD_PATH} is root's; run this with sudo on the box") from error


def _laptop_record(
    live: bool, instance_id: str | None, cap: float
) -> tuple[dict | None, str | None, list[Line]]:
    """From a laptop with one account's credentials: the record, any forced status, and notes.

    The record is the latest, or a fresh one with --live. The status is None when the
    root stack is COMPLETE and, for a ready record, the host is current, Block Public Access
    leaves CloudFront a path and the browser path answers. The notes are the Block Public
    Access lines (ok or WARN) of a ready record whose checks went that far.
    """
    import boto3

    session = boto3.Session()
    stack = StackReader(session)
    record = latest_record(session, instance_id)
    if live:
        record = _live_record(session, stack, instance_id, cap)
    forced = stack_gate(stack.status, record is not None)[0]
    notes: list[Line] = []
    if forced is None and record and not record.get("skipped") and record.get("ready") is True:
        forced = _ready_record_problem(session, stack, record, notes)
    return record, forced, notes


def _ready_record_problem(
    session: Any, stack: StackReader, record: dict, notes: list[Line]
) -> str | None:
    """The first status the current-host, Block Public Access and browser checks force."""
    try:
        forced = current_record_problem(record, stack.since, stack.editor_host)
        if forced is None:
            region = shown(record.get("region", ""))
            result = vpc_bpa_result(lambda: session.client("ec2"), stack.editor_instance, region)
            forced = result.status
            if result.note:
                notes.append(result.note)
            if forced is None:
                forced = with_deferred_bpa(browser_problem(stack.outputs), result.deferred)
        return forced
    except Exception as error:  # a green record never turns ✅ on an unread stack
        return f"⚠️ cannot read: {error_code(error)}"


def _print_verdict(
    record: dict, forced: str | None, max_age_hours: float, notes: list[Line] | None = None
) -> int:
    """Print a record, its age, the Block Public Access notes and any status the stack forces."""
    print_record(record)
    age = record_age_hours(record, datetime.now(UTC))
    if age > max_age_hours:
        print(f"STALE: recorded {describe_age(age)} ago")
    for note in notes or []:
        print(note.render())
    if forced:
        print(forced)
        return 1
    return 0 if record["ready"] else 1


def single(live: bool, instance_id: str | None, max_age_hours: float, cap: float) -> int:
    """One account: the latest record, or ``--live`` to record again first.

    From a laptop the root stack is read too, and a status it forces (failed, still running,
    unreadable, missing) is printed and exits 1, as in the fleet view.
    """
    if on_box() and live:
        return record_on_box(cap, None)
    forced, notes = None, []
    if on_box():
        record = _box_record()
    else:
        record, forced, notes = _laptop_record(live, instance_id, cap)
    if record is None:
        print("No readiness record yet.")
        if forced:
            print(forced)
        return 1
    if record.get("skipped"):
        print(f"{visible(record['skipped'])}: not rechecked.")
        if record.get("previous"):
            print_record(record["previous"])
        return 1
    return _print_verdict(record, forced, max_age_hours, notes)


def _finite_above_zero(text: str, what: str, most: float | None = None) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"{what} must be a finite number above zero")
    if most is not None and value > most:
        raise argparse.ArgumentTypeError(f"{what} must be at most {most:g}")
    return value


def age_limit(text: str) -> float:
    """``--max-age-hours``: a finite number above zero, at most 72, else a usage error.

    ``nan`` and ``inf`` would make every ``age > limit`` comparison false, so nothing could
    read STALE.
    """
    return _finite_above_zero(text, "the age limit", MAX_AGE_HOURS)


def cap_limit(text: str) -> float:
    """``--cap``: a finite number of seconds above zero, else a usage error.

    ``nan`` and ``inf`` would let one box hold a ``--live`` sweep for ever.
    """
    return _finite_above_zero(text, "the cap")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--accounts", metavar="DIR", help="one *.env credential file per account")
    parser.add_argument("--live", action="store_true", help="record again on the box through SSM")
    parser.add_argument("--save", metavar="FILE", help="with --accounts: keep the run in FILE")
    parser.add_argument("--recheck", metavar="FILE", help="probe a saved run again, no credentials")
    parser.add_argument(
        "--teams",
        metavar="CSV",
        help="with --accounts or --recheck: Workshop Studio's Teams CSV (mode 0600)",
    )
    parser.add_argument("--max-age-hours", type=age_limit, default=DEFAULT_MAX_AGE_HOURS)
    parser.add_argument(
        "--instance-id",
        help="read this editor host's record; a host that is not the current one reads not ready",
    )
    parser.add_argument("--record", action="store_true", help="on the box: run and record")
    parser.add_argument("--failed", metavar="REASON", help="with --record: record a failure")
    parser.add_argument("--cap", type=cap_limit, default=DEFAULT_CAP_SECONDS, help="seconds")
    args = parser.parse_args(argv)
    if args.failed is not None and not args.record:
        parser.error("--failed goes with --record")
    if args.accounts and (args.record or args.instance_id):
        parser.error("--accounts reads accounts; --record and --instance-id do not go with it")
    if args.record and args.live:
        parser.error("--record already runs the checks; --live does not go with it")
    _check_saved_modes(parser, args)
    return args


def _check_saved_modes(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.save and not args.accounts:
        parser.error("--save keeps an --accounts run; it needs --accounts")
    if args.teams and not (args.recheck or args.accounts):
        parser.error("--teams goes with --accounts or --recheck")
    others = (args.accounts, args.live, args.record, args.instance_id, args.save)
    if args.recheck and any(others):
        parser.error("--recheck reads a saved run with no credentials; it takes only --teams")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.record:
            return record_on_box(args.cap, args.failed)
        if args.recheck:
            teams = Path(args.teams) if args.teams else None
            return recheck(Path(args.recheck), teams, args.max_age_hours)
        if args.accounts:
            save = Path(args.save) if args.save else None
            teams = Path(args.teams) if args.teams else None
            return fleet(
                Path(args.accounts), args.live, args.max_age_hours, args.cap, save=save, teams=teams
            )
        return single(args.live, args.instance_id, args.max_age_hours, args.cap)
    except UsageError as error:
        print(f"usage error: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # an AWS call the laptop could not make, named, not traced
        print(
            f"cannot read: {visible(error_code(error))}: {visible(str(error)[:200])}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
