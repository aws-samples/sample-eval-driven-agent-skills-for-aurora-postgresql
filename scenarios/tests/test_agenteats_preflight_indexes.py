"""Preflight must name the indexes it expects, not count them.

A count-only check passed on a cluster whose `storefront_order_status_order_idx` was a
plain btree where the code needs a unique one, so every participant checkout failed on
`ON CONFLICT` with 42P10 while every preflight gate reported green.
"""

from pathlib import Path

import pytest
from aurora_pg_scenarios.agenteats import preflight
from aurora_pg_scenarios.agenteats.schema import SCHEMA, expected_indexes


class IndexRunner:
    """Answers the index census with whatever the test wants the cluster to look like."""

    def __init__(self, indexes: dict[str, bool]):
        self.indexes = indexes
        self.statements: list[str] = []

    def execute(self, sql: str):
        self.statements.append(sql)
        return [{"name": name, "is_unique": unique} for name, unique in self.indexes.items()]


def _indexes_check(runner) -> preflight.PreflightCheck:
    checks = preflight.build_checks(runner, skills_root=Path("/nonexistent"), env={})
    return next(check for check in checks if check.name == "indexes")


def test_expected_indexes_covers_both_ddl_and_the_index_list():
    expected = expected_indexes()

    # From INDEXES.
    assert expected["order_items_order_idx"] is False
    assert expected["workshop_replay_runs_one_active_participant_idx"] is True
    # From DDL, beside its CREATE TABLE. The count-only check could never see this one.
    assert expected["storefront_order_status_order_stage_uq"] is True


def test_expected_indexes_drops_the_index_the_unique_one_replaced():
    assert "storefront_order_status_order_idx" not in expected_indexes()


def test_a_missing_index_fails_even_when_the_count_is_high_enough():
    """The count check's blind spot: enough indexes, wrong ones."""
    present = dict.fromkeys(expected_indexes(), False)
    del present["storefront_order_status_order_stage_uq"]
    present["some_unrelated_idx"] = False
    present["another_unrelated_idx"] = False

    outcome = _indexes_check(IndexRunner(present)).probe()

    assert outcome.ok is False
    assert "storefront_order_status_order_stage_uq" in outcome.detail


def test_an_index_that_is_not_unique_where_it_must_be_fails():
    """The drift that actually broke checkout: right name, wrong uniqueness."""
    present = dict(expected_indexes())
    present["storefront_order_status_order_stage_uq"] = False

    outcome = _indexes_check(IndexRunner(present)).probe()

    assert outcome.ok is False
    assert "storefront_order_status_order_stage_uq" in outcome.detail
    assert "unique" in outcome.detail.lower()


def test_the_expected_set_passes():
    outcome = _indexes_check(IndexRunner(dict(expected_indexes()))).probe()

    assert outcome.ok is True


def test_the_census_reads_uniqueness_from_the_catalog():
    runner = IndexRunner(dict(expected_indexes()))
    _indexes_check(runner).probe()

    sql = " ".join(runner.statements).lower()
    assert "indisunique" in sql, "uniqueness has to come from pg_index, not be assumed"
    assert SCHEMA in sql


@pytest.mark.parametrize("name", sorted(expected_indexes()))
def test_every_expected_index_is_created_by_a_shipped_statement(name):
    from aurora_pg_scenarios.agenteats.schema import create_statements, index_statements

    shipped = " ".join([*create_statements(), *index_statements()])
    assert name in shipped
