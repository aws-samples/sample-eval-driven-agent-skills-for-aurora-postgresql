"""``workshop.py psql <lab>``: the CLI's refusals and environment, and the named queries' text.

The CLI tests run the real ``scripts/workshop.py`` with a fake ``psql`` first on ``PATH`` that
records the command line and environment it was started with. The live test
(``test_psql_toolkit_live.py``) runs the queries in a real psql.
"""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest
from aurora_pg_guardrails.allowlist import block_reason, read_only_block_reason
from workshop_backend.lab_names import shown_lab

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import psql_session  # noqa: E402
from lane import AUTHORED_LOCK_WAIT_SECONDS  # noqa: E402

FOLDERS = {
    "midweek": "01-midweek-munch",
    "friday": "02-friday-frenzy",
    "superbowl": "03-super-bowl-sunday",
}
RUNS = {
    "midweek": "midweek-20260930T021550Z-0393b4bc",
    "friday": "friday-20260930T021550Z-0393b4bc",
    "superbowl": "superbowl-20260930T021550Z-0393b4bc",
}
COMMON = [
    "help",
    "sessions",
    "waits",
    "blockers",
    "longest",
    "settings",
    "tables",
    "statements",
]
SPECIFIC = {
    "midweek": ["orders", "backends", "headroom", "pins"],
    "friday": ["lockgraph", "rowlocks", "owners", "checkouts", "payouts"],
    "superbowl": ["slot", "orders", "deadtuples", "vacuum", "horizon", "holders", "owners"],
}
SECRET = "s3cret-pw-value"
BANNER_WARNING = (
    "Signed in as the workshop's admin login. This session starts read-only, which stops writes "
    "but not ending other sessions (pg_terminate_backend), and SET turns it off: one wrong "
    "command can fail your lab."
)
SET_LINE = re.compile(r"^\s*\\set (\w+) '(.*)'$", re.MULTILINE)
HELP_ROW = re.compile(r"\('(:\w+|\\watch 5)', '([^']*(?:''[^']*)*)'\)")


def lab_files(lab):
    """The files that make up ``lab``'s session: the shared queries, then the lab's own."""
    return [ROOT / "labs/psql-common.sql", ROOT / "labs" / FOLDERS[lab] / "psqlrc"]


def queries(lab):
    """The lab's named queries: name to every statement it can hold (``:statements`` has two)."""
    found = {}
    for path in lab_files(lab):
        for name, value in SET_LINE.findall(path.read_text()):
            statement = value.replace("''", "'").replace("\\\\", "\\")
            if statement.endswith(";"):
                found.setdefault(name, []).append(statement)
    return found


def help_rows(lab):
    """The shortcuts ``:help`` lists, with their descriptions."""
    return dict(HELP_ROW.findall(queries(lab)["help"][0]))


@pytest.mark.parametrize("lab", FOLDERS)
def test_each_lab_has_exactly_the_named_queries_the_guide_promises(lab):
    assert sorted(queries(lab)) == sorted(COMMON + SPECIFIC[lab])


@pytest.mark.parametrize("lab", FOLDERS)
def test_help_lists_every_shortcut_once_and_the_watch_repeat(lab):
    listed = help_rows(lab)
    assert sorted(listed) == sorted([f":{name}" for name in queries(lab)] + ["\\watch 5"])
    assert all(description.strip() for description in listed.values())


def expand(statement, lab, **variables):
    """The statement after psql replaces each ``:'name'`` with a quoted literal."""
    values = {"run_id": RUNS[lab], "proxy_name": "dat432-proxy", "aws_region": "us-east-1"}
    values.update(variables)
    for name, value in values.items():
        statement = statement.replace(f":'{name}'", "'" + value + "'")
    return statement


@pytest.mark.parametrize("variables", [{}, {"proxy_name": "", "aws_region": "", "run_id": ""}])
@pytest.mark.parametrize("lab", FOLDERS)
def test_every_named_query_passes_the_agents_read_only_guard(lab, variables):
    for name, statements in queries(lab).items():
        for statement in statements:
            sql = expand(statement, lab, **variables)
            assert ":'" not in sql, f"{name} keeps an unexpanded variable"
            assert block_reason(sql) is None, name
            assert read_only_block_reason(sql) is None, name


@pytest.mark.parametrize("lab", FOLDERS)
def test_every_named_query_is_one_select_statement(lab):
    for name, statements in queries(lab).items():
        for statement in statements:
            assert statement.startswith("SELECT "), name
            assert statement.count(";") == 1, f"{name} must be exactly one statement"
            outside = re.sub(r"'(?:[^']|'')*'", "", statement)
            assert "\\" not in outside, f"{name} would be cut by a backslash command"


@pytest.mark.parametrize("lab", FOLDERS)
def test_a_named_query_that_reads_the_run_binds_it_as_a_literal(lab):
    for name, statements in queries(lab).items():
        for statement in statements:
            assert "run_id = " not in statement or "run_id = :'run_id'" in statement, name


def test_the_options_are_the_ones_the_banner_promises():
    assert psql_session.PG_OPTIONS == (
        "-c default_transaction_read_only=on -c statement_timeout=15s -c lock_timeout=1s "
        "-c idle_in_transaction_session_timeout=60s -c idle_session_timeout=20min"
    )
    for folder in FOLDERS.values():
        text = (ROOT / "labs" / folder / "psqlrc").read_text()
        assert BANNER_WARNING in text.replace("''", "'")
        assert "Statements stop after 15 seconds, lock waits after 1 second." in text
        assert "\\\\watch 5 after one to repeat it every 5 seconds" in text


# --- the command line -------------------------------------------------------------------

FAKE_PSQL = """#!{python}
import json, os, sys
with open(os.environ["FAKE_PSQL_OUT"], "w") as handle:
    json.dump({{"argv": sys.argv[1:], "env": dict(os.environ)}}, handle)
print("fake psql ran")
"""


@pytest.fixture
def host(tmp_path):
    """A workspace, a fake psql first on PATH, and a local-database environment."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "psql"
    fake.write_text(FAKE_PSQL.format(python=sys.executable))
    fake.chmod(0o755)
    comparisons = tmp_path / "comparisons"
    comparisons.mkdir()
    environment = {
        "PATH": f"{bin_dir}{os.pathsep}{os.defpath}",
        "PYTHONDONTWRITEBYTECODE": "1",
        "AGENTEATS_COMPARISON_DIR": str(comparisons),
        "FAKE_PSQL_OUT": str(tmp_path / "psql-call.json"),
        "PGHOST": "127.0.0.1",
        "PGPORT": "5432",
        "PGDATABASE": "workshop",
        "PGUSER": "workshop",
        "PGPASSWORD": SECRET,
        "PGSSLMODE": "disable",
    }
    return {"tmp": tmp_path, "workspace": tmp_path / "my-work", "env": environment}


def run_psql(host, lab, *extra, env=None, remove=()):
    environment = {**host["env"], **(env or {})}
    for name in remove:
        environment.pop(name, None)
    return subprocess.run(  # noqa: S603 - this interpreter and the repository's own CLI
        [
            sys.executable,
            str(ROOT / "scripts/workshop.py"),
            "psql",
            lab,
            *extra,
            "--workspace",
            str(host["workspace"]),
        ],
        capture_output=True,
        text=True,
        env=environment,
        timeout=120,
    )


def psql_call(host):
    return json.loads(Path(host["env"]["FAKE_PSQL_OUT"]).read_text())


def psql_started(host):
    return Path(host["env"]["FAKE_PSQL_OUT"]).exists()


def point_at_run(host, lab, run=None):
    live = host["workspace"] / FOLDERS[lab] / "live"
    live.mkdir(parents=True, exist_ok=True)
    (live / "current.txt").write_text((run or RUNS[lab]) + "\n")


@pytest.mark.parametrize("lab", FOLDERS)
def test_the_session_starts_read_only_and_bounded_with_the_labs_queries(host, lab):
    point_at_run(host, lab)
    result = run_psql(host, lab, env={"PGOPTIONS": "-c default_transaction_read_only=off"})
    assert result.returncode == 0, result.stderr
    call = psql_call(host)
    assert call["argv"] == ["-v", f"run_id={RUNS[lab]}"]
    environment = call["env"]
    assert environment["PGOPTIONS"] == (
        "-c default_transaction_read_only=on -c statement_timeout=15s -c lock_timeout=1s "
        "-c idle_in_transaction_session_timeout=60s -c idle_session_timeout=20min"
    )
    assert environment["PGAPPNAME"] == "incident-lab-psql"
    assert environment["PSQLRC"] == str(ROOT / "labs" / FOLDERS[lab] / "psqlrc")
    assert (environment["PGHOST"], environment["PGDATABASE"]) == ("127.0.0.1", "workshop")


def test_the_password_reaches_psql_but_is_never_printed(host):
    result = run_psql(host, "midweek")
    assert result.returncode == 0, result.stderr
    assert psql_call(host)["env"]["PGPASSWORD"] == SECRET
    assert SECRET not in result.stdout + result.stderr


def test_a_lab_with_no_run_passes_an_empty_run_id(host):
    result = run_psql(host, "friday")
    assert result.returncode == 0, result.stderr
    assert psql_call(host)["argv"] == ["-v", "run_id="]


@pytest.mark.parametrize("lab", FOLDERS)
def test_inspect_runs_the_labs_inspect_sql_once_without_the_session_queries(host, lab):
    point_at_run(host, lab)
    result = run_psql(host, lab, "--inspect")
    assert result.returncode == 0, result.stderr
    call = psql_call(host)
    inspect_sql = ROOT / "labs" / FOLDERS[lab] / "inspect.sql"
    assert call["argv"] == ["-v", f"run_id={RUNS[lab]}", "-X", "-f", str(inspect_sql)]
    assert call["env"]["PGOPTIONS"] == psql_session.PG_OPTIONS
    assert call["env"]["PGAPPNAME"] == "incident-lab-psql"


@pytest.mark.parametrize("lab", FOLDERS)
def test_a_census_with_no_run_says_to_start_one_and_never_starts_psql(host, lab):
    result = run_psql(host, lab, "--inspect")
    assert result.returncode == 2, result.stdout + result.stderr
    assert result.stderr.startswith(f"STOP: No live run for {shown_lab(lab)}")
    assert f"run psql {shown_lab(lab)} --inspect again" in result.stderr
    assert not psql_started(host)


def write_job(directory, lab, status="RUNNING"):
    job_id = str(uuid4())
    body = {"id": job_id, "status": status, "report": {"scenario": lab}}
    (directory / f"{job_id}.json").write_text(json.dumps(body))


@pytest.mark.parametrize(
    ("lab", "running"),
    [
        ("midweek", "midweek"),
        ("friday", "friday"),
        ("superbowl", "superbowl"),
        ("friday", "midweek"),
    ],
)
@pytest.mark.parametrize("flags", [(), ("--inspect",)])
def test_psql_is_refused_while_any_comparison_runs(host, lab, running, flags):
    write_job(host["tmp"] / "comparisons", running)
    result = run_psql(host, lab, *flags)
    assert result.returncode == 2, result.stdout + result.stderr
    assert f"A comparison is running ({running})" in result.stderr
    assert "would appear in the sessions the agent reads" in result.stderr
    assert not psql_started(host)


def test_a_finished_comparison_does_not_block_the_session(host):
    write_job(host["tmp"] / "comparisons", "midweek", status="COMPLETE")
    assert run_psql(host, "midweek").returncode == 0


def test_the_refusal_comes_before_psql_or_the_environment_are_checked(host):
    write_job(host["tmp"] / "comparisons", "midweek")
    result = run_psql(host, "midweek", env={"PATH": os.defpath}, remove=("PGHOST",))
    assert "A comparison is running" in result.stderr


def test_a_missing_psql_fails_with_what_to_do(host, tmp_path):
    no_psql = tmp_path / "no-psql"
    no_psql.mkdir()
    result = run_psql(host, "midweek", env={"PATH": str(no_psql)})
    assert result.returncode == 2
    assert result.stderr.startswith("STOP: psql is not on PATH.")
    assert "install the PostgreSQL 15 or later client" in result.stderr


@pytest.mark.parametrize("missing", [["PGHOST"], ["PGDATABASE"], ["PGHOST", "PGDATABASE"]])
def test_missing_host_settings_fail_with_what_to_do(host, missing):
    result = run_psql(host, "friday", remove=missing)
    assert result.returncode == 2
    assert f"psql needs {' and '.join(missing)}" in result.stderr
    assert "~/.bashrc" in result.stderr
    assert not psql_started(host)


def test_a_proxy_endpoint_is_refused_like_the_lanes_refuse_it(host):
    proxy = "dat432.proxy-abc.us-east-1.rds.amazonaws.com"
    result = run_psql(host, "midweek", env={"PGHOST": proxy})
    assert result.returncode == 2
    assert "RDS Proxy" in result.stderr
    assert not psql_started(host)


def test_a_plaintext_mode_is_refused_for_the_aurora_writer(host):
    writer = "w.cluster-abc.us-east-1.rds.amazonaws.com"
    result = run_psql(host, "midweek", env={"PGHOST": writer})
    assert result.returncode == 2
    assert "PGSSLMODE=disable" in result.stderr
    assert not psql_started(host)


def test_the_aurora_writer_is_verified_in_full(host):
    writer = "w.cluster-abc.us-east-1.rds.amazonaws.com"
    result = run_psql(
        host,
        "midweek",
        env={"PGHOST": writer, "PGSSLROOTCERT": "/ca.pem"},
        remove=("PGSSLMODE",),
    )
    assert result.returncode == 0, result.stderr
    environment = psql_call(host)["env"]
    assert (environment["PGSSLMODE"], environment["PGSSLROOTCERT"]) == ("verify-full", "/ca.pem")


def test_a_run_pointer_that_names_another_lab_is_refused(host):
    point_at_run(host, "midweek", run=RUNS["friday"])
    result = run_psql(host, "midweek")
    assert result.returncode == 2
    assert "does not name a midweek run" in result.stderr
    assert not psql_started(host)


def listing(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))


@pytest.mark.parametrize("flags", [(), ("--inspect",)])
def test_psql_takes_no_lock_and_writes_no_journal_record(host, flags):
    point_at_run(host, "midweek")
    folder = host["workspace"] / FOLDERS["midweek"]
    (folder / "journal").mkdir()
    before = listing(host["workspace"])
    assert run_psql(host, "midweek", *flags).returncode == 0
    assert listing(host["workspace"]) == before
    assert not list((folder / "journal").iterdir())
    assert not list(folder.rglob("*.lock"))


def test_locks_another_command_holds_do_not_stop_the_session(host):
    point_at_run(host, "midweek")
    live = host["workspace"] / FOLDERS["midweek"] / "live"
    with (
        (live / ".command.lock").open("w") as command,
        (live / ".authored.lock").open("w") as authored,
    ):
        fcntl.flock(command, fcntl.LOCK_EX)
        fcntl.flock(authored, fcntl.LOCK_EX)
        started = time.monotonic()
        result = run_psql(host, "midweek")
    assert result.returncode == 0, result.stderr
    assert time.monotonic() - started < AUTHORED_LOCK_WAIT_SECONDS - 0.5


def test_the_help_lists_psql_and_its_option():
    result = subprocess.run(  # noqa: S603 - this interpreter and the repository's own CLI
        [sys.executable, str(ROOT / "scripts/workshop.py"), "--help"],
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=120,
    )
    assert "psql" in result.stdout and "--inspect" in result.stdout
