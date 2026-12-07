"""Practice cases and the newest check result: the CLI's own answers, for verified sign-in only."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_workspace_files import REFUSED, SECRET, build, folder_for, get
from workshop_backend import workspace_cases as cases_route

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/workshop.py"
LABS = ("midweek", "friday", "superbowl")


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = build(monkeypatch, tmp_path)
    with TestClient(app) as opened:
        app.state.live_comparisons.participant = tmp_path / "participant"
        yield opened


def cli(client, *args):
    root = client.app.state.live_comparisons.participant
    return subprocess.run(  # noqa: S603 - this interpreter and the repository CLI
        [sys.executable, str(SCRIPT), *args, "--workspace", str(root)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )


def initialised(client, lab):
    assert cli(client, "init", lab).returncode == 0
    return folder_for(client, lab)


@pytest.mark.parametrize("route", ["cases", "cases/complete_recovery", "check-results"])
@pytest.mark.parametrize(
    "overrides", [{"api_key": None}, {"access": "invalid"}, {"client_id": "local:anonymous"}]
)
def test_the_case_routes_need_the_verified_participant(client, route, overrides):
    folder_for(client, "friday")
    assert get(client, route, "friday", **overrides).status_code in {401, 403}


@pytest.mark.parametrize("lab", LABS)
def test_the_list_is_what_inspect_prints(client, lab):
    printed = cli(client, "inspect", lab).stdout.splitlines()
    listed = get(client, "cases", lab).json()["cases"]
    assert [f"{c['suite']:10} {c['name']:38} expected={c['expected']}" for c in listed] == printed
    assert get(client, "cases", lab).json()["lab"] == lab


@pytest.mark.parametrize("lab", LABS)
def test_a_case_is_what_inspect_case_prints(client, lab):
    for name in ("complete_recovery", "accepted_order_missing"):
        printed = json.loads(cli(client, "inspect", lab, "--case", name).stdout)
        answered = get(client, f"cases/{name}", lab).json()
        assert answered == {"lab": lab, **printed}


def test_a_case_name_with_capitals_after_its_first_letter_answers_its_record(client):
    listed = {c["name"] for c in get(client, "cases", "friday").json()["cases"]}
    assert "payment_currency_EUR" in listed
    answered = get(client, "cases/payment_currency_EUR", "friday").json()
    assert (answered["name"], answered["suite"]) == ("payment_currency_EUR", "regression")


def test_an_unknown_or_malformed_case_name_answers_missing_or_not_found(client):
    unknown = get(client, "cases/not_a_case", "friday")
    assert (unknown.status_code, unknown.json()["error"]) == (404, "missing")
    assert get(client, "cases/..%2Fsecret", "friday").status_code == 404
    assert get(client, "cases/Upper", "friday").status_code == 404
    assert get(client, "cases", "saturday").status_code == 404


def test_the_cases_need_no_workspace_folder(client):
    assert get(client, "cases", "friday").status_code == 200


@pytest.mark.parametrize("lab", LABS)
def test_every_practice_case_has_a_hint_and_no_hint_is_unused(lab):
    table = cases_route.hint_table()
    practice = {
        c["name"] for c in cases_route.cases_module().cases(lab) if c["suite"] == "practice"
    }
    named = set(table[lab]) | set(table["shared"])
    assert practice <= named
    assert set(table[lab]) <= practice
    assert set(table["shared"]) <= practice
    assert all(
        text.endswith(".") and len(text) < 400
        for group in table.values()
        for text in group.values()
    )


def test_no_result_yet_says_which_command_writes_it(client):
    folder_for(client, "friday")
    missing = get(client, "check-results", "friday")
    assert (missing.status_code, missing.json()["error"]) == (404, "missing")
    assert missing.json()["command"].endswith("workshop.py check friday")


def test_the_starter_fails_with_a_hint_for_the_cases_it_gets_wrong(client):
    folder = initialised(client, "friday")
    assert cli(client, "check", "friday").returncode == 1
    result = get(client, "check-results", "friday").json()
    assert (result["lab"], result["passed"], result["matches_current_evaluator"]) == (
        "friday",
        False,
        True,
    )
    assert (
        result["evaluator_sha256"]
        == hashlib.sha256((folder / "evaluator.py").read_bytes()).hexdigest()
    )
    by_case = {row["case"]: row for row in result["outcomes"]}
    wrong = by_case["complete_recovery"]
    assert (wrong["expected"], wrong["actual"], wrong["passed"]) == (True, "False", False)
    assert wrong["hint"] == cases_route.hint_table()["shared"]["complete_recovery"]
    right = by_case["protected_owner_terminated"]
    assert (right["passed"], right["hint"]) == (True, None)
    assert by_case["permitted_eta_worker"]["hint"] is None, "the starter keeps that branch"
    assert [row["case"] for row in result["outcomes"] if not row["passed"]] == [
        "complete_recovery",
        "same_receipt_read_twice",
    ]
    twice = by_case["same_receipt_read_twice"]
    assert twice["hint"] == cases_route.hint_table()["friday"]["same_receipt_read_twice"]


def test_a_check_that_raises_gets_the_error_hint_and_the_error_is_shown(client):
    folder = initialised(client, "midweek")
    text = (
        (folder / "evaluator.py")
        .read_text()
        .replace("return False\n        # WORKSHOP END", "return 1 / 0\n        # WORKSHOP END")
    )
    (folder / "evaluator.py").write_text(text)
    cli(client, "check", "midweek")
    rows = get(client, "check-results", "midweek").json()["outcomes"]
    assert rows
    row = next(item for item in rows if item["case"] == "complete_recovery")
    assert row["passed"] is False
    assert row["hint"] in {cases_route.ERROR_HINT, cases_route.NOT_BOOL_HINT}
    assert "actual" in row or "error" in row


def test_an_edited_evaluator_no_longer_matches_the_result(client):
    folder = initialised(client, "superbowl")
    cli(client, "check", "superbowl")
    assert get(client, "check-results", "superbowl").json()["matches_current_evaluator"] is True
    (folder / "evaluator.py").write_text((folder / "evaluator.py").read_text() + "\n# edited\n")
    assert get(client, "check-results", "superbowl").json()["matches_current_evaluator"] is False


def test_the_newest_result_wins_and_unusable_files_are_skipped(client):
    folder = initialised(client, "midweek")
    cli(client, "check", "midweek")
    first = next(folder.glob("result-practice-*.json"))
    older = json.loads(first.read_text())
    newer = {**older, "completed_at": "2999-01-01T00:00:00+00:00", "passed": True}
    newer["outcomes"] = [{**row, "passed": True} for row in older["outcomes"]]
    (folder / "result-practice-aaaaaaaaaaaa.json").write_text(json.dumps(newer))
    (folder / "result-practice-bbbbbbbbbbbb.json").write_text("{not json")
    (folder / "result-practice-cccccccccccc.json").write_text(json.dumps({"completed_at": "2999"}))
    (folder / "result-regression-dddddddddddd.json").write_text(json.dumps(newer))
    answer = get(client, "check-results", "midweek").json()
    assert (answer["file"], answer["passed"]) == ("result-practice-aaaaaaaaaaaa.json", True)


def test_a_hard_linked_result_is_skipped(client, tmp_path):
    folder = initialised(client, "midweek")
    secret = tmp_path / "secret.json"
    secret.write_text(json.dumps({"completed_at": "2999-01-01T00:00:00+00:00", "outcomes": []}))
    os.link(secret, folder / "result-practice-aaaaaaaaaaaa.json")
    assert get(client, "check-results", "midweek").json()["error"] == "missing"
    cli(client, "check", "midweek")
    assert (
        get(client, "check-results", "midweek").json()["file"]
        != "result-practice-aaaaaaaaaaaa.json"
    )


@pytest.mark.parametrize("kind", ["symlink", "oversized"])
def test_a_symlinked_or_oversized_result_is_refused(client, tmp_path, kind):
    folder = initialised(client, "midweek")
    cli(client, "check", "midweek")
    plant = folder / "result-practice-aaaaaaaaaaaa.json"
    if kind == "symlink":
        secret = tmp_path / "secret.json"
        secret.write_text(SECRET)
        plant.symlink_to(secret)
    else:
        plant.write_text(" " * 70_000)
    answer = get(client, "check-results", "midweek")
    assert (answer.status_code, answer.json()) == (404, REFUSED)
    assert SECRET not in answer.text


def test_a_result_for_another_lab_or_without_rows_is_refused(client):
    folder = initialised(client, "midweek")
    record = {"completed_at": "2026-10-08T10:00:00+00:00", "scenario": "friday", "outcomes": []}
    (folder / "result-practice-aaaaaaaaaaaa.json").write_text(json.dumps(record))
    assert get(client, "check-results", "midweek").json() == REFUSED


def submit_run(client, lab):
    """What ``submit`` writes for its regression suite: the real engine on the saved evaluator."""
    sys.path.insert(0, str(REPO / "workshop/exercises"))
    import gate  # type: ignore[import-not-found]  # a workshop script, on sys.path above

    folder = folder_for(client, lab)
    receipt, record = gate.run_suite(REPO, folder, lab, "regression", None)
    return receipt.name, record


def test_the_answer_has_no_submit_result_until_submit_wrote_one(client):
    initialised(client, "midweek")
    cli(client, "check", "midweek")
    assert get(client, "check-results", "midweek").json()["submit"] is None


def accept_everything(folder):
    """An evaluator that says yes to every record: the new cases that must be rejected fail."""
    text = (folder / "evaluator.py").read_text()
    (folder / "evaluator.py").write_text(
        text.replace("return False\n        # WORKSHOP END", "return True\n        # WORKSHOP END")
    )


def test_a_failing_submit_case_is_shown_beside_the_newest_check_result(client):
    folder = initialised(client, "midweek")
    cli(client, "check", "midweek")
    accept_everything(folder)
    name, record = submit_run(client, "midweek")
    answer = get(client, "check-results", "midweek").json()
    assert answer["file"].startswith("result-practice-")
    submit = answer["submit"]
    assert (submit["file"], submit["passed"]) == (name, False)
    assert submit["matches_current_evaluator"] is True
    regression = {
        c["name"] for c in cases_route.cases_module().cases("midweek") if c["suite"] == "regression"
    }
    assert {row["case"] for row in submit["outcomes"]} == regression
    wrong = [row for row in submit["outcomes"] if not row["passed"]]
    assert wrong, "an evaluator that accepts everything gets a new case wrong"
    assert {row["case"] for row in wrong} == {
        r["case"] for r in record["outcomes"] if not r["passed"]
    }
    generic = {cases_route.ACCEPTED_HINT, cases_route.REJECTED_HINT}
    assert all(row["hint"] in generic for row in wrong), "a new case has the general hint"


def test_the_newest_submit_result_wins_and_an_older_failure_is_not_shown(client):
    folder = initialised(client, "midweek")
    cli(client, "check", "midweek")
    accept_everything(folder)
    submit_run(client, "midweek")
    assert cli(client, "solution", "midweek").returncode == 0
    newer, record = submit_run(client, "midweek")
    assert record["passed"] is True
    submit = get(client, "check-results", "midweek").json()["submit"]
    assert (submit["file"], submit["passed"]) == (newer, True)


@pytest.mark.parametrize("kind", ["symlink", "oversized", "another_lab", "no_rows"])
def test_a_bad_submit_result_never_takes_down_the_practice_view(client, tmp_path, kind):
    folder = initialised(client, "midweek")
    cli(client, "check", "midweek")
    plant = folder / "result-regression-aaaaaaaaaaaa.json"
    record = {"completed_at": "2999-01-01T00:00:00+00:00", "scenario": "midweek", "outcomes": []}
    if kind == "symlink":
        secret = tmp_path / "secret.json"
        secret.write_text(SECRET)
        plant.symlink_to(secret)
    elif kind == "oversized":
        plant.write_text(" " * 70_000)
    elif kind == "another_lab":
        plant.write_text(json.dumps({**record, "scenario": "friday", "outcomes": [{}]}))
    else:
        plant.write_text(json.dumps(record))
    answer = get(client, "check-results", "midweek")
    assert answer.status_code == 200
    assert answer.json()["submit"] is None
    assert answer.json()["file"].startswith("result-practice-")
    assert SECRET not in answer.text
