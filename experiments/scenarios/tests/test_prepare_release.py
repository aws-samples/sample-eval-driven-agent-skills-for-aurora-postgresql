"""A terminal batch alone cannot authorize takeover of a shared experiment."""

import copy

import pytest
from prepare_release import release_reasons


def released():
    marker = {
        "batch": "previous",
        "cleanup": "COMPLETED",
        "standby_run_id": "standby-prior",
        "owner_process_exited": True,
        "batch_terminal": True,
        "finished_at": "2026-09-17T10:00:00+00:00",
        "standby_checked_at": "2026-09-17T10:01:00+00:00",
    }
    states = [
        dict(
            service={"a": "menu-app-service", "b": "checkout-service"}[name],
            run_id="standby-prior",
            config_version=0,
            redundant_set=False,
            pool_waiting=0,
        )
        for name in ("a", "b")
    ]
    return marker, states


def test_genuine_release_matches_fresh_observation():
    marker, states = released()
    assert release_reasons(marker, states, "previous", "next") == []


@pytest.mark.parametrize(
    "change",
    [
        {"batch": "different"},
        {"owner_process_exited": False},
        {"owner_process_exited": "true"},
        {"batch_terminal": False},
        {"cleanup": "FAILED"},
        {"standby_run_id": "standby-other"},
        {"standby_checked_at": "2026-09-17T09:59:00+00:00"},
        {"finished_at": "2026-09-17T10:00:00"},
    ],
)
def test_owner_or_cleanup_uncertainty_refuses_release(change):
    marker, states = released()
    marker.update(change)
    assert release_reasons(marker, states, "previous", "next")


def test_missing_and_duplicate_live_service_refuse_release():
    marker, states = released()
    assert release_reasons(marker, states[:1], "previous", "next")
    assert release_reasons(marker, [states[0], copy.deepcopy(states[0])], "previous", "next")


def test_explicitly_failed_batch_preserves_unattempted_cycles_before_release(tmp_path, monkeypatch):
    import json
    import sys
    from types import SimpleNamespace

    import prepare_release

    marker, states = released()
    batch = tmp_path / "previous"
    batch.mkdir()
    (batch / "summary.json").write_text(
        json.dumps(
            {
                "status": "FAIL",
                "finished_at": marker["finished_at"],
                "cycles": [{"number": 1, "status": "FAIL"}, {"number": 2, "status": "PENDING"}],
            }
        )
    )
    (batch / "freeze.json").write_text(json.dumps({"source_files": {}}))
    (tmp_path / "persistent-ready.json").write_text(
        json.dumps(
            {
                "status": "READY",
                "checked_at": marker["standby_checked_at"],
                "services": states,
            }
        )
    )
    monkeypatch.setattr(prepare_release.subprocess, "check_output", lambda *a, **kw: "")
    monkeypatch.setitem(sys.modules, "remote_midweek", SimpleNamespace(status=lambda _: states))
    out = tmp_path / "release.json"
    assert (
        prepare_release.main(["--batch", str(batch), "--source", str(tmp_path), "--out", str(out)])
        == 0
    )
    receipt = json.loads(out.read_text())
    assert receipt["previous_batch_result"] == "FAIL"
    assert receipt["retained_incomplete_cycles"] == [{"number": 2, "status": "PENDING"}]
    assert json.loads((batch / "summary.json").read_text())["cycles"][1]["status"] == "PENDING"
