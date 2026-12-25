"""The kit's comparison file holds only what a participant may keep, and no kit leaks.

The comparison record below is a fixture: its tool outputs and identifiers are made up, and
each one is a kind of string a real record holds that no kit may carry.
"""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from uuid import uuid4
from zipfile import ZipFile

import pytest
from test_shared_eval_loop import ROOT, prepare, start_run
from test_shared_eval_loop import loop as shared_loop_fixture

sys.path.insert(0, str(ROOT / "workshop/exercises"))
import kit_scrub
from eval_export import create_kit
from workshop_backend.judging import JUDGES

loop = shared_loop_fixture

ACCOUNT = "123456789012"
KEPT_NUMBERS = ("3a9e6f68-e533-421f-bec0-125072008695", "20260917T133936107212Z")
MEASUREMENTS = ("987654321098 bytes", "987654321098 MB", "1,987,654,321,098", "3.987654321098")
MAC_HOME = "/" + "Users" + "/maya/work/agenteats"
LINUX_HOME = "/" + "home" + "/participant/workshop"
CLUSTER_ARN = f"arn:aws:rds:us-east-1:{ACCOUNT}:cluster:agenteats-live"
RUNTIME_ARN = f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:runtime/AgentEats_Agent_abc"
CLOUDFRONT = "d1a2b3c4d5e6f7.cloudfront.net"
RDS_HOST = "agenteats-live.cluster-c1x2y3.us-east-1.rds.amazonaws.com"
RDS_CUT = "agenteats-live.cluster-c1x2y3.us-east-1.rds"
TOKEN = "tkn" + "=" + "s3cr3t-editor-token"
EMAIL = "maya.operator@example.com"
IDS = ("i-0abc123def4567890", "vpc-0123abcd4567ef01", "sg-0a1b2c3d4e5f6a7b8")
VPCE = "vpce-0123456789abcdef0"
ON_AWS = "d9f8e7d6c5b4a3.abc12.on.aws"
KEYS = ("AKIA" + "IOSFODNN7" + "EXAMPLE", "ASIA" + "IOSFODNN7" + "EXAMPLE")
JWT = ".".join(
    base64.urlsafe_b64encode(part).rstrip(b"=").decode()
    for part in (b'{"alg":"HS256"}', b'{"sub":"123456"}', b"signature")
)
ADDRESSES = ("10.20.30.40", "172.16.5.6", "192.168.7.8")
PASSWORD = "hunter" + "2pass"
EVENT_NAMES = (
    "eval-skills-ab12cd",
    "eval-skills-ab12cd-writer",
    "agenteats-ab12cd-diagnostics",
    "ae-ab12cd-eval-opus",
)
LOG_GROUP = "/aws/rds/cluster/eval-skills-ab12cd/postgresql"
SECRETS = (
    CLUSTER_ARN,
    RUNTIME_ARN,
    ACCOUNT,
    CLOUDFRONT,
    RDS_HOST,
    RDS_CUT,
    TOKEN,
    EMAIL,
    MAC_HOME,
    LINUX_HOME,
    "TOOL-OUTPUT-ROW-SENTINEL",
    "trace-0f1e2d3c",
    "session-0a1b2c3d",
    "210987654321",
    *IDS,
    VPCE,
    ON_AWS,
    *KEYS,
    JWT,
    *ADDRESSES,
    PASSWORD,
    *EVENT_NAMES,
    LOG_GROUP,
)
TOOL_OUTPUT = "TOOL-OUTPUT-ROW-SENTINEL " + " ".join([CLUSTER_ARN, RUNTIME_ARN, ACCOUNT, RDS_HOST])
LEAKY_ANSWER = (
    f"End the payout job's session. The cluster is {RDS_HOST} in account {ACCOUNT}, see "
    f"https://{CLOUDFRONT}/?{TOKEN}, ask {EMAIL} or read {MAC_HOME} and {LINUX_HOME}, "
    "or the bucket bucket-210987654321-us-east-1. "
    f"Order {KEPT_NUMBERS[0]} was recorded at {KEPT_NUMBERS[1]}. "
    f"Hosts: {RDS_CUT}, {ON_AWS}. Ids: {' '.join(IDS)} {VPCE}. Keys: {' '.join(KEYS)} {JWT}. "
    f"Net: {' '.join(ADDRESSES)}, postgresql://agent:{PASSWORD}@db.internal:5432/app. "
    f"Names: {' '.join(EVENT_NAMES)}. Log group {LOG_GROUP}. "
    f"The table is {MEASUREMENTS[0]}, then {MEASUREMENTS[1]}, {MEASUREMENTS[2]} rows and "
    f"{MEASUREMENTS[3]}. Prove recovery."
)
# Written apart from `kit_scrub`, so a mistake there is not copied here.
TEMPLATE_FILES = "|".join(
    re.escape(p.name) for p in sorted((ROOT / "deploy/templates").glob("eval-skills-*.yml"))
)
OTHER_SHAPES = re.compile(
    r"arn:aws|\.cloudfront\.net|\.amazonaws\.com|\.on\.aws\b|\.[a-z]{2}-[a-z]+-\d\.rds\b|tkn=|"
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}|/Us"
    r"ers/|/ho"
    r"me/|"
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.|"
    r"\b(?:i|vpc|sg|subnet|vpce)-[0-9a-f]{8,17}\b|"
    r"\b(?:10|192\.168)\.\d+\.\d+\.\d+|\b172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+|"
    r"postgres(?:ql)?://[^:@\s]*:(?!\[removed\])[^@\s]+@|/aws/rds/|"
    r"\b(?!(?:" + TEMPLATE_FILES + r")\b)eval-skills-[a-z0-9]{3}",
    re.IGNORECASE,
)
TWELVE = re.compile(r"[0-9]{12}")
# `uuid4().hex[:12]` names every eval and result record, and 12 random hex digits are all decimal
# about one time in 281. Only the names the generators write are exempt, whole: `eval-<kind>-<12>`
# with a kind from `eval_loop.record` and `midweek_eval.record`, and `result-<12>` or
# `result-<suite>-<12>` from `portable_harness` and `gate.run_suite`, each ending in `.json`.
# An ID in any other name, or with more after `.json`, is still flagged.
RECORD_KINDS = ("capture", "calibrate", "freeze", "compare", "held-out", "decide")
RECORD_SUITES = ("practice", "regression")
RECORD_NAME_BEFORE = re.compile(
    r"(?<![\w.-])(?:eval-(?:"
    + "|".join(RECORD_KINDS)
    + r")|result(?:-(?:"
    + "|".join(RECORD_SUITES)
    + r"))?)-$"
)
RECORD_NAME_AFTER = re.compile(r"\.json(?![\w.-])")
MEASURE = re.compile(r"\s?(?:bytes?|[kKMGT]i?B|ms|seconds)\b")


def twelve_digit_id(text):
    """A 12-digit run that reads as an account ID: not inside a longer number or a UUID's last
    group, not a recorded timestamp's digits, not a measurement and not a random record name."""
    for found in TWELVE.finditer(text):
        before, after = text[: found.start()], text[found.end() :]
        longer = (before[-1:].isdigit() or before.endswith((",", "."))) and before[-2:-1].isdigit()
        if (
            before[-1:].isdigit()
            or after[:1].isdigit()
            or re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-$", before)
            or re.search(r"[0-9]{8}T$", before)
            or after.startswith("Z")
            or (RECORD_NAME_BEFORE.search(before) and RECORD_NAME_AFTER.match(after))
            or MEASURE.match(after)
            or longer
            or re.match(r"\.[0-9]", after)
            or re.match(r",[0-9]", after)
        ):
            continue
        return found.group()
    return None


#: A SHA-256, a commit ID and a whole ``uuid4().hex``, such as an order's ``probe-1-incident-<32>``.
#: Any of them can hold twelve digits in a row; one in about 130 runs of the kit test did, and
#: failed CI on 25 December 2026 with nothing leaked.
LONG_ID = re.compile(r"[0-9a-f]{64}|(?<![0-9a-f])(?:[0-9a-f]{40}|[0-9a-f]{32})(?![0-9a-f])")


def without_long_ids(text):
    """The text without its whole hexadecimal IDs. An all-digit run is kept: it is no such ID."""
    return LONG_ID.sub(lambda found: found.group() if found.group().isdigit() else "", text)


def shape_hit(text):
    """The first private-looking string in ``text``, or None."""
    found = OTHER_SHAPES.search(text)
    return found.group() if found else twelve_digit_id(text)


def retained_comparison(
    loop,
    tmp_path,
    monkeypatch,
    *,
    rows_status="COMPLETED",
    started=None,
    lane_run="run-1",
    skill_hash=None,
    hashes=True,
    frozen=True,
):
    package = prepare(loop)[1]
    rubric = json.loads(loop.frozen()["rubric_source"])
    directory = tmp_path / "comparisons"
    directory.mkdir(exist_ok=True)
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(directory))
    comparison = str(uuid4())

    def review(judge, answer):
        return {
            "judge": judge,
            "raw": TOOL_OUTPUT,
            "criteria": [
                {
                    "id": c["id"],
                    "grade": "PASS",
                    "reason": f"{c['id']} is shown by the answer, see {CLOUDFRONT}.",
                    "quotes": [answer[:20]],
                }
                for c in rubric["criteria"]
            ],
        }

    rows = [
        {
            "id": f"pair-1-{arm}",
            "arm": arm,
            "status": rows_status,
            "answer": LEAKY_ANSWER,
            "answer_sha256": hashlib.sha256(LEAKY_ANSWER.encode()).hexdigest(),
            "reviews": [review(judge, LEAKY_ANSWER) for judge in JUDGES],
            "grades": {c["id"]: "PASS" for c in rubric["criteria"]},
            "trace_id": "trace-0f1e2d3c",
            "session_id": "session-0a1b2c3d",
            "invocation": {
                "observations": [{"tool": "execute_read_only_db_query", "output": TOOL_OUTPUT}]
            },
            "usage": {"inputTokens": 1},
        }
        for arm in ("baseline", "skill")
    ]
    report = {
        "scenario": loop.lab,
        "comparison_id": comparison,
        "model_id": "global.anthropic.claude-opus-5",
        "pairs": 1,
        **(
            {"eval_package": {"file": package, "sha256": loop.frozen()["sha256"]}} if frozen else {}
        ),
        **(
            {
                "skill_sha256": skill_hash or loop.digest_of("SKILL.md"),
                "rubric_sha256": loop.digest_of("rubric.json"),
            }
            if hashes
            else {}
        ),
        "live": {
            "started_at": started or "2026-11-24T12:00:00+00:00",
            "verified": True,
            "revision_check": "MATCH",
            "lane_run_id": lane_run,
            "runtime_arn": RUNTIME_ARN,
            "cluster_arn": CLUSTER_ARN,
            "image_uri": f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/agenteats:1",
        },
        "rows": rows,
    }
    job = {"id": comparison, "status": "COMPLETE", "report": report}
    (directory / f"{comparison}.json").write_text(json.dumps(job))
    return comparison


def zip_text(archive):
    with ZipFile(archive) as zipped:
        return {name: zipped.read(name).decode("utf-8", "replace") for name in zipped.namelist()}


def test_the_comparison_file_holds_only_the_allowed_fields(loop, tmp_path, monkeypatch):
    comparison = retained_comparison(loop, tmp_path, monkeypatch)
    files = zip_text(create_kit(loop))
    exported = json.loads(files["evidence/comparison.json"])
    assert set(exported) == {
        "schema_version",
        "lab",
        "comparison_id",
        "started_at",
        "model_id",
        "skill_sha256",
        "rubric_sha256",
        "skill_changed_since_comparison",
        "rubric_source",
        "rubric_changed_since_comparison",
        "checks",
        "answers",
    }
    assert exported["comparison_id"] == comparison
    assert exported["started_at"] == "2026-11-24T12:00:00+00:00"
    assert exported["model_id"] == "global.anthropic.claude-opus-5"
    assert len(exported["checks"]) == 7
    assert set(exported["answers"]) == {"without_skill", "with_skill"}
    for check in exported["checks"]:
        assert set(check) == {"id", "title", "runs"}
        assert set(check["runs"]) == {"without_skill", "with_skill"}
        for run in check["runs"].values():
            assert run["agreed_result"] == "PASS"
            assert [r["reviewer"] for r in run["reviews"]] == list(JUDGES)
            for review in run["reviews"]:
                assert set(review) == {"reviewer", "grade", "reason", "quotes"}
                assert review["quotes"] and review["reason"]
    manifest = json.loads(files["manifest.json"])
    assert manifest["comparison"] == {"id": comparison}
    assert "evidence/comparison.json" in manifest["files"]


def test_the_kit_omits_the_comparison_file_without_a_graded_comparison(loop, tmp_path):
    prepare(loop)
    files = zip_text(create_kit(loop))
    assert "evidence/comparison.json" not in files
    assert json.loads(files["manifest.json"])["comparison"] is None


def test_a_comparison_with_a_missing_review_is_not_exported(loop, tmp_path, monkeypatch):
    comparison = retained_comparison(loop, tmp_path, monkeypatch)
    path = tmp_path / "comparisons" / f"{comparison}.json"
    job = json.loads(path.read_text())
    job["report"]["rows"][1]["reviews"].pop()
    path.write_text(json.dumps(job))
    assert "evidence/comparison.json" not in zip_text(create_kit(loop))


def test_the_newest_graded_comparison_is_the_one_exported(loop, tmp_path, monkeypatch):
    retained_comparison(loop, tmp_path, monkeypatch, started="2026-11-24T10:00:00+00:00")
    newer = retained_comparison(loop, tmp_path, monkeypatch, started="2026-11-24T13:00:00+00:00")
    exported = json.loads(zip_text(create_kit(loop))["evidence/comparison.json"])
    assert exported["comparison_id"] == newer


#: The made-up values the starter server's own tests use. Only these exact strings are set aside
#: before the scan, so a real identifier in the same file still fails it.
FAKE_LITERALS = (
    "arn:aws:rds:us-east-1:cluster:demo",
    "arn:aws:secretsmanager:secret",
    "cluster.cluster-ro-abc.us-east-1.rds.amazonaws.com",
    "10.20.2.15",
)


def grade_answers(loop, tmp_path):
    """Grade both answers as Save my grades does, so the learning record holds them too."""
    frozen = loop.frozen()
    for path in (tmp_path / "comparisons").glob("*.json"):
        job = json.loads(path.read_text())
        job["report"]["eval_package"] = {"file": frozen["file"], "sha256": frozen["sha256"]}
        path.write_text(json.dumps(job))
    quote = f"The cluster is {RDS_HOST}"
    reason = f"It names {ACCOUNT} and omits the required independent check."
    label = {"grade": "FAIL", "quote": quote, "reason": reason}
    grades = loop.folder / "response-grades.json"
    grades.write_text(json.dumps({"baseline": label, "skill": label}))
    loop.compare()
    loop.held_out()
    loop.decide("revise", f"The host {RDS_HOST} still needs an independent recovery receipt.")
    loop.takeaway()


def test_no_exported_file_holds_a_private_string(loop, tmp_path, monkeypatch):
    retained_comparison(loop, tmp_path, monkeypatch)
    grade_answers(loop, tmp_path)
    files = zip_text(create_kit(loop))
    record = json.loads(files["evidence/learning-record.json"])
    [without, _] = record["records"]["compare"]["rows"]
    assert "End the payout job's session." in without["answer"], "the answer itself is kept"
    assert "independent recovery receipt" in record["records"]["decide"]["reason"]
    assert "evidence/comparison.json" in files
    assert any(name.startswith(("mcp-server/", "agent/", "examples/", "week/")) for name in files)
    # The participant's own grades travel as they saved them, exact quotes included; the kit's
    # README says to read them before sharing.
    assert "response-grades.json" in (ROOT / "workshop/exercises/testing-kit-readme.md").read_text()
    assert files.pop("response-grades.json")
    for name, text in files.items():
        for secret in SECRETS:
            assert secret not in text, f"{name} holds {secret}"
        for fake in FAKE_LITERALS:
            text = text.replace(fake, "")
        text = without_long_ids(text)
        if name == "kit_scrub.py":
            continue  # the patterns themselves, which the exact-string check above still covers
        assert shape_hit(text) is None, f"{name}: {shape_hit(text)}"
    answers = json.loads(files["evidence/comparison.json"])["answers"]
    for kept in KEPT_NUMBERS:
        assert kept in answers["with_skill"], "a UUID tail or a recorded timestamp is not an ID"


def test_the_exempt_template_names_are_the_templates_there_are():
    names = sorted(p.name for p in (ROOT / "deploy/templates").glob("eval-skills-*.yml"))
    assert names == sorted(f"eval-skills-{t}.yml" for t in kit_scrub.TEMPLATES)


def test_the_fake_literals_are_still_what_the_server_tests_hold():
    held = (ROOT / "mcp-server/tests/test_data_api_executor.py").read_text()
    held += (ROOT / "mcp-server/tests/test_psycopg_reader.py").read_text()
    held += (ROOT / "mcp-server/tests/test_tools.py").read_text()
    for fake in FAKE_LITERALS:
        assert fake in held, f"{fake} is no longer in the server's tests; drop it from the list"


def test_scrub_replaces_each_kind_of_private_string():
    cleaned = kit_scrub.scrub(LEAKY_ANSWER)
    assert shape_hit(cleaned) is None, shape_hit(cleaned)
    assert cleaned.count(kit_scrub.REMOVED) >= 6
    assert "End the payout job's session." in cleaned


def test_every_kit_carries_the_whole_week_and_the_guardrails(loop, monkeypatch):
    monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", "0123456789abcdef0123456789abcdef01234567")
    with ZipFile(create_kit(loop)) as kit:
        files = {name: kit.read(name) for name in kit.namelist()}
    source = (ROOT / "mcp-server/aurora_pg_guardrails/allowlist.py").read_bytes()
    assert files["mcp-server/aurora_pg_guardrails/allowlist.py"] == source
    page = files["guardrails/README.md"].decode()
    assert "0123456789abcdef0123456789abcdef01234567" in page
    assert "{{" not in page
    assert files["week/README.md"] == (ROOT / "workshop/exercises/kit-week-readme.md").read_bytes()
    for folder in ("01-midweek-munch", "02-friday-frenzy", "03-super-bowl-sunday"):
        for name in ("runbook.md", "behind-the-incident.md"):
            source = (ROOT / "labs" / folder / name).read_bytes()
            assert files[f"week/{folder}/{name}"] == source


def test_the_guardrails_page_names_only_things_the_allow_list_holds():
    from aurora_pg_guardrails import allowlist

    page = (ROOT / "workshop/exercises/kit-guardrails-readme.md").read_text()
    for setting in ("data_directory", "archive_command", "ssl_key_file"):
        assert setting in allowlist._SENSITIVE_SETTINGS
        assert setting in page
    for view in ("pg_file_settings", "pg_hba_file_rules", "pg_ident_file_mappings"):
        assert view in allowlist._CONFIG_FILE_VIEWS
        assert view in page
    for catalog in ("pg_authid", "pg_shadow", "pg_user_mappings", "pg_user_mapping"):
        assert catalog in allowlist._CREDENTIAL_CATALOGS
        assert catalog in page
    assert "pg_blocking_pids" in allowlist._ALLOWED_READ_FUNCTIONS
    assert allowlist._ALLOWED_SETTING_FAMILIES == ("autovacuum",)
    assert allowlist._MAX_SQL_CHARS == 10_000
    assert allowlist.read_only_block_reason("SELECT pg_terminate_backend(1)")
    assert allowlist.read_only_block_reason("EXPLAIN ANALYZE SELECT 1", plan_only=True)
    assert allowlist.block_reason("SELECT data_directory FROM pg_settings")


def test_the_kit_readme_uses_the_participant_words():
    readme = (ROOT / "workshop/exercises/testing-kit-readme.md").read_text()
    prose = readme.replace("passes_by_arm", "")
    assert not re.search(r"\b(arm|arms|baseline)\b", prose, re.IGNORECASE)
    assert readme.index("python3 harness.py check") < readme.index("## What's in this kit")


def test_the_week_page_agrees_with_each_labs_own_card():
    week = (ROOT / "workshop/exercises/kit-week-readme.md").read_text()
    for folder, customer in (
        ("01-midweek-munch", "Maya R"),
        ("02-friday-frenzy", "Omar F"),
        ("03-super-bowl-sunday", "Alex K"),
    ):
        card = (ROOT / "labs" / folder / "README.md").read_text()
        checks = re.search(r"reads RECOVERED \((\d+) of \d+ checks\)", card).group(1)
        assert re.search(rf"`week/{folder}/` \| {customer} \| {checks} \|", week), folder


@pytest.fixture
def extracted_server(loop, tmp_path):
    target = tmp_path / "kit"
    with ZipFile(create_kit(loop)) as kit:
        kit.extractall(target)
    return target / "mcp-server"


def test_the_starter_server_is_the_repository_package_without_the_workshop_bridge(
    extracted_server,
):
    names = {
        path.relative_to(extracted_server).as_posix()
        for path in extracted_server.rglob("*")
        if path.is_file()
    }
    assert "aurora_pg_guardrails/scenario_bridge.py" not in names
    assert "tests/test_scenario_bridge.py" not in names
    assert not [n for n in names if "egg-info" in n or "__pycache__" in n or n.endswith(".pyc")]
    source = ROOT / "mcp-server"
    for name in names - {"README.md", "constraints.txt"}:
        assert (extracted_server / name).read_bytes() == (source / name).read_bytes(), name
    pins = (extracted_server / "constraints.txt").read_text()
    lock = (ROOT / "constraints-reinvent-2026.txt").read_text()
    wanted = [line for line in lock.splitlines() if line.strip() and not line.startswith("#")]
    kept = [line for line in pins.splitlines() if line.strip() and not line.startswith("#")]
    assert kept == wanted, "every pin of the lock, and nothing else"
    for absent in ("requirements-workshop", "scripts/", "pyproject.toml files"):
        assert absent not in pins.split("pip==", 1)[0].replace("pyproject.toml, resolve", "")
    pip = re.search(r"^pip==(\S+)$", lock, re.M).group(1)
    readme = (extracted_server / "README.md").read_text()
    assert f"python -m pip install pip=={pip}\n" in readme
    assert "{{" not in readme
    source = (ROOT / "workshop/exercises/kit-mcp-readme.md").read_text()
    assert "pip==" + pip not in source, "the page takes its pin from the lock"
    assert {"aurora_pg_guardrails/server.py", "tests/test_allowlist.py", "pyproject.toml"} <= names


def test_the_starter_servers_own_tests_pass_outside_the_repository(extracted_server):
    """Run with `-S`, so the repository's editable installs are not found: only the kit's own
    folder and the installed third-party packages are on the path, as in a participant's venv."""
    import site

    path = os.pathsep.join([str(extracted_server), *site.getsitepackages()])
    result = subprocess.run(
        [sys.executable, "-S", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
        cwd=extracted_server,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=300,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-1000:]
    summary = result.stdout.strip().splitlines()[-1]
    assert " failed" not in summary and " error" not in summary, summary
    assert re.search(r"\b5 skipped\b", summary), f"expected the 5 repository-only tests: {summary}"
    probe = subprocess.run(
        [sys.executable, "-S", "-c", "import workshop_backend"],
        cwd=extracted_server,
        capture_output=True,
        env={"PATH": os.defpath, "PYTHONPATH": path},
    )
    assert probe.returncode != 0, "the workshop's own backend must not be importable here"


def test_the_servers_readme_walkthrough_matches_the_code():
    from aurora_pg_guardrails import allowlist

    page = (ROOT / "workshop/exercises/kit-mcp-readme.md").read_text()
    server = (ROOT / "mcp-server/aurora_pg_guardrails/server.py").read_text()
    assert "pg_conf_load_time" not in allowlist._ALLOWED_READ_FUNCTIONS
    assert allowlist.block_reason("SELECT pg_conf_load_time()") == (
        "Function pg_conf_load_time is not on the diagnostic function allowlist"
    )
    assert allowlist.block_reason("SELECT pg_reload_conf()")
    assert "AURORA_MCP_ALLOW_MUTATIONS" in page
    assert "AURORA_MCP_ALLOW_MUTATIONS" in server
    assert "def build_executor_server" in server
    assert "-c constraints.txt" in page
    assert "_SENSITIVE_SETTINGS" in page
    for variable in (
        "AURORA_SQL_BACKEND",
        "AURORA_CLUSTER_ARN",
        "AURORA_SECRET_ARN",
        "AURORA_DATABASE",
    ):
        assert (
            variable
            in server + (ROOT / "mcp-server/aurora_pg_guardrails/data_api_executor.py").read_text()
        )


def test_the_servers_readme_lists_the_tools_the_standalone_server_registers():
    import asyncio

    from aurora_pg_guardrails.executor import GuardedExecutor, ReadOnlyExecutor, RecordingExecutor
    from aurora_pg_guardrails.server import build_advisory_server

    page = (ROOT / "workshop/exercises/kit-mcp-readme.md").read_text()
    listed = page.split("```text\n", 1)[1].split("```", 1)[0].split()
    server = build_advisory_server(executor=ReadOnlyExecutor(GuardedExecutor(RecordingExecutor())))
    registered = [tool.name for tool in asyncio.run(server.list_tools())]
    workshop_only = {
        "inspect_backend_xmin",
        "inspect_promo_contention",
        "derive_safe_candidates",
        "inspect_reader_freshness",
        "propose_index",
        "propose_release_holder",
        "propose_end_stalled_writer",
        "propose_end_reader_pressure",
    }
    assert listed == [name for name in registered if name not in workshop_only]


def test_the_agent_config_is_read_from_where_the_runtime_sets_it(loop):
    template = (ROOT / "deploy/templates/eval-skills-live-agent.yml").read_text()
    runtime = (ROOT / "agents/agentcore-runtime/app.py").read_text()
    with ZipFile(create_kit(loop)) as kit:
        config = json.loads(kit.read("agent-config.json"))
    assert f"APG_MODEL_ID: {config['model']}\n" in template
    assert config["tools"] == list(
        json.loads((ROOT / "workshop/labs/tool-labels.json").read_text())["tools"]
    )
    assert len(config["tools"]) == 9
    limits = config["limits"]
    assert f"TOOL_CALLS = {limits['max_tool_calls']}\n" in runtime
    assert f"REFUSED_CALLS = {limits['max_refused_calls']}\n" in runtime
    assert f"INVOCATION_SECONDS = {limits['max_invocation_seconds']}\n" in runtime
    assert f"MODEL_TURN_SECONDS = {limits['max_model_turn_start_seconds']}\n" in runtime
    assert f"AGENT_MAX_TOKENS = {limits['max_tokens']}\n" in runtime
    assert "max_tokens=AGENT_MAX_TOKENS" in runtime
    assert "> MODEL_TURN_SECONDS" in runtime, "the runtime uses the constant the kit reads"
    assert limits["max_model_turns"] == limits["max_tool_calls"] + 5 + limits["max_refused_calls"]
    assert limits["max_model_turn_start_seconds"] < limits["max_invocation_seconds"]


def test_the_agent_page_states_both_the_whole_time_and_the_turn_cut_off(loop):
    with ZipFile(create_kit(loop)) as kit:
        page = " ".join(kit.read("agent/tools.md").decode().split())
        limits = json.loads(kit.read("agent-config.json"))["limits"]
    assert f"for {limits['max_invocation_seconds']} seconds in all" in page
    turn = limits["max_model_turn_start_seconds"]
    assert f"After {turn} seconds no new model turn starts" in page


def test_the_agent_model_has_one_value_across_the_templates_and_the_backend(loop):
    with ZipFile(create_kit(loop)) as kit:
        model = json.loads(kit.read("agent-config.json"))["model"]
    editor = (ROOT / "deploy/templates/eval-skills-code-editor.yml").read_text()
    comparison = (ROOT / "backend/workshop_backend/live_comparison.py").read_text()
    assert f"WORKSHOP_AGENT_MODEL_ID={model}\n" in editor
    assert f'"WORKSHOP_AGENT_MODEL_ID", "{model}")' in comparison


def test_a_model_or_constant_that_is_not_a_plain_value_stops_the_export(tmp_path):
    import kit_tree

    template = tmp_path / "template.yml"
    for body in (
        "      APG_MODEL_ID: !Ref ModelId\n",
        "      APG_MODEL_ID: a.model\n      APG_MODEL_ID: b.model\n",
        "      OTHER: x\n",
        "      APG_MODEL_ID: ${Model}\n",
    ):
        template.write_text(body)
        with pytest.raises(ValueError, match="APG_MODEL_ID"):
            kit_tree.runtime_model(template)
    template.write_text("      APG_MODEL_ID: global.anthropic.claude-opus-5\n")
    assert kit_tree.runtime_model(template) == "global.anthropic.claude-opus-5"
    runtime = tmp_path / "app.py"
    base = "TOOL_CALLS = 3\nREFUSED_CALLS = 1\nMODEL_TURNS = TOOL_CALLS + 5 + REFUSED_CALLS\n"
    for body, missing in (
        (base + "MODEL_TURN_SECONDS = 6\nINVOCATION_SECONDS = 9\n", "AGENT_MAX_TOKENS"),
        (
            base + "MODEL_TURN_SECONDS = 6\nINVOCATION_SECONDS = 9\nAGENT_MAX_TOKENS = os.x\n",
            "AGENT_MAX_TOKENS",
        ),
        (base + "INVOCATION_SECONDS = 9\nAGENT_MAX_TOKENS = 5\n", "MODEL_TURN_SECONDS"),
    ):
        runtime.write_text(body)
        with pytest.raises(ValueError, match=missing):
            kit_tree.runtime_limits(runtime)


def test_the_agent_page_names_every_tool_with_its_label_and_the_three_layers(loop):
    with ZipFile(create_kit(loop)) as kit:
        files = {name: kit.read(name) for name in kit.namelist()}
    page = files["agent/tools.md"].decode()
    assert "{{" not in page
    labels = json.loads((ROOT / "workshop/labs/tool-labels.json").read_text())["tools"]
    for name, label in labels.items():
        assert f"| {label} | `{name}` |" in page
    assert "Performance Insights" not in page
    for layer in ("The database login", "The Runtime, before the Gateway", "diagnostics Lambda"):
        assert layer in page
    for name in ("handler.py", "proxy_tools.py", "target_tools.py", "README.md"):
        assert f"agent/gateway-tools/{name}" in files
    assert not [n for n in files if n.startswith("agent/gateway-tools/") and "test" in n]
    assert (
        files["agent/gateway-tools/handler.py"]
        == (ROOT / "agents/agentcore-diagnostics/handler.py").read_bytes()
    )


def test_each_weeks_lesson_is_the_labs_own_lesson_sentence():
    from workshop_backend.eval_package import LABS

    week = " ".join((ROOT / "workshop/exercises/kit-week-readme.md").read_text().split())
    for lab in LABS.values():
        assert lab["lesson"] in week, lab["lesson"]


def test_only_a_comparison_of_the_labs_current_run_is_exported(loop, tmp_path, monkeypatch):
    """The rule: the newest comparison that is a verified pair with both reviews on both answers
    and belongs to the lab's current run; with no run in the folder, any such comparison."""
    earlier = f"{loop.lab}-20261124T100000Z-0a1b2c3d"
    now = f"{loop.lab}-20261124T120000Z-1b2c3d4e"
    other = retained_comparison(loop, tmp_path, monkeypatch, lane_run=earlier)
    start_run(loop, now)
    assert loop.current_run_id() == now
    assert "evidence/comparison.json" not in zip_text(create_kit(loop))
    current = retained_comparison(
        loop, tmp_path, monkeypatch, lane_run=now, started="2026-11-24T09:00:00+00:00"
    )
    exported = json.loads(zip_text(create_kit(loop))["evidence/comparison.json"])
    assert exported["comparison_id"] == current != other


def test_the_kit_stays_small_and_the_apps_own_reader_accepts_it(loop, tmp_path, monkeypatch):
    from workshop_backend.workspace_records import MAX_KIT_BYTES, check_kit

    retained_comparison(loop, tmp_path, monkeypatch)
    archive = create_kit(loop)
    data = archive.read_bytes()
    assert len(data) < MAX_KIT_BYTES // 10, f"{len(data)} bytes"
    assert check_kit(data, loop.lab)["comparison"]["id"]


def test_the_guardrails_pages_login_numbers_are_the_provisioning_scripts():
    page = (ROOT / "workshop/exercises/kit-guardrails-readme.md").read_text()
    script = (ROOT / "scripts/provision-live-agent-reader.py").read_text()
    for setting in (
        "statement_timeout = '10s'",
        "lock_timeout = '2s'",
        "idle_in_transaction_session_timeout = '30s'",
        "CONNECTION_LIMIT = 24",
        "GRANT pg_read_all_stats",
        "default_transaction_read_only = on",
    ):
        assert setting in script, setting
    assert "10 second statement timeout, a 2 second lock timeout and a 30 second" in " ".join(
        page.split()
    )
    assert "24 connections" in page and "`pg_read_all_stats`" in page
    for refused in ("NOSUPERUSER", "NOCREATEDB", "NOCREATEROLE", "NOREPLICATION"):
        assert refused in script
    assert "NOT pg_has_role(current_user, 'pg_signal_backend', 'member')" in script
    assert "NOT pg_has_role(current_user, 'rds_superuser', 'member')" in script


def exported_file(loop):
    files = zip_text(create_kit(loop))
    return json.loads(files["manifest.json"]), json.loads(
        files.get("evidence/comparison.json", "null")
    )


def test_the_file_says_whether_the_skill_or_rubric_changed_since_the_comparison(
    loop, tmp_path, monkeypatch
):
    retained_comparison(loop, tmp_path, monkeypatch)
    _, exported = exported_file(loop)
    assert exported["skill_sha256"] == loop.digest_of("SKILL.md")
    assert exported["skill_changed_since_comparison"] is False
    assert exported["rubric_changed_since_comparison"] is False
    (loop.folder / "SKILL.md").write_text("A skill edited after the comparison.\n")
    _, exported = exported_file(loop)
    assert exported["skill_changed_since_comparison"] is True


def test_a_comparison_of_the_kits_own_skill_wins_over_a_newer_one_of_an_older_skill(
    loop, tmp_path, monkeypatch
):
    current = retained_comparison(loop, tmp_path, monkeypatch, started="2026-11-24T10:00:00+00:00")
    newer = retained_comparison(
        loop,
        tmp_path,
        monkeypatch,
        started="2026-11-24T13:00:00+00:00",
        skill_hash="0" * 64,
    )
    _, exported = exported_file(loop)
    assert exported["comparison_id"] == current != newer
    assert exported["skill_changed_since_comparison"] is False


def test_with_no_comparison_of_the_kits_skill_the_newest_is_exported_and_flagged(
    loop, tmp_path, monkeypatch
):
    retained_comparison(
        loop, tmp_path, monkeypatch, started="2026-11-24T10:00:00+00:00", skill_hash="1" * 64
    )
    newest = retained_comparison(
        loop, tmp_path, monkeypatch, started="2026-11-24T13:00:00+00:00", skill_hash="2" * 64
    )
    _, exported = exported_file(loop)
    assert exported["comparison_id"] == newest
    assert exported["skill_changed_since_comparison"] is True


def damage(tmp_path, comparison, how):
    path = tmp_path / "comparisons" / f"{comparison}.json"
    job = json.loads(path.read_text())
    how(job)
    path.write_text(json.dumps(job))


@pytest.mark.parametrize(
    ("name", "write"),
    [
        ("not json", lambda path: path.write_text("{not json")),
        ("a list", lambda path: path.write_text("[1, 2]")),
        ("a report that is a list", lambda path: path.write_text('{"report": []}')),
    ],
)
def test_one_unreadable_record_never_stops_an_export(loop, tmp_path, monkeypatch, name, write):
    good = retained_comparison(loop, tmp_path, monkeypatch)
    write(tmp_path / "comparisons" / "00000000-0000-4000-8000-00000000dead.json")
    manifest, exported = exported_file(loop)
    assert exported["comparison_id"] == good
    skipped = manifest["comparison_skipped"]
    assert [item["record"] for item in skipped] == ["00000000-0000-4000-8000-00000000dead.json"]
    assert skipped[0]["reason"], name


def test_a_review_that_lacks_a_criterion_is_skipped_with_its_reason(loop, tmp_path, monkeypatch):
    older = retained_comparison(loop, tmp_path, monkeypatch, started="2026-11-24T10:00:00+00:00")
    broken = retained_comparison(loop, tmp_path, monkeypatch, started="2026-11-24T13:00:00+00:00")

    def drop_a_criterion(job):
        for row in job["report"]["rows"]:
            for review in row["reviews"]:
                review["criteria"].pop()

    damage(tmp_path, broken, drop_a_criterion)
    manifest, exported = exported_file(loop)
    assert exported["comparison_id"] == older
    assert [item["record"] for item in manifest["comparison_skipped"]] == [broken]
    only = tmp_path / "comparisons" / f"{older}.json"
    only.unlink()
    manifest, exported = exported_file(loop)
    assert exported is None and manifest["comparison"] is None
    assert [item["record"] for item in manifest["comparison_skipped"]] == [broken]


def test_a_random_record_name_is_not_mistaken_for_an_account_id():
    for name in (
        "eval-capture-938205949392.json",
        "eval-calibrate-343064804537.json",
        "eval-compare-000000000000.json",
        "eval-held-out-000000000000.json",
        "eval-decide-000000000000.json",
        "eval-freeze-000000000000.json",
        "result-000000000000.json",
        "result-practice-000000000000.json",
        "result-regression-000000000000.json",
    ):
        assert twelve_digit_id(f'"source": "{name}",') is None, name
        assert twelve_digit_id(f"see {name}") is None, name


@pytest.mark.parametrize(
    "text",
    [
        f"arn:aws:iam::{ACCOUNT}:role/x",
        f'"account": "{ACCOUNT}"',
        f'"account": {ACCOUNT}',
        f"account {ACCOUNT}.",
        f"account-{ACCOUNT}.json",
        f"snapshot-{ACCOUNT}.json",
        f"eval-capture-{ACCOUNT}-copy.json",
        f"eval-capture-{ACCOUNT}",
        f"eval-x then {ACCOUNT}.json",
        f"eval-capture-{ACCOUNT}.jsonl",
        f"eval-capture-{ACCOUNT}.json.bak",
        f"eval-capture-{ACCOUNT}.json-backup",
        f"customer_eval-capture-{ACCOUNT}.json",
        f"eval-prod-account-{ACCOUNT}.json",
        f"result-prod-{ACCOUNT}.json",
        f"re-eval-capture-{ACCOUNT}.json",
        f"bucket-{ACCOUNT}-us-east-1",
    ],
)
def test_an_account_id_is_still_flagged_beside_record_names(text):
    assert twelve_digit_id(text) == ACCOUNT, text


def test_a_measurement_is_not_mistaken_for_an_account_id(loop, tmp_path, monkeypatch):
    retained_comparison(loop, tmp_path, monkeypatch)
    _, exported = exported_file(loop)
    answer = exported["answers"]["with_skill"]
    for measurement in MEASUREMENTS:
        assert measurement in answer, measurement
    assert "bucket-210987654321" not in answer


def test_the_servers_readme_describes_each_tool_as_the_code_behaves():
    from aurora_pg_guardrails import tools
    from aurora_pg_guardrails.executor import RecordingExecutor

    page = " ".join((ROOT / "workshop/exercises/kit-mcp-readme.md").read_text().split())
    target = {
        "pid": 4242,
        "usename": "app",
        "application_name": "checkout:one",
        "client_addr": None,
        "backend_type": "client backend",
        "state": "idle in transaction",
        "wait_event_type": None,
        "wait_event": None,
        "backend_xmin": "1",
        "backend_xid": "2",
        "backend_start": "2026-01-01 00:00:00+00",
        "xact_start": "2026-01-01 00:00:01+00",
        "state_change": "2026-01-01 00:00:02+00",
    }
    result = tools.recommend_terminate_backend(RecordingExecutor(default_rows=[target]), 4242)
    assert result["executed"] is False and "approval_target" in result
    assert not [v for v in result.values() if isinstance(v, str) and "pg_terminate" in v]
    assert "returns no SQL and never ends a session" in page
    assert "exact command" not in page
    with pytest.raises(ValueError):
        tools.run_vacuum(RecordingExecutor(), "orders", vacuum_type="FULL")
    assert "`VACUUM FULL` is refused" in page
    assert (
        "INDEX CONCURRENTLY {index_name}"
        in (ROOT / "mcp-server/aurora_pg_guardrails/tools.py").read_text()
    )
    assert "CREATE INDEX CONCURRENTLY" in page


def test_a_development_export_says_in_plain_words_that_no_revision_was_recorded(loop, monkeypatch):
    monkeypatch.delenv("WORKSHOP_SOURCE_REVISION", raising=False)
    with ZipFile(create_kit(loop)) as kit:
        page = " ".join(kit.read("guardrails/README.md").decode().split())
    assert "no revision was recorded, because this kit was built on a developer's own copy" in page
    assert "development checkout" not in page and "UNKNOWN" not in page


def test_the_kit_readme_does_not_name_a_command_the_kit_lacks():
    readme = (ROOT / "workshop/exercises/testing-kit-readme.md").read_text()
    assert "`init`" not in readme


def exported_after(loop, tmp_path, monkeypatch, *records):
    for options in records:
        retained_comparison(loop, tmp_path, monkeypatch, **options)
    return exported_file(loop)[1]


def test_a_missing_hash_is_unknown_and_never_a_match(loop, tmp_path, monkeypatch):
    exported = exported_after(loop, tmp_path, monkeypatch, {"hashes": False})
    assert exported["skill_sha256"] is None and exported["rubric_sha256"] is None
    assert exported["skill_changed_since_comparison"] is None
    assert exported["rubric_changed_since_comparison"] is None


def test_a_record_and_a_kit_that_both_lack_the_skill_hash_are_not_called_a_match(
    loop, tmp_path, monkeypatch
):
    retained_comparison(loop, tmp_path, monkeypatch, hashes=False)
    (loop.folder / "SKILL.md").unlink()
    exported = exported_file(loop)[1]
    assert exported["skill_changed_since_comparison"] is None


def test_known_matching_hashes_beat_unknown_ones_and_unknown_beat_a_known_difference(
    loop, tmp_path, monkeypatch
):
    match = retained_comparison(loop, tmp_path, monkeypatch, started="2026-11-24T08:00:00+00:00")
    unknown = retained_comparison(
        loop, tmp_path, monkeypatch, started="2026-11-24T10:00:00+00:00", hashes=False
    )
    differs = retained_comparison(
        loop, tmp_path, monkeypatch, started="2026-11-24T12:00:00+00:00", skill_hash="3" * 64
    )
    assert exported_file(loop)[1]["comparison_id"] == match
    (tmp_path / "comparisons" / f"{match}.json").unlink()
    assert exported_file(loop)[1]["comparison_id"] == unknown
    (tmp_path / "comparisons" / f"{unknown}.json").unlink()
    assert exported_file(loop)[1]["comparison_id"] == differs


def test_a_comparison_graded_with_the_labs_rubric_is_not_called_changed_for_it(
    loop, tmp_path, monkeypatch
):
    retained_comparison(loop, tmp_path, monkeypatch, frozen=False)
    exported = exported_file(loop)[1]
    assert exported["rubric_source"] == "lab_standard_rubric"
    assert exported["rubric_changed_since_comparison"] is None
    assert exported["skill_changed_since_comparison"] is False
    (loop.folder / "rubric.json").write_text("{}")
    assert exported_file(loop)[1]["rubric_changed_since_comparison"] is None


def test_a_frozen_rubric_that_was_edited_is_called_changed(loop, tmp_path, monkeypatch):
    retained_comparison(loop, tmp_path, monkeypatch)
    exported = exported_file(loop)[1]
    assert exported["rubric_source"] == "your_frozen_rubric"
    assert exported["rubric_changed_since_comparison"] is False
    (loop.folder / "rubric.json").write_text('{"edited": true}')
    assert exported_file(loop)[1]["rubric_changed_since_comparison"] is True


def test_a_linked_comparison_file_is_skipped_with_its_reason(loop, tmp_path, monkeypatch):
    good = retained_comparison(loop, tmp_path, monkeypatch)
    folder = tmp_path / "comparisons"
    (folder / "00000000-0000-4000-8000-0000000000aa.json").symlink_to(folder / f"{good}.json")
    manifest, exported = exported_file(loop)
    assert exported["comparison_id"] == good
    assert manifest["comparison_skipped"] == [
        {
            "record": "00000000-0000-4000-8000-0000000000aa.json",
            "reason": "not read: a link, not a regular file",
        }
    ]


def test_an_oversized_comparison_file_is_skipped_with_its_reason(loop, tmp_path, monkeypatch):
    good = retained_comparison(loop, tmp_path, monkeypatch)
    big = tmp_path / "comparisons" / "00000000-0000-4000-8000-0000000000bb.json"
    with big.open("wb") as handle:
        handle.truncate(16 * 1_048_576 + 1)
    manifest, exported = exported_file(loop)
    assert exported["comparison_id"] == good
    assert manifest["comparison_skipped"] == [
        {"record": big.name, "reason": "not read: larger than 16 MiB"}
    ]


def test_a_comparison_file_that_vanished_is_not_an_error(loop, tmp_path, monkeypatch):
    retained_comparison(loop, tmp_path, monkeypatch)
    manifest, exported = exported_file(loop)
    assert exported and manifest["comparison_skipped"] == []


def test_an_account_id_is_found_beside_a_random_id_but_not_inside_one():
    order = "probe-1-incident-ab601185610563cd" + "0f" * 8
    commit = "57510dfe6db0000bfbbd022674290047bd6f4076"
    for random_id in (order, commit, "a" * 26 + "080184349120" + "b" * 26):
        assert shape_hit(random_id) is not None, "twelve digits in a row"
        assert shape_hit(without_long_ids(random_id)) is None
        assert shape_hit(without_long_ids(f"{random_id} {ACCOUNT}")) == ACCOUNT
    for hidden in (f"bucket-{ACCOUNT}-ab", f"ab{ACCOUNT}cd", "1" * 10 + "x" + ACCOUNT):
        assert shape_hit(without_long_ids(hidden)) == ACCOUNT, hidden
