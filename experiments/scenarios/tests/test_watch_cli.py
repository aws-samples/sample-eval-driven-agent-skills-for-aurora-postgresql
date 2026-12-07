"""watch: a read-only verb with one journal record, no lock and no session in a comparison."""

import importlib.util
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from test_lane import held_elsewhere

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/workshop.py"
#: Everything that could reach AWS or a database, and the colour switch, is removed.
HOST_PREFIXES = ("WORKSHOP_", "AWS_", "MIDWEEK_", "PG", "AGENTEATS_", "AURORA_", "NO_COLOR")
SECTIONS = ["PHASE", "AGENT", "DATABASE", "INCIDENT"]


def environment(workspace, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(HOST_PREFIXES)}
    env["AGENTEATS_COMPARISON_DIR"] = str(workspace / "comparisons")
    return env | (extra or {})


def command(workspace, *arguments):
    return [sys.executable, str(SCRIPT), *arguments, "--workspace", str(workspace)]


def run(workspace, *arguments, extra=None):
    return subprocess.run(  # noqa: S603 - repository-owned CLI and fixed arguments
        command(workspace, *arguments),
        capture_output=True,
        text=True,
        env=environment(workspace, extra),
        timeout=60,
    )


def watch_records(workspace):
    folder = workspace / "01-midweek-munch/journal"
    records = [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]
    return [record for record in records if record["argv"][0] == "watch"]


def test_watch_once_prints_four_plain_sections_without_aws_or_a_database(tmp_path):
    result = run(tmp_path, "watch", "midweek", "--once")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert [line for line in lines if line in SECTIONS] == SECTIONS
    assert lines[0].startswith("$ watch midweek · run none · NO LIVE RUN")
    assert "  Database Insights: unavailable on this host." in lines
    assert "\x1b" not in result.stdout, "not a terminal, so no colour and no redraw"


def test_during_a_comparison_watch_opens_no_session_even_with_a_database_named(tmp_path):
    comparisons = tmp_path / "comparisons"
    comparisons.mkdir()
    job = {"id": "j", "status": "RUNNING", "phase": "Starting", "report": {"scenario": "friday"}}
    (comparisons / "job.json").write_text(json.dumps(job))
    result = run(tmp_path, "watch", "midweek", "--once", extra={"PGHOST": "writer.invalid"})
    assert result.returncode == 0, result.stderr
    assert "  Sessions (pg_stat_activity): after the comparison." in result.stdout.splitlines()
    (comparisons / "job.json").unlink()
    result = run(tmp_path, "watch", "midweek", "--once", extra={"PGHOST": "writer.invalid"})
    assert "  Sessions (pg_stat_activity): unavailable on this host (LaneRefused)." in result.stdout


def test_watch_writes_one_read_record_and_runs_while_a_live_command_holds_the_lock(tmp_path):
    assert run(tmp_path, "init", "midweek").returncode == 0
    with held_elsewhere(tmp_path, "midweek"):
        result = run(tmp_path, "watch", "midweek", "--once", "--plain")
    assert result.returncode == 0, result.stderr
    (record,) = watch_records(tmp_path)
    assert record["argv"] == ["watch", "midweek", "--once", "--plain"]
    assert (record["locked"], record["files"], record["outcome"]) == (False, [], "done")


def test_ctrl_c_ends_watch_cleanly_with_one_record(tmp_path):
    assert run(tmp_path, "init", "midweek").returncode == 0
    child = subprocess.Popen(  # noqa: S603 - repository-owned CLI and fixed arguments
        command(tmp_path, "watch", "midweek", "--plain"),
        stdout=subprocess.PIPE,
        text=True,
        env=environment(tmp_path),
    )
    assert child.stdout.readline().startswith("$ watch midweek")
    child.send_signal(signal.SIGINT)
    assert child.wait(timeout=30) == 0
    child.stdout.close()
    (record,) = watch_records(tmp_path)
    assert record["outcome"] == "done"


def load_cli():
    spec = importlib.util.spec_from_file_location("workshop_cli_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeSession:
    """The driver boundary: records how it was opened and what ran before anything else."""

    def __init__(self, fail_on=None):
        self.fail_on, self.statements, self.closed = fail_on, [], False

    def execute(self, statement):
        self.statements.append(statement)
        if statement == self.fail_on:
            raise RuntimeError("cannot apply the setting")
        return self

    def fetchall(self):
        return []

    def close(self):
        self.closed = True


@pytest.fixture
def local_writer(monkeypatch):
    for name, value in {
        "PGHOST": "127.0.0.1",
        "PGPORT": "5432",
        "PGDATABASE": "agenteats",
        "PGSSLMODE": "disable",
    }.items():
        monkeypatch.setenv(name, value)


def test_the_connector_names_the_session_and_applies_the_limits_before_any_query(
    monkeypatch, local_writer
):
    import psycopg
    from psycopg.rows import dict_row

    session, opened = FakeSession(), {}

    def connect(**parameters):
        opened.update(parameters)
        return session

    monkeypatch.setattr(psycopg, "connect", connect)
    assert load_cli().watch_connection() is session
    assert opened["application_name"] == "incident-lab-watch"
    assert opened["row_factory"] is dict_row
    assert opened["target_session_attrs"] == "read-write"
    assert session.statements == [
        "SET default_transaction_read_only = on",
        "SET statement_timeout = 2000",
    ]
    assert not session.closed


def test_the_connector_closes_the_session_when_a_setting_cannot_be_applied(
    monkeypatch, local_writer
):
    import psycopg

    session = FakeSession(fail_on="SET statement_timeout = 2000")
    monkeypatch.setattr(psycopg, "connect", lambda **parameters: session)
    with pytest.raises(RuntimeError, match="cannot apply"):
        load_cli().watch_connection()
    assert session.closed


def test_watch_once_opens_no_session_while_a_fresh_comparison_runs(
    tmp_path, monkeypatch, capsys, local_writer
):
    comparisons = tmp_path / "comparisons"
    comparisons.mkdir()
    job = {"id": "j", "status": "RUNNING", "phase": "Starting", "report": {"scenario": "friday"}}
    (comparisons / "job.json").write_text(json.dumps(job))
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(comparisons))
    monkeypatch.delenv("AWS_REGION", raising=False)
    cli = load_cli()

    def forbidden(*arguments, **keywords):
        raise AssertionError("watch opened a database session during a comparison")

    monkeypatch.setattr(cli, "watch_connection", forbidden)
    args = cli.argument_parser(tmp_path).parse_args(
        ["watch", "midweek", "--once", "--workspace", str(tmp_path)]
    )
    assert cli.watch_command(args) == 0
    out = capsys.readouterr().out.splitlines()
    assert "  Sessions (pg_stat_activity): after the comparison." in out


class ClosingSession(FakeSession):
    """A driver session that, like psycopg's connection, closes when its block ends."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def test_a_read_that_fails_still_closes_the_session():
    import observe

    session = ClosingSession(fail_on=observe.ACTIVITY_SQL)
    with pytest.raises(RuntimeError):
        observe.read_database(lambda: session, "midweek")
    assert session.closed
    assert session.statements[:2] == list(observe.READ_ONLY)
