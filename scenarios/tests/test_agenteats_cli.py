from argparse import Namespace

import pytest
from aurora_pg_scenarios.agenteats import cli, journey
from aurora_pg_scenarios.agenteats.schema import create_statements, index_statements


class RecordingRunner:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql: str):
        self.statements.append(sql)
        return []


def test_upgrade_schema_applies_only_idempotent_ddl_and_indexes(monkeypatch, capsys):
    runner = RecordingRunner()
    monkeypatch.setattr(cli, "_make_runner", lambda: runner)

    assert cli._cmd_upgrade_schema(Namespace()) == 0
    assert runner.statements == [
        *create_statements(),
        *index_statements(),
        journey.participant_timeline_sql(),
    ]
    inserts = [statement for statement in runner.statements if "INSERT INTO" in statement]
    assert len(inserts) == 1, "the only write is the participant timeline backfill"
    assert "agenteats.storefront_order_status" in inserts[0]
    assert "NOT EXISTS" in inserts[0], "orders that already have a timeline are left alone"
    assert not any("TRUNCATE" in statement for statement in runner.statements)
    assert not any("ANALYZE" in statement for statement in runner.statements)
    assert "without reseeding participant data" in capsys.readouterr().out


def test_upgrade_schema_is_exposed_as_an_operator_command(monkeypatch):
    called = False

    def upgrade(_args):
        nonlocal called
        called = True
        return 0

    monkeypatch.setattr(cli, "_cmd_upgrade_schema", upgrade)

    assert cli.main(["upgrade-schema"]) == 0
    assert called is True


@pytest.mark.parametrize("operation", [cli._cmd_provision, cli._cmd_reset, cli._cmd_cleanup])
@pytest.mark.parametrize("target", [None, "unrelated:5432/workshop"])
def test_destructive_maintenance_refuses_before_opening_a_connection(
    monkeypatch, operation, target
):
    monkeypatch.setenv("AURORA_SQL_BACKEND", "psycopg")
    monkeypatch.setenv("PGHOST", "reviewed")
    monkeypatch.setenv("PGDATABASE", "workshop")
    monkeypatch.setenv("PGPORT", "5432")
    monkeypatch.setattr(
        cli, "_make_runner", lambda: pytest.fail("connection opened before refusal")
    )
    with pytest.raises(ValueError, match="destructive maintenance refused"):
        operation(Namespace(expected_target=target))


def test_cleanup_executes_only_the_owned_schema_after_exact_target_confirmation(monkeypatch):
    from aurora_pg_scenarios.agenteats.cleanup import cleanup_statements

    runner = RecordingRunner()
    monkeypatch.setenv("AURORA_SQL_BACKEND", "psycopg")
    monkeypatch.setenv("PGHOST", "reviewed")
    monkeypatch.setenv("PGDATABASE", "workshop")
    monkeypatch.setenv("PGPORT", "5432")
    monkeypatch.setattr(cli, "_make_runner", lambda: runner)
    assert cli._cmd_cleanup(Namespace(expected_target="reviewed:5432/workshop")) == 0
    assert runner.statements == cleanup_statements()
