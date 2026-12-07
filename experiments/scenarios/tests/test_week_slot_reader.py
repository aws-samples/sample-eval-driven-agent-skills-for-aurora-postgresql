"""Effective settings, existing ownership and unknown creation all fail closed."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

root = Path(__file__).parents[1] / "live-week"
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location("week_slot_reader", root / "slot_reader.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Connection:
    def __init__(self, settings=None, exists=False, lose_response=False):
        self.settings = settings or {"wal_level": "logical", "logical_replication": "on"}
        self.exists, self.lose_response, self.calls = exists, lose_response, []

    def execute(self, sql, _args=None):
        self.calls.append(sql)
        if "pg_create_logical" in sql:
            self.exists = True
            if self.lose_response:
                raise TimeoutError("Aurora created the slot, but response was lost")
            self.value = {"slot_name": "orders_cdc", "lsn": "0/100"}
        elif "current_setting" in sql:
            self.value = self.settings
        else:
            self.value = {"slot_name": "orders_cdc"} if self.exists else None
        return self

    def fetchone(self):
        return self.value


def test_pending_parameter_intent_does_not_enable_actual_decoding(tmp_path):
    connection = Connection(settings={"wal_level": "replica", "logical_replication": "off"})
    with pytest.raises(RuntimeError, match="Effective"):
        module.create_slot(connection, tmp_path / "slot.json", "week-test", lambda: True)
    assert not any("pg_create_logical" in query for query in connection.calls)


def test_existing_slot_is_never_replaced(tmp_path):
    connection = Connection(exists=True)
    with pytest.raises(RuntimeError, match="already exists"):
        module.create_slot(connection, tmp_path / "slot.json", "week-test", lambda: True)
    assert not any("pg_create_logical" in query or "pg_drop" in query for query in connection.calls)


def test_ambiguous_creation_preserves_intent_and_refuses_retry(tmp_path):
    connection = Connection(lose_response=True)
    path = tmp_path / "slot.json"
    with pytest.raises(TimeoutError):
        module.create_slot(connection, path, "week-test", lambda: True)
    assert json.loads(path.read_text())["state"] == "CREATING"
    with pytest.raises(RuntimeError, match="already exists"):
        module.create_slot(connection, path, "week-test", lambda: True)
    assert sum("pg_create_logical" in query for query in connection.calls) == 1


def test_created_slot_receipt_binds_the_initial_position(tmp_path):
    connection = Connection()
    path = tmp_path / "slot.json"
    receipt = module.create_slot(connection, path, "week-test", lambda: True)
    assert receipt["state"] == "CREATED" and receipt["initial_lsn"] == "0/100"
    assert json.loads(path.read_text()) == receipt
    with pytest.raises(ValueError, match="resolved creation receipt"):
        module.SlotReader(connection, path, "week-other", lambda: True)
