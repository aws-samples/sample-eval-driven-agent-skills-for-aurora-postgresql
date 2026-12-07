"""The consumer delivers only orders of the schema versions its configuration supports."""

import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
from superbowl_consumer import (  # noqa: E402
    PRE_MIGRATION,
    REPAIRED,
    Consumer,
    SchemaMismatch,
    deliverable,
    rejected_orders,
)


def record(lsn, *versions, table="checkout_orders"):
    changes = [
        {
            "kind": "insert",
            "schema": "weekend",
            "table": table,
            "columnnames": ["run_id", "order_id", "event_id", "schema_version"],
            "columnvalues": ["r", f"o-{lsn}-{n}", f"e-{lsn}-{n}", version],
        }
        for n, version in enumerate(versions)
    ]
    return {"lsn": lsn, "xid": "1", "data": json.dumps({"change": changes})}


def test_the_configurations_are_pre_migration_and_repaired():
    assert PRE_MIGRATION == frozenset({1})
    assert REPAIRED == frozenset({1, 2})


def test_a_batch_of_supported_orders_is_delivered_whole():
    records = [record("0/10", 1), record("0/20", 1)]
    assert deliverable(records, PRE_MIGRATION) == (records, 1)


def test_delivery_stops_before_the_first_migrated_order():
    records = [record("0/10", 1), record("0/20", 2), record("0/30", 1)]
    assert deliverable(records, PRE_MIGRATION) == (records[:1], 1)


def test_a_batch_starting_with_a_migrated_order_delivers_nothing():
    assert deliverable([record("0/10", 2), record("0/20", 2)], PRE_MIGRATION) == ([], 2)


def test_the_repaired_consumer_delivers_one_version_per_step():
    records = [record("0/10", 1), record("0/20", 2), record("0/30", 2)]
    assert deliverable(records, REPAIRED) == (records[:1], 1)
    assert deliverable(records[1:], REPAIRED) == (records[1:], 2)


def test_transactions_without_orders_travel_with_their_neighbours():
    records = [record("0/10"), record("0/20", 1), record("0/30", table="merchants")]
    assert deliverable(records, PRE_MIGRATION) == (records, 1)
    assert deliverable([record("0/10")], PRE_MIGRATION) == ([record("0/10")], None)


@pytest.mark.parametrize("versions", [(1, 2), (3,)])
def test_a_mixed_or_unknown_transaction_is_never_delivered(versions):
    assert deliverable([record("0/10", *versions)], REPAIRED)[0] == []


def test_a_rejected_transaction_names_each_order_and_its_version():
    assert rejected_orders(record("0/10", 2, 1)) == [
        {"order_id": "o-0/10-0", "schema_version": 2},
        {"order_id": "o-0/10-1", "schema_version": 1},
    ]
    assert rejected_orders(record("0/20", 2, table="merchants")) == []


def test_a_schema_pause_records_the_rejected_orders_and_their_version(tmp_path):
    consumer = object.__new__(Consumer)
    consumer.lock, consumer.done = threading.Lock(), threading.Event()
    consumer.supported, consumer.paused = PRE_MIGRATION, False
    consumer.state, consumer.config = {}, {"state": str(tmp_path / "consumer-state.json")}
    rejected = [{"order_id": "o-1", "schema_version": 2}]

    def step():
        consumer.done.set()
        consumer.rejected = rejected
        raise SchemaMismatch("the consumer does not support order schema 2")

    consumer.step = step
    consumer.loop()
    state = json.loads((tmp_path / "consumer-state.json").read_text())
    assert state["status"] == "SCHEMA_MISMATCH"
    assert state["error"] == "the consumer does not support order schema 2"
    assert state["rejected"] == rejected
