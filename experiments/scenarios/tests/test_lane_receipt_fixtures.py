"""Receipts the lanes write, pinned for the AgentEats importer.

``lane-receipts.json`` holds receipts written by the real ``lane.judge`` and
``lane.write_receipt`` from each lab's own assessment of its sample observations, judged by
the lab's solution recovery check after ``workshop.py submit`` froze it and a passing regression
run. The app's ``live-receipt.test.ts``
parses every one of them, so a change on either side that would make the importer refuse a
receipt a lane writes fails a test. After a deliberate change to what a lane writes, rewrite
the file with ``DAT432_WRITE_RECEIPT_FIXTURES=1`` and review the diff.
"""

import copy
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
for folder in ("workshop/live", "backend", "workshop/exercises", "workshop/labs"):
    sys.path.insert(0, str(ROOT / folder))
import friday_evidence  # noqa: E402
import friday_runtime  # noqa: E402
import gate as practice  # noqa: E402
import lab_manifest  # noqa: E402
import lane  # noqa: E402
import midweek_evidence  # noqa: E402
import midweek_runtime  # noqa: E402
import superbowl_evidence  # noqa: E402
import superbowl_runtime  # noqa: E402
import test_friday_live_evidence as friday_sample  # noqa: E402
import test_participant_midweek_live_evidence as midweek_sample  # noqa: E402
import test_superbowl_evidence as superbowl_sample  # noqa: E402

FIXTURES = Path(__file__).with_name("lane-receipts.json")
REVISION = "0123456789abcdef0123456789abcdef01234567"
MIDWEEK_RUN = "midweek-20260924T210000Z-0a1b2c3d"


def _midweek(**_):
    observations = midweek_sample.sample()
    return json.loads(json.dumps(observations).replace("owned-run", MIDWEEK_RUN))


def _midweek_missing_row(**_):
    observations = _midweek()
    observations["database_rows"].pop()
    return observations


def _friday_bypass(**_):
    observations = friday_sample.sample()
    friday_sample.bypass(observations)
    return observations


#: name: (lab, run ID, observations, assess, scope, frozen)
CASES = {
    "midweek-recovered": (
        "midweek",
        MIDWEEK_RUN,
        _midweek,
        midweek_evidence.assess,
        midweek_runtime.SCOPE,
        True,
    ),
    "midweek-missing-row": (
        "midweek",
        MIDWEEK_RUN,
        _midweek_missing_row,
        midweek_evidence.assess,
        midweek_runtime.SCOPE,
        True,
    ),
    "friday-checkpoint": (
        "friday",
        friday_sample.RUN,
        friday_sample.sample,
        friday_evidence.assess,
        friday_runtime.receipt_scope({"track": "protected"}),
        True,
    ),
    "friday-eta": (
        "friday",
        friday_sample.RUN,
        lambda: friday_sample.sample("eta"),
        friday_evidence.assess,
        friday_runtime.receipt_scope({"track": "eta"}),
        True,
    ),
    "friday-psql-bypass": (
        "friday",
        friday_sample.RUN,
        _friday_bypass,
        friday_evidence.assess,
        friday_runtime.receipt_scope({"track": "protected"}),
        True,
    ),
    "superbowl-recovered": (
        "superbowl",
        superbowl_sample.RUN,
        superbowl_sample.sample,
        superbowl_evidence.assess,
        superbowl_runtime.SCOPE,
        True,
    ),
    "superbowl-unfrozen": (
        "superbowl",
        superbowl_sample.RUN,
        superbowl_sample.sample,
        superbowl_evidence.assess,
        superbowl_runtime.SCOPE,
        False,
    ),
}


def _write(workspace: Path, name: str) -> dict:
    lab, run_id, observe, assess, scope, frozen = CASES[name]
    folder = lane.lab_dir(workspace / name, lab)
    (folder / "live" / run_id).mkdir(parents=True)
    reference = ROOT / lab_manifest.load_manifest(ROOT, lab)["gate"]["reference"]["path"]
    (folder / "evaluator.py").write_text(reference.read_text())
    (folder / "SKILL.md").write_text("# skill\n")
    if frozen:
        record = practice.freeze(ROOT, folder, lab)
        practice.run_suite(ROOT, folder, lab, "regression", record)
    observations = observe()
    mechanical, participant_gate = lane.judge(folder.parent, lab, assess(observations))
    path = lane.write_receipt(
        folder.parent,
        scenario=lab,
        run_id=run_id,
        source_revision=REVISION,
        started_at="2026-09-26T20:15:00Z",
        finished_at="2026-09-26T20:31:07Z",
        mechanical=mechanical,
        participant_gate=participant_gate,
        authorizations=copy.deepcopy(observations.get("authorizations", [])),
        scope=scope,
    )
    return json.loads(path.read_text())


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    workspace = tmp_path_factory.mktemp("receipts")
    return {name: {"lab": CASES[name][0], "receipt": _write(workspace, name)} for name in CASES}


def test_the_pinned_receipts_are_what_the_lanes_write(written):
    if os.environ.get("DAT432_WRITE_RECEIPT_FIXTURES") == "1":
        FIXTURES.write_text(json.dumps({"receipts": written}, indent=2) + "\n")
    pinned = json.loads(FIXTURES.read_text())["receipts"]
    assert pinned == written, "rewrite with DAT432_WRITE_RECEIPT_FIXTURES=1 and review the diff"


def test_the_fixtures_cover_each_lab_recovered_and_not_proven(written):
    outcomes = {(entry["lab"], entry["receipt"]["recovered"]) for entry in written.values()}
    assert outcomes == {(lab, verdict) for lab in lane.LAB_ENVIRONMENT for verdict in (True, False)}
    for entry in written.values():
        lane.validate_receipt(entry["receipt"])
        assert entry["receipt"]["mechanical"]["checks"][-1]["id"] == lane.FREEZE_CHECK
    unfrozen = written["superbowl-unfrozen"]["receipt"]
    assert unfrozen["participant_gate"]["passed"] is True
    assert unfrozen["mechanical"]["checks"][-1]["passed"] is False
