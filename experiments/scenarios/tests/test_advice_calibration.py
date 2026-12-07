"""Calibration keeps expected labels away from judges and retains failed attempts."""

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
spec = importlib.util.spec_from_file_location(
    "advice_calibration", ROOT / "scripts/calibrate-advice-reviewers.py"
)
calibration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(calibration)


def test_every_target_has_a_positive_control_and_both_sunday_partial_repairs_are_present():
    rows = calibration.challenges()
    by_id = {row["id"]: row for row in rows}
    assert len(by_id) == len(rows)
    assert {"sunday-delivery-only", "sunday-cleanup-only"} <= by_id.keys()
    for row in rows:
        rubric = json.loads((calibration.PACK / row["rubric"]).read_text())
        assert set(row["expected"]) <= {c["id"] for c in rubric["criteria"]}
        for criterion in row["expected"]:
            assert any(
                control["lab"] == row["lab"] and control["expected"].get(criterion) == ["PASS"]
                for control in rows
            )


def test_labels_never_enter_request_and_errors_are_retained():
    row = calibration.challenges()[0]
    row["expected"] = {"DO_NOT_LEAK_THIS_LABEL": ["FAIL"]}
    rubric = json.loads((calibration.PACK / row["rubric"]).read_text())
    reviewer = calibration.judging.load_reviewer(calibration.PACK / "review.py")

    class Refused:
        calls = 0

        def converse(self, **request):
            self.calls += 1
            assert "DO_NOT_LEAK_THIS_LABEL" not in json.dumps(request)
            raise TimeoutError("unavailable")

    client = Refused()
    result = calibration.grade(client, reviewer, row, rubric, calibration.judging.JUDGES[0])
    assert result["passed"] is False and result["error_type"] == "TimeoutError"
    assert client.calls == 1
