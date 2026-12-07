"""The Start incident record's shape per lab, pinned for the Incident Lab's wording.

Each lab's runtime test passes the record its fake ``inject`` wrote; the stage IDs, condition
IDs and observation names must match ``start-progress-shapes.json``, which the app's
``start-progress.test.ts`` reads to check that its wording covers exactly them. After a
deliberate change, rerun the runtime tests with ``DAT432_WRITE_START_PROGRESS_FIXTURE=1`` and
review the diff.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

FIXTURE = Path(__file__).with_name("start-progress-shapes.json")


def shape(record: dict) -> dict:
    """The IDs and observation names a record carries, without its values or times."""
    waiting = next((s for s in record["stages"] if s["id"] == "symptoms"), {"conditions": []})
    observed = {
        f"stage:{s['id']}": sorted(s["observed"]) for s in record["stages"] if s["observed"]
    }
    observed |= {f"condition:{c['id']}": sorted(c["observed"]) for c in waiting["conditions"]}
    return {
        "stages": [s["id"] for s in record["stages"]],
        "conditions": [c["id"] for c in waiting["conditions"]],
        "observed": observed,
    }


def pin(lab: str, record: dict) -> None:
    """Assert, or with the environment flag rewrite, the lab's pinned shape."""
    pinned = json.loads(FIXTURE.read_text()) if FIXTURE.exists() else {}
    if os.environ.get("DAT432_WRITE_START_PROGRESS_FIXTURE") == "1":
        pinned[lab] = shape(record)
        FIXTURE.write_text(json.dumps(pinned, indent=2, sort_keys=True) + "\n")
    assert shape(record) == pinned.get(lab), f"{lab}'s Start incident record changed shape"
