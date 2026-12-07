"""Every check a lane's ``finish`` can write has a plain label, and ``finish`` prints it."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
import lane  # noqa: E402
import superbowl_evidence  # noqa: E402

LABELS = json.loads((ROOT / "workshop/labs/receipt-checks.json").read_text())["labs"]
FIXTURES = json.loads((ROOT / "experiments/scenarios/tests/lane-receipts.json").read_text())
LABS = ("midweek", "friday", "superbowl")


def fixture_ids(lab: str) -> list[str]:
    """The check IDs of every pinned receipt of the lab, in the order a receipt lists them."""
    orders = {
        tuple(check["id"] for check in entry["receipt"]["mechanical"]["checks"])
        for entry in FIXTURES["receipts"].values()
        if entry["lab"] == lab
    }
    assert len(orders) == 1, f"{lab}: the pinned receipts disagree on their checks"
    return list(orders.pop())


def test_each_lab_labels_exactly_the_checks_its_receipts_carry():
    assert set(LABELS) == set(LABS)
    for lab in LABS:
        assert list(LABELS[lab]) == fixture_ids(lab), lab


def test_sunday_labels_every_check_its_assessment_runs_and_the_freeze_check():
    ran = [name for name, _ in superbowl_evidence.CHECKS]

    assert list(LABELS["superbowl"]) == [*ran, lane.FREEZE_CHECK]


def test_a_label_is_a_short_plain_sentence_and_never_the_id():
    for lab, labels in LABELS.items():
        for check, label in labels.items():
            assert label[0].isupper() and not label.endswith("."), f"{lab} {check}"
            assert 3 <= len(label.split()) <= 14, f"{lab} {check}"
            assert check not in label.replace(" ", "_"), f"{lab} {check}"
            assert not {"\u00b7", "\u2014", "\u2013"} & set(label), f"{lab} {check}"
    assert len({labels[lane.FREEZE_CHECK] for labels in LABELS.values()}) == 1


def test_finish_prints_the_label_beside_the_id_and_the_id_alone_without_one():
    assert lane.check_text("midweek", "ledger_scope") == (
        "ledger_scope (Every Aurora row read belongs to this run)"
    )
    assert lane.check_text("friday", "invented_check") == "invented_check"
    assert lane.check_text("unknown_lab", "ledger_scope") == "ledger_scope"
