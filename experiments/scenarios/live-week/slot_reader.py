"""Aurora wal2json adapter with explicit stream ownership and no drop operation."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from receipt_ledger import atomic_json
from stream_delivery import lsn_number

SLOT = "orders_cdc"


def create_slot(connection, path: Path, run_id: str, owns_run) -> dict:
    """Create once, before checkout starts; ambiguous creation is never retried."""
    if not owns_run():
        raise RuntimeError("Slot creation requires current runner ownership.")
    settings = connection.execute(
        "SELECT current_setting('wal_level') AS wal_level,"
        "current_setting('rds.logical_replication') AS logical_replication"
    ).fetchone()
    if settings != {"wal_level": "logical", "logical_replication": "on"}:
        raise RuntimeError("Effective Aurora logical decoding is not enabled.")
    if connection.execute(
        "SELECT slot_name FROM pg_replication_slots WHERE slot_name=%s", (SLOT,)
    ).fetchone():
        raise RuntimeError("The required slot already exists; its owner must be reconciled.")
    # Reserve durably before SQL. If the response or final write is lost, retain
    # this ambiguous creation rather than deleting/recreating the existing slot.
    from week_runtime import reserve

    intent = {"run_id": run_id, "slot": SLOT, "generation": str(uuid.uuid4()), "state": "CREATING"}
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    reserve(path, intent)
    if not owns_run():
        raise RuntimeError("Slot ownership changed before creation.")
    result = connection.execute(
        "SELECT slot_name,lsn::text FROM pg_create_logical_replication_slot(%s,'wal2json')", (SLOT,)
    ).fetchone()
    lsn_number(result["lsn"])
    if result["slot_name"] != SLOT:
        raise RuntimeError("Aurora returned a different slot identity.")
    intent.update(state="CREATED", initial_lsn=result["lsn"])
    atomic_json(path, intent)
    return intent


class SlotReader:
    def __init__(self, connection, marker_path: Path, run_id: str, owns_run):
        self.connection, self.run_id, self.owns_run = connection, run_id, owns_run
        self.marker = json.loads(marker_path.read_text())
        if (
            self.marker.get("run_id") != run_id
            or self.marker.get("slot") != SLOT
            or self.marker.get("state") != "CREATED"
        ):
            raise ValueError("No resolved creation receipt for this stream.")
        lsn_number(self.marker["initial_lsn"])

    def read(self, *, allow_active: bool = False):
        if not self.owns_run():
            raise RuntimeError("The consumer no longer owns the run.")
        row = self.connection.execute(
            "SELECT s.slot_name,s.plugin,s.database,s.active_pid,s.restart_lsn::text,"
            "s.confirmed_flush_lsn::text,s.catalog_xmin::text,s.wal_status,"
            "pg_wal_lsn_diff(pg_current_wal_lsn(),s.restart_lsn)::bigint AS retained_wal_bytes,"
            "age(s.catalog_xmin)::bigint AS catalog_xmin_age,age(d.datfrozenxid)::bigint AS database_xid_age "
            "FROM pg_replication_slots s JOIN pg_database d ON d.datname=s.database "
            "WHERE s.slot_name=%s AND s.database=current_database()",
            (SLOT,),
        ).fetchone()
        if (
            not row
            or row["plugin"] != "wal2json"
            or row["wal_status"] == "lost"
            or (row["active_pid"] is not None and not allow_active)
        ):
            raise RuntimeError(
                "The required slot is missing, incompatible, invalid or owned by another active consumer."
            )
        if (
            not row["restart_lsn"]
            or not row["confirmed_flush_lsn"]
            or lsn_number(row["confirmed_flush_lsn"]) < lsn_number(self.marker["initial_lsn"])
        ):
            raise RuntimeError("The stream position no longer matches its creation receipt.")
        return row

    def peek(self) -> list[dict]:
        self.read()
        # This is an observation, not an acknowledgement. A transaction may
        # exceed the row bound; the caller validates the whole returned batch.
        return self.connection.execute(
            "SELECT lsn::text,xid::text,data FROM pg_logical_slot_peek_changes("
            "%s,NULL,128,'format-version','1','add-tables','weekend.checkout_orders')",
            (SLOT,),
        ).fetchall()

    def advance(self, slot: str, target: str) -> str:
        if slot != SLOT:
            raise ValueError("The consumer cannot acknowledge a different slot.")
        lsn_number(target)
        current = self.read()
        if lsn_number(target) < lsn_number(current["confirmed_flush_lsn"]):
            raise ValueError("A stale batch cannot acknowledge a newer stream position.")
        result = self.connection.execute(
            "SELECT slot_name,end_lsn::text FROM pg_replication_slot_advance(%s,%s::pg_lsn)",
            (SLOT, target),
        ).fetchone()
        if result["slot_name"] != SLOT:
            raise RuntimeError("Aurora acknowledged a different slot.")
        return result["end_lsn"]
