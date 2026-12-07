"""The journal, kit and solution routes: verified sign-in, confined reads, earned answers."""

import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from test_workspace_files import (
    EARLIER,
    REFUSED,
    RUN,
    build,
    folder_for,
    get,
    participant,
    write_pointer,
    write_receipt,
)
from workshop_backend import run_journal

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "workshop/exercises"))
import eval_export  # type: ignore[import-not-found]  # noqa: E402
import eval_loop  # type: ignore[import-not-found]  # noqa: E402

REFERENCE = (REPO / "labs/02-friday-frenzy/reference/grader.py").read_text()
STARTER = (REPO / "labs/02-friday-frenzy/eval/grader.py").read_text()
LOCKED = {
    "error": "locked",
    "command": ".venv/bin/python scripts/workshop.py loop friday check-grader",
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = build(monkeypatch, tmp_path)
    with TestClient(app) as opened:
        app.state.live_comparisons.participant = tmp_path / "participant"
        yield opened


@pytest.fixture
def calibrating(client):
    folder = folder_for(client)
    (folder / "SKILL.md").write_text("A skill for the test.\n")
    loop = eval_loop.EvalLoop(participant(client), "friday")
    loop.initialise()
    label_every_example(loop)
    return loop


def label_every_example(loop, value=True):
    labels = loop.folder / "calibration-labels.json"
    filled = {name: value for name in json.loads(labels.read_text())}
    labels.write_text(json.dumps(filled))


def record(**fields):
    value = {
        "schema_version": run_journal.SCHEMA,
        "lab": "friday",
        "request_id": None,
        "argv": ["check", "friday"],
        "locked": True,
        "started_at": "2026-10-07T12:00:00+00:00",
        "finished_at": "2026-10-07T12:00:03+00:00",
        "exit_code": 1,
        "outcome": "not_passed",
        "stop": None,
        "policy_refusal": None,
        "summary": {"practice": {"passed": False, "cases": 9, "passing": 7}},
        "files": [],
        "files_omitted": 0,
        "policy": [],
        "run_id": None,
    }
    return {**value, **fields}


def kit_file(folder, name="agent-testing-kit-0123456789ab.zip", manifest=None):
    path = folder / name
    with ZipFile(path, "w") as archive:
        archive.writestr(
            "manifest.json",
            json.dumps(manifest or {"schema_version": "agent-testing-kit-v2", "lab": "friday"}),
        )
        archive.writestr("harness.py", "print('kit')\n")
    return path


@pytest.mark.parametrize("route", ["journal", "kit", "solution/grader"])
@pytest.mark.parametrize(
    "overrides", [{"api_key": None}, {"access": "invalid"}, {"client_id": "local:anonymous"}]
)
def test_records_need_the_verified_participant(client, route, overrides):
    folder_for(client)
    assert get(client, route, **overrides).status_code in {401, 403}


def test_the_journal_lists_records_oldest_first_and_withholds_unsafe_text(client):
    folder = folder_for(client)
    first = run_journal.write_record(folder / "journal", record())
    second = run_journal.write_record(
        folder / "journal",
        record(started_at="2026-10-07T12:01:00+00:00", stop="could not open /workshop/.env"),
    )
    (folder / "journal/20261007T130000000000Z-0123456789ab.json").write_text("{}")
    answer = get(client, "journal").json()
    assert [entry["name"] for entry in answer["records"]] == [first, second]
    assert answer["records"][1]["stop"] is None
    assert (answer["lab"], answer["unreadable"], answer["omitted"]) == ("friday", 1, 0)


def test_before_init_the_journal_names_init_and_then_starts_empty(client):
    missing = {"error": "missing", "command": ".venv/bin/python scripts/workshop.py init friday"}
    assert get(client, "journal").json() == missing
    folder_for(client)
    assert get(client, "journal").json() == {
        "lab": "friday",
        "records": [],
        "unreadable": 0,
        "omitted": 0,
    }


def test_a_linked_journal_folder_is_refused(client, tmp_path):
    folder = folder_for(client)
    (tmp_path / "elsewhere").mkdir()
    (folder / "journal").symlink_to(tmp_path / "elsewhere")
    assert get(client, "journal").json() == REFUSED


def test_the_newest_kit_arrives_whole_with_its_hash(client):
    folder = folder_for(client)
    older = kit_file(folder, "agent-testing-kit-aaaaaaaaaaaa.zip")
    os.utime(older, (1, 1))
    newer = kit_file(folder, "agent-testing-kit-bbbbbbbbbbbb.zip")
    answer = get(client, "kit").json()
    data = base64.b64decode(answer["zip_base64"])
    assert data == newer.read_bytes()
    assert not answer["current"], "a legacy manifest has no evidence tying it to this workspace"
    assert answer["sha256"] == hashlib.sha256(data).hexdigest()
    assert (answer["filename"], answer["bytes"]) == (newer.name, len(data))


def test_kit_tracks_saved_files_and_learning_but_ignores_status_poll_time(client, calibrating):
    loop = calibrating
    eval_export.create_kit(loop)
    assert get(client, "journal").json()["kit"]["current"]
    loop.summary()
    assert get(client, "kit").json()["current"]
    (loop.folder / "worksheet.md").write_text("New participant notes.")
    assert not get(client, "journal").json()["kit"]["current"]
    eval_export.create_kit(loop)
    assert get(client, "kit").json()["current"]
    loop.calibrate()
    loop.summary()
    assert not get(client, "kit").json()["current"]


def test_new_run_and_receipt_require_a_new_export(client, calibrating):
    loop = calibrating
    write_pointer(loop.folder, EARLIER)
    eval_export.create_kit(loop)
    assert get(client, "kit").json()["current"]
    write_receipt(loop.folder, EARLIER)
    assert not get(client, "journal").json()["kit"]["current"]
    with ZipFile(eval_export.create_kit(loop)) as kit:
        assert json.loads(kit.read("evidence/live-receipt.json"))["run_id"] == EARLIER
    assert get(client, "journal").json()["kit"]["current"]

    write_pointer(loop.folder, RUN)
    stale = get(client, "kit").json()
    assert (stale["current"], stale["run_id"]) == (False, EARLIER)
    with ZipFile(eval_export.create_kit(loop)) as kit:
        assert "evidence/live-receipt.json" not in kit.namelist()
        manifest = json.loads(kit.read("manifest.json"))
        assert manifest["run_id"] == RUN
        assert not manifest["completed"]["live_receipt"]
    assert get(client, "kit").json()["current"]
    write_receipt(loop.folder, RUN)
    assert not get(client, "kit").json()["current"]
    eval_export.create_kit(loop)
    assert get(client, "journal").json()["kit"]["current"]
    (loop.folder / "live-receipt.json").write_text(json.dumps({"run_id": RUN, "result": "updated"}))
    assert not get(client, "kit").json()["current"]


def test_a_missing_kit_names_the_export_command(client):
    folder_for(client)
    assert get(client, "kit").json() == {
        "error": "missing",
        "command": ".venv/bin/python scripts/workshop.py loop friday export",
    }


@pytest.mark.parametrize(
    "manifest",
    [
        {"schema_version": "agent-testing-kit-v1", "lab": "friday"},
        {"schema_version": "agent-testing-kit-v2", "lab": "midweek"},
    ],
)
def test_a_zip_that_is_not_this_labs_kit_is_refused(client, manifest):
    kit_file(folder_for(client), manifest=manifest)
    assert get(client, "kit").json() == REFUSED


def test_a_kit_over_five_megabytes_or_linked_is_refused(client, tmp_path):
    folder = folder_for(client)
    large = folder / "agent-testing-kit-cccccccccccc.zip"
    large.write_bytes(b"PK" + os.urandom(5 * 1024 * 1024))
    assert get(client, "kit").json() == REFUSED
    large.unlink()
    outside = kit_file(tmp_path)
    os.link(outside, folder / outside.name)
    assert get(client, "kit").json() == REFUSED


def test_the_solution_stays_locked_until_the_current_grader_passes(client, calibrating):
    assert (get(client, "solution/grader").status_code, get(client, "solution/grader").json()) == (
        404,
        LOCKED,
    )
    assert calibrating.calibrate()[1]["passed"] is False, "the starter passes a false case"
    assert get(client, "solution/grader").json() == LOCKED
    (calibrating.folder / "grader.py").write_text(REFERENCE + "\n# Written by the participant.\n")
    name, _ = calibrating.calibrate()
    answer = get(client, "solution/grader")
    assert answer.status_code == 200
    assert (answer.json()["text"], answer.json()["calibration"]) == (REFERENCE, name)


def test_a_pass_with_unfilled_labels_keeps_the_solution_locked(client, calibrating):
    (calibrating.folder / "grader.py").write_text(REFERENCE + "\n# Mine.\n")
    label_every_example(calibrating, None)
    _, checked = calibrating.calibrate()
    assert (checked["passed"], checked["labels_complete"]) == (True, False)
    assert get(client, "solution/grader").json() == LOCKED


def test_changing_the_labels_after_the_pass_locks_the_solution_again(client, calibrating):
    (calibrating.folder / "grader.py").write_text(REFERENCE + "\n# Mine.\n")
    calibrating.calibrate()
    assert get(client, "solution/grader").status_code == 200
    label_every_example(calibrating, False)
    assert get(client, "solution/grader").json() == LOCKED


def test_editing_the_grader_after_it_passed_locks_the_solution_again(client, calibrating):
    grader = calibrating.folder / "grader.py"
    grader.write_text(REFERENCE + "\n# Mine.\n")
    calibrating.calibrate()
    assert get(client, "solution/grader").status_code == 200
    grader.write_text(grader.read_text() + "# edited after the check\n")
    assert get(client, "solution/grader").json() == LOCKED
    calibrating.calibrate()
    assert get(client, "solution/grader").status_code == 200


def test_only_the_latest_check_counts(client, calibrating):
    grader = calibrating.folder / "grader.py"
    grader.write_text(REFERENCE + "\n# Mine.\n")
    calibrating.calibrate()
    grader.write_text(STARTER)
    calibrating.calibrate()
    grader.write_text(REFERENCE + "\n# Mine.\n")
    assert get(client, "solution/grader").json() == LOCKED, "an older pass does not count"


def test_another_labs_or_malformed_calibration_unlocks_nothing(client, calibrating):
    grader = calibrating.folder / "grader.py"
    grader.write_text(REFERENCE)
    forged = {
        "schema_version": "skill-eval-v3",
        "scenario": "midweek",
        "kind": "calibrate",
        "created_at": "2099-01-01T00:00:00+00:00",
        "artifacts": {"grader.py": hashlib.sha256(grader.read_bytes()).hexdigest()},
        "passed": True,
    }
    (calibrating.folder / "eval-calibrate-000000000000.json").write_text(json.dumps(forged))
    (calibrating.folder / "eval-calibrate-111111111111.json").write_text("{not json")
    assert get(client, "solution/grader").json() == LOCKED
