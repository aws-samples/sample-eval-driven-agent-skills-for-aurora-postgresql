"""Read-only, fail-closed publication of run receipts to the Incident Lab.

The operator points AGENTEATS_RECEIPT_DIR at verified, exported run receipts.
The browser cannot select a path, upload evidence, or trigger a recovery. Missing
receipts mean not run; malformed receipts mean unavailable, never a green gate.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from workshop_backend.week_proof import checkout_proof, kitchen_proof, settlement_proof

SCENARIOS = ("midweek", "friday", "superbowl")
# A closed live Hikari run retains tens of thousands of exact IDs on both
# sides of reconciliation. Cache only the small validated summary, not raw IDs.
MAX_RECEIPT_BYTES = 32 * 1024 * 1024


class RunReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[2]
    scenario: Literal["midweek", "friday", "superbowl"]
    run_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
    source_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    evidence_kind: Literal["live", "fixture"]
    completed_at: str
    decision: Literal["PROPOSED", "AUTHORIZED", "REFUSED", "ESCALATED", "NO_ACTION"]
    execution: Literal["NOT_EXECUTED", "COMPLETED", "PARTIAL", "UNCERTAIN", "FAILED"]
    checkout: dict | None = None
    settlement: dict | None = None
    kitchen: dict | None = None
    # These are controller-observed postconditions, independent of the proposal.
    configuration_persisted: bool | None = None
    checkpoint_committed: bool | None = None
    slot_preserved: bool | None = None
    # Sunday's horizon proof: the holder is gone, and a VACUUM after its release reclaimed
    # the dead tuples it pinned. Optional so a receipt written before the compound lane
    # still parses; absent, Sunday's checks read NOT_OBSERVED.
    horizon_released: bool | None = None
    dead_tuples_reclaimed: bool | None = None

    @field_validator("completed_at")
    @classmethod
    def dated(cls, value: str) -> str:
        when = datetime.fromisoformat(value)
        if when.tzinfo is None or when > datetime.now(UTC) + timedelta(minutes=1):
            raise ValueError("Receipt time must be timezone-aware and not in the future.")
        return when.isoformat()


def _check(key: str, label: str, result: dict | None, detail: str) -> dict:
    return {
        "id": key,
        "label": label,
        "status": "NOT_OBSERVED" if result is None else ("PASS" if result["passed"] else "FAIL"),
        "detail": detail,
    }


def _observed(key: str, label: str, observed: bool | None) -> dict:
    return _check(
        key,
        label,
        None if observed is None else {"passed": observed},
        "Controller observed the postcondition."
        if observed is True
        else "Postcondition failed."
        if observed is False
        else "Postcondition was not observed.",
    )


def _horizon_checks(receipt: RunReceipt) -> list[dict]:
    return [
        _observed(
            "horizon", "Export transaction ended (horizon released)", receipt.horizon_released
        ),
        _observed("reclaimed", "Dead tuples reclaimed", receipt.dead_tuples_reclaimed),
    ]


def summarize(receipt: RunReceipt) -> dict:
    for observation in (receipt.checkout, receipt.settlement, receipt.kitchen):
        if observation is not None and observation.get("run_id") != receipt.run_id:
            raise ValueError("Business evidence must be bound to this exact run.")
    checkout = checkout_proof(receipt.checkout) if receipt.checkout is not None else None
    checks = [
        _check(
            "checkout",
            "Checkout reconciled",
            checkout,
            f"{checkout['accepted']} accepted; {checkout['committed']} committed."
            if checkout
            else "No independent request-to-Aurora reconciliation was retained.",
        )
    ]
    if receipt.scenario == "midweek":
        observed, label, key = receipt.configuration_persisted, "Fix survives restart", "restart"
    elif receipt.scenario == "friday":
        observed, label, key = (
            receipt.checkpoint_committed,
            "Owner checkpoint committed",
            "checkpoint",
        )
        payment = settlement_proof(receipt.settlement) if receipt.settlement is not None else None
        checks.append(
            _check(
                "payments",
                "Settlement paid exactly once",
                payment,
                f"{payment['obligations']} obligations; {payment['effective_payments']} effective payments."
                if payment
                else "No independent provider-payment reconciliation was retained.",
            )
        )
    else:
        observed, label, key = receipt.slot_preserved, "Required slot preserved", "slot"
        delivery = kitchen_proof(receipt.kitchen) if receipt.kitchen is not None else None
        if receipt.kitchen is not None and receipt.checkout is not None:
            if {row["order_id"] for row in receipt.kitchen["orders"]} != set(
                receipt.checkout["committed_order_ids"]
            ):
                raise ValueError("Kitchen evidence must cover the same committed order cohort.")
        checks.append(
            _check(
                "kitchen",
                "Kitchen delivery verified",
                delivery,
                f"{delivery['orders']} orders; {delivery['effective_acknowledgements']} effective acknowledgements."
                if delivery
                else "No independent kitchen-acknowledgement reconciliation was retained.",
            )
        )
    checks.append(_observed(key, label, observed))
    if receipt.scenario == "superbowl":
        checks.extend(_horizon_checks(receipt))
    recovered = (
        receipt.decision == "AUTHORIZED"
        and receipt.execution == "COMPLETED"
        and all(c["status"] == "PASS" for c in checks)
    )
    return {
        "scenario": receipt.scenario,
        "state": "recorded",
        "run_id": receipt.run_id,
        "source_sha": receipt.source_sha,
        "evidence_kind": receipt.evidence_kind,
        "completed_at": receipt.completed_at,
        "decision": receipt.decision,
        "execution": receipt.execution,
        "business_outcome": "VERIFIED" if recovered else "NOT_VERIFIED",
        "checks": checks,
    }


class WeekEvidenceStore:
    def __init__(self, directory: str | None):
        self.directory = Path(directory).expanduser().resolve() if directory else None
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[tuple[int, ...], dict]] = {}

    @staticmethod
    def _signature(info: os.stat_result) -> tuple[int, ...]:
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def _read(self, path: Path, scenario: str) -> dict:
        with self._lock:
            try:
                info = path.stat(follow_symlinks=False)
            except FileNotFoundError:
                self._cache.pop(scenario, None)
                return {"scenario": scenario, "state": "not_run"}
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECEIPT_BYTES:
                raise ValueError("Receipt must be a bounded regular file.")
            signature = self._signature(info)
            cached = self._cache.get(scenario)
            if cached and cached[0] == signature:
                return deepcopy(cached[1])
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "rb") as stream:
                if self._signature(os.fstat(stream.fileno())) != signature:
                    raise ValueError("Receipt changed while opening it.")
                raw = stream.read(MAX_RECEIPT_BYTES + 1)
                if (
                    len(raw) > MAX_RECEIPT_BYTES
                    or self._signature(os.fstat(stream.fileno())) != signature
                ):
                    raise ValueError("Receipt changed or exceeded its size limit.")
            receipt = RunReceipt.model_validate(json.loads(raw))
            if receipt.scenario != scenario:
                raise ValueError("Receipt scenario differs from its publication slot.")
            entry = summarize(receipt)
            self._cache[scenario] = (signature, entry)
            return deepcopy(entry)

    def snapshot(self) -> dict:
        entries = []
        for scenario in SCENARIOS:
            entry = {"scenario": scenario, "state": "not_run"}
            if self.directory:
                path = self.directory / f"{scenario}.json"
                try:
                    entry = self._read(path, scenario)
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    entry = {"scenario": scenario, "state": "unavailable"}
            entries.append(entry)
        return {"schema_version": 2, "read_at": datetime.now(UTC).isoformat(), "scenarios": entries}
