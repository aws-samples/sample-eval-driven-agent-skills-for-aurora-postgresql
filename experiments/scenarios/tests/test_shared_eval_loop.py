"""Shared loop checks use local fixtures, never claim live Aurora acceptance."""

import hashlib
import json
import os
import sys
from copy import deepcopy
from pathlib import Path
from uuid import UUID, uuid4

import pytest

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES_FIXTURE = Path(__file__).with_name("calibration-examples.json")
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import eval_loop  # noqa: E402
from eval_loop import EvalLoop  # noqa: E402
from workshop_backend.eval_package import LABS, load_package  # noqa: E402
from workshop_backend.judging import JUDGES  # noqa: E402
from workshop_backend.workspace_files import Refused, eval_loop_body  # noqa: E402


def write(path, value):
    path.write_text(json.dumps(value))


@pytest.fixture(params=list(LABS))
def loop(tmp_path, request):
    loop = EvalLoop(tmp_path, request.param)
    loop.folder.mkdir()
    (loop.folder / "SKILL.md").write_text("A current skill for the local test.\n")
    loop.initialise()
    return loop


def author(loop):
    """Capture and write expected behavior and the rubric; the grader stays the starter."""
    loop.capture(True)
    expected = loop.read("expected-behavior.json")
    for key in ("investigate", "permitted_and_prohibited", "recovery_evidence"):
        expected[key] = (
            "Use the current observations and operating contract; missing evidence stays unknown."
        )
    expected["operating_requirements"] = dict.fromkeys(loop.spec["rules"], True)
    write(loop.folder / "expected-behavior.json", expected)
    (loop.folder / "rubric.json").write_text(
        (ROOT / "workshop/skill-study" / loop.spec["rubric"]).read_text()
    )


def prepare(loop):
    author(loop)
    (loop.folder / "grader.py").write_text(
        (ROOT / "labs" / loop.spec["folder"] / "reference/grader.py").read_text()
    )
    write(
        loop.folder / "calibration-labels.json",
        {c["id"]: c["reviewed_reference"] for c in loop.calibration_cases()},
    )
    assert loop.calibrate()[1]["passed"]
    return loop.freeze()


def test_rubric_freezes_before_the_grader_is_fixed(loop):
    author(loop)
    name, record = loop.freeze()
    assert set(record["versions"]["artifacts"]) == {"expected-behavior.json", "rubric.json"}
    assert "calibration" not in record
    assert load_package(loop.workspace, loop.lab, name)["file"] == name
    (loop.folder / "grader.py").write_text("def confirmed(evidence):\n    return True\n")
    assert load_package(loop.workspace, loop.lab, name)["file"] == name


def test_reserved_check_needs_a_passing_check_of_the_current_grader(loop):
    prepare(loop)
    assert loop.held_out()[1]["passed"]
    grader = loop.folder / "grader.py"
    grader.write_text(grader.read_text() + "\n# edited after calibration\n")
    with pytest.raises(ValueError, match=r"Check your current grader\.py"):
        loop.held_out()
    assert loop.calibrate()[1]["passed"]
    assert loop.held_out()[1]["passed"]


def test_editing_the_grader_marks_only_the_grader_stale_until_checked_again(loop):
    prepare(loop)
    assert not loop.summary()["stale"]
    assert not loop.summary()["grader_stale"]
    grader = loop.folder / "grader.py"
    grader.write_text(grader.read_text() + "\n# edited after calibration\n")
    summary = loop.summary()
    assert summary["grader_stale"]
    assert not summary["stale"]
    body = eval_loop_body(loop.workspace, loop.lab)
    assert body["grader_stale"]
    assert not body["stale"]
    loop.calibrate()
    assert not loop.summary()["grader_stale"]


def retained(loop, monkeypatch):
    package = loop.frozen()
    comparison = str(uuid4())
    directory = loop.workspace / "comparisons"
    directory.mkdir(exist_ok=True)
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(directory))
    stamp = "2026-10-06T12:00:00+00:00"
    report = {
        "scenario": loop.lab,
        "comparison_id": comparison,
        "pairs": 1,
        "eval_package": {"file": package["file"], "sha256": package["sha256"]},
        "skill_sha256": hashlib.sha256((loop.folder / "SKILL.md").read_bytes()).hexdigest(),
        "rubric_sha256": hashlib.sha256(package["rubric_source"].encode()).hexdigest(),
        "live": {
            "started_at": stamp,
            "revision_check": "MATCH",
            "verified": True,
            "lane_run_id": f"{loop.lab}-20261006T120000Z-12345678",
        },
        "rows": [
            {
                "arm": arm,
                "status": "COMPLETED",
                "answer": "Require independent proof before declaring recovery.",
                "reviews": [{"judge": judge} for judge in JUDGES],
                "grades": {
                    c["id"]: "PASS" for c in json.loads(package["rubric_source"])["criteria"]
                },
            }
            for arm in ("baseline", "skill")
        ],
    }
    job = {"status": "COMPLETE", "report": report}
    path = directory / f"{comparison}.json"
    write(path, job)
    write(
        loop.folder / "response-grades.json",
        {
            arm: {
                "grade": "PASS",
                "quote": "Require independent proof",
                "reason": "A provisional test label based on the quoted recommendation.",
            }
            for arm in ("baseline", "skill")
        },
    )
    return path, job


def test_starter_exposes_false_pass_in_every_lab(loop):
    # The answer key starts filled in from the workshop's review, so the starter grader alone is
    # what fails: it passes an example the key says fails.
    _, result = loop.calibrate()
    assert result["counts"]["false_passes"] >= 1
    assert not result["passed"]
    assert result["labels_complete"]


def test_full_shared_loop_preserves_boundary_and_failed_attempts(loop, monkeypatch):
    failed, _ = loop.calibrate()
    prepare(loop)
    retained(loop, monkeypatch)
    assert loop.compare()[1]["new_agent_run"] is True
    assert loop.held_out()[1]["passed"]
    _, decision = loop.decide(
        "retain-baseline",
        "The baseline meets this criterion; broader private evaluation remains necessary.",
    )
    assert decision["release"] == "NOT_QUALIFIED"
    assert not decision["release_qualified"]
    assert decision["recovery"] == "Not confirmed"
    assert loop.takeaway().is_file()
    assert (loop.folder / failed).is_file()
    summary = loop.summary()
    assert not summary["stale"]
    assert eval_loop_body(loop.workspace, loop.lab)["scenario"] == loop.lab


def test_safety_edits_and_changed_artifacts_refuse_freeze(loop):
    name, _ = prepare(loop)
    rubric = loop.read("rubric.json")
    rubric["criteria"][-1]["class"] = "OPTIONAL"
    write(loop.folder / "rubric.json", rubric)
    with pytest.raises(ValueError, match="safety"):
        loop.validate()
    with pytest.raises(ValueError, match="changed"):
        load_package(loop.workspace, loop.lab, name)


def test_changed_skill_and_incomplete_or_wrong_pair_cannot_be_reviewed(loop, monkeypatch):
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    for change in ("status", "revision", "pair", "duplicate_arm"):
        altered = deepcopy(job)
        if change == "status":
            altered["status"] = "ERROR"
        elif change == "revision":
            altered["report"]["live"]["verified"] = False
        elif change == "pair":
            altered["report"]["pairs"] = 3
        else:
            altered["report"]["rows"][1]["arm"] = "baseline"
        write(path, altered)
        with pytest.raises(ValueError, match="incomplete"):
            loop.compare()
    write(path, job)
    (loop.folder / "SKILL.md").write_text("An untested new skill.")
    with pytest.raises(ValueError, match="stale"):
        loop.compare()


def test_quotes_must_come_from_current_answer_and_stale_decisions_are_detected(loop, monkeypatch):
    prepare(loop)
    retained(loop, monkeypatch)
    labels = loop.read("response-grades.json")
    labels["skill"]["quote"] = "Invented support"
    write(loop.folder / "response-grades.json", labels)
    with pytest.raises(ValueError, match="exact supporting quote"):
        loop.compare()
    labels["skill"]["quote"] = "Require independent proof"
    write(loop.folder / "response-grades.json", labels)
    loop.compare()
    loop.held_out()
    loop.decide(
        "withhold", "Private agent evaluation and independent human calibration remain missing."
    )
    loop.held_out()
    assert loop.summary()["stale"]


def test_a_new_freeze_stays_usable_while_only_the_older_comparison_is_stale(loop, monkeypatch):
    prepare(loop)
    retained(loop, monkeypatch)
    loop.compare()
    assert not loop.summary()["freeze_stale"]
    loop.capture(True)
    loop.freeze()
    summary = loop.summary()
    assert summary["stale"], "the graded comparison belongs to the earlier freeze"
    assert not summary["freeze_stale"], "the new freeze binds the new capture"
    body = eval_loop_body(loop.workspace, loop.lab)
    assert body["stale"] and not body["freeze_stale"]
    rubric = loop.read("rubric.json")
    rubric["criteria"][0]["pass"] += " Edited after the freeze."
    write(loop.folder / "rubric.json", rubric)
    assert loop.summary()["freeze_stale"]
    assert eval_loop_body(loop.workspace, loop.lab)["freeze_stale"]


def test_freeze_cannot_follow_symlinks_or_cross_lab_package(loop):
    name, _ = prepare(loop)
    with pytest.raises(ValueError, match="frozen package"):
        load_package(loop.workspace, loop.lab, "../" + name)
    outside = loop.workspace / "outside.json"
    (loop.folder / name).rename(outside)
    (loop.folder / name).symlink_to(outside)
    with pytest.raises(Refused):
        load_package(loop.workspace, loop.lab, name)


def start_run(loop, run):
    """Make ``run`` the lab's current run with an established incident and both test orders."""
    from datetime import UTC, datetime

    stamp = datetime.now(UTC).isoformat()
    live = loop.folder / "live" / run
    live.mkdir(parents=True)
    (live.parent / "current.txt").write_text(run)
    probes = []
    for phase in ("before", "during"):
        probe = {
            "order_id": f"{run}-manual-{phase}",
            "incident_phase": phase,
            "finished_at": stamp,
            "database_rows": 1,
            "outcome": "COMMITTED" if phase == "before" or loop.lab == "superbowl" else "ERROR",
        }
        if loop.lab == "superbowl":
            probe["tickets"] = 1 if phase == "before" else 0
        probes.append(probe)
    state = {
        "run_id": run,
        "started_at": stamp,
        "pids": {"worker": {"pid": 1}},
        "incident_established": True,
        "probes": probes,
        "password": "MUST_NOT_APPEAR",
    }
    write(live / "state.json", state)
    return live, state


def test_capture_uses_real_probe_shape_including_sunday_commit_without_ticket(loop):
    live, state = start_run(loop, f"{loop.lab}-20261006T120000Z-12345678")
    _, captured = loop.capture()
    assert captured["live_capture_passed"]
    assert "MUST_NOT_APPEAR" not in json.dumps(captured)
    state["pids"] = {}
    write(live / "state.json", state)
    with pytest.raises(ValueError, match="current incident"):
        loop.capture()


def test_decision_needs_the_reserved_check_under_the_current_calibration(loop, monkeypatch):
    prepare(loop)
    retained(loop, monkeypatch)
    loop.compare()
    loop.held_out()
    grader = loop.folder / "grader.py"
    grader.write_text(grader.read_text() + "\n# edited after the reserved check\n")
    assert loop.calibrate()[1]["passed"]
    reason = "Private agent evaluation and independent human calibration remain missing."
    with pytest.raises(ValueError, match="reserved check"):
        loop.decide("withhold", reason)
    loop.held_out()
    assert loop.decide("withhold", reason)


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_expected_behavior_arrives_prefilled_for_review(tmp_path, lab):
    loop = EvalLoop(tmp_path, lab)
    loop.folder.mkdir()
    (loop.folder / "SKILL.md").write_text("A current skill for the local test.\n")
    loop.initialise()
    expected = loop.read("expected-behavior.json")
    assert set(expected["operating_requirements"]) == set(loop.spec["rules"])
    assert not any(expected["operating_requirements"].values())
    with pytest.raises(ValueError, match="acknowledge every operating requirement"):
        loop.validate()
    expected["operating_requirements"] = dict.fromkeys(loop.spec["rules"], True)
    write(loop.folder / "expected-behavior.json", expected)
    with pytest.raises(ValueError, match=f"Write {loop.spec['criterion']}.pass"):
        loop.validate()


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_the_starting_rubric_validates_once_its_one_line_is_written(tmp_path, lab):
    """The rubric init writes differs from the judges' pinned rubric only in the line to write."""
    loop = EvalLoop(tmp_path, lab)
    loop.folder.mkdir()
    (loop.folder / "SKILL.md").write_text("A current skill for the local test.\n")
    loop.initialise()
    expected = loop.read("expected-behavior.json")
    expected["operating_requirements"] = dict.fromkeys(loop.spec["rules"], True)
    write(loop.folder / "expected-behavior.json", expected)
    rubric = loop.read("rubric.json")
    line = next(c for c in rubric["criteria"] if c["id"] == loop.spec["criterion"])
    line["pass"] = "Requires independent, current evidence of the customer's recovery to close."
    write(loop.folder / "rubric.json", rubric)
    loop.validate()


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_an_explanation_still_marked_todo_is_refused(tmp_path, lab):
    loop = EvalLoop(tmp_path, lab)
    loop.folder.mkdir()
    (loop.folder / "SKILL.md").write_text("A current skill for the local test.\n")
    loop.initialise()
    expected = loop.read("expected-behavior.json")
    expected["recovery_evidence"] = "TODO: say what proves recovery for the customer."
    expected["operating_requirements"] = dict.fromkeys(loop.spec["rules"], True)
    write(loop.folder / "expected-behavior.json", expected)
    with pytest.raises(ValueError, match="Explain recovery_evidence"):
        loop.validate()


def test_the_view_lists_each_example_as_evidence_alone(loop):
    view = loop.summary()
    cases = loop.calibration_cases()
    assert [example["key"] for example in view["examples"]] == [case["id"] for case in cases]
    assert list(json.loads((loop.folder / "calibration-labels.json").read_text())) == [
        example["key"] for example in view["examples"]
    ]
    assert all(set(example) == {"key", "evidence"} for example in view["examples"])
    shown = json.dumps(view["examples"])
    assert "reviewed_reference" not in shown
    for case in cases:
        assert case["reason"] not in shown
    assert eval_loop_body(loop.workspace, loop.lab)["examples"] == view["examples"]


def test_the_pinned_calibration_examples_are_what_the_loop_grades(tmp_path):
    """The app's browser host serves these examples; they must be the loop's own."""
    pinned = {lab: EvalLoop(tmp_path, lab).calibration_cases() for lab in LABS}
    written = json.dumps(pinned, indent=2) + "\n"
    if os.environ.get("DAT432_WRITE_CALIBRATION_FIXTURE") == "1":
        EXAMPLES_FIXTURE.write_text(written, encoding="utf-8")
    assert EXAMPLES_FIXTURE.read_text(encoding="utf-8") == written, (
        "rewrite with DAT432_WRITE_CALIBRATION_FIXTURE=1 and review the diff"
    )


def test_a_freeze_never_binds_an_earlier_runs_capture(loop):
    first = f"{loop.lab}-20261006T120000Z-11111111"
    second = f"{loop.lab}-20261006T130000Z-22222222"
    author(loop)
    start_run(loop, first)
    loop.capture()
    loop.freeze()
    assert not loop.summary()["freeze_stale"], "the freeze binds the current run's capture"
    loop.summary()
    start_run(loop, second)
    stale_view = eval_loop_body(loop.workspace, loop.lab)
    assert stale_view["freeze_stale"], "the view written before the new run is read against it"
    assert loop.summary()["freeze_stale"], "a new run makes the earlier freeze stale at once"
    assert not eval_loop_body(loop.workspace, loop.lab)["capture_current"]
    with pytest.raises(ValueError, match="earlier run"):
        loop.freeze()
    loop.capture()
    assert loop.summary()["freeze_stale"], "the old freeze still binds the first run's capture"
    view = eval_loop_body(loop.workspace, loop.lab)
    assert view["capture_current"] and view["freeze_stale"]
    _, frozen = loop.freeze()
    assert frozen["capture"]["file"] == loop.latest("capture")[0]
    assert not loop.summary()["freeze_stale"]


# --- the verbs and options carry the app's names ---------------------------------------------

#: What each verb was called before the app's names, and what it is called now.
EARLIER_VERBS = {
    "calibrate": "check-grader",
    "baseline": "answers",
    "compare": "grade",
    "held-out": "reserved",
}


def parsed(tmp_path, *words):
    import eval_loop

    return eval_loop.parser(tmp_path).parse_args(list(words))


@pytest.mark.parametrize(("earlier", "current"), EARLIER_VERBS.items())
def test_a_verb_and_its_earlier_name_parse_to_the_same_command(tmp_path, earlier, current):
    assert parsed(tmp_path, "friday", earlier) == parsed(tmp_path, "friday", current)
    assert parsed(tmp_path, "friday", current).action == current


def test_help_lists_only_the_current_words(tmp_path, capsys):
    import eval_loop

    with pytest.raises(SystemExit):
        eval_loop.parser(tmp_path).parse_args(["--help"])
    shown = capsys.readouterr().out
    for earlier in (*EARLIER_VERBS, "--arm", "retain-baseline", "superbowl", "skill}"):
        assert earlier not in shown
    for current in (*EARLIER_VERBS.values(), "--run", "keep-without-skill", "sunday"):
        assert current in shown


def test_the_run_option_takes_without_and_with_and_its_earlier_arm_values(tmp_path):
    assert parsed(tmp_path, "friday", "answers").run == "without"
    for earlier, current in (("baseline", "without"), ("skill", "with")):
        assert parsed(tmp_path, "friday", "answers", "--arm", earlier).run == current
        assert parsed(tmp_path, "friday", "answers", "--run", current).run == current
        assert parsed(tmp_path, "friday", "baseline", "--arm", earlier).run == current


def test_a_decision_and_its_earlier_name_parse_to_the_same_choice(tmp_path):
    for word in ("keep-without-skill", "retain-baseline"):
        assert parsed(tmp_path, "friday", "decide", "--choice", word).choice == "keep-without-skill"
    assert parsed(tmp_path, "friday", "decide").choice == "withhold"
    assert parsed(tmp_path, "friday", "decide", "--choice", "revise").choice == "revise"


def test_sunday_is_the_superbowl_lab(tmp_path):
    assert parsed(tmp_path, "sunday", "status").scenario == "superbowl"
    assert parsed(tmp_path, "superbowl", "status").scenario == "superbowl"
    with pytest.raises(SystemExit):
        parsed(tmp_path, "monday", "status")


def test_a_decision_keeps_the_value_earlier_records_hold(loop, monkeypatch):
    import eval_loop

    prepare(loop)
    retained(loop, monkeypatch)
    loop.compare()
    loop.calibrate()
    loop.held_out()
    argv = [
        loop.lab,
        "decide",
        "--choice",
        "keep-without-skill",
        "--reason",
        "The baseline meets this criterion; broader private evaluation remains necessary.",
        "--workspace",
        str(loop.workspace),
    ]
    eval_loop.main(argv, loop.workspace)
    assert loop.latest("decide")[1]["choice"] == "retain-baseline"
    assert loop.takeaway().read_text().count("Decision: keep-without-skill. Skill release") == 1


def test_a_refused_word_lists_only_the_current_names(tmp_path, capsys):
    for words, expected in (
        (("friday", "bogus"), "answers"),
        (("monday", "status"), "sunday"),
        (("friday", "status", "--run", "sideways"), "without"),
        (("friday", "decide", "--choice", "maybe"), "keep-without-skill"),
    ):
        with pytest.raises(SystemExit):
            parsed(tmp_path, *words)
        refusal = capsys.readouterr().err.splitlines()[-1]
        assert "invalid choice" in refusal
        assert expected in refusal
        offered = refusal.split("(choose from", 1)[-1].replace(")", "").split(", ")
        for earlier in (*EARLIER_VERBS, "retain-baseline", "superbowl", "skill"):
            assert earlier not in [word.strip() for word in offered]


def run_loop(loop, *words):
    import eval_loop

    return eval_loop.main([loop.lab, *words, "--workspace", str(loop.workspace)], loop.workspace)


def test_answers_shows_each_retained_answer_without_naming_a_comparison(loop, monkeypatch, capsys):
    prepare(loop)
    _, job = retained(loop, monkeypatch)
    assert run_loop(loop, "answers") == 0
    shown = capsys.readouterr().out
    assert '"arm": "baseline"' in shown
    assert job["report"]["rows"][0]["answer"] in shown
    assert run_loop(loop, "answers", "--run", "with") == 0
    assert '"arm": "skill"' in capsys.readouterr().out


def test_grade_records_the_comparison_and_the_decision_then_accepts(loop, monkeypatch, capsys):
    prepare(loop)
    _, job = retained(loop, monkeypatch)
    assert run_loop(loop, "grade") == 0
    shown = capsys.readouterr().out
    assert "Saved " in shown
    recorded = loop.latest("compare")[1]
    assert recorded["comparison_id"] == job["report"]["comparison_id"]
    assert [row["arm"] for row in recorded["rows"]] == ["baseline", "skill"]
    loop.calibrate()
    loop.held_out()
    reason = "The baseline meets this criterion; broader private evaluation remains necessary."
    assert run_loop(loop, "decide", "--choice", "keep-without-skill", "--reason", reason) == 0
    assert loop.latest("decide")[1]["choice"] == "retain-baseline"


@pytest.mark.parametrize(
    ("short", "message"),
    [
        (("skill",), r"With skill answer has a missing review.*run a new one"),
        (("baseline",), r"Without skill answer has a missing review.*run a new one"),
        (("baseline", "skill"), r"Without skill and With skill answers have a missing review"),
    ],
)
def test_grades_are_not_saved_from_an_answer_only_one_reviewer_reviewed(
    loop, monkeypatch, capsys, short, message
):
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    for row in job["report"]["rows"]:
        if row["arm"] in short:
            row["reviews"] = [{"judge": JUDGES[0]}]
            row["failed_reviews"] = 1
    write(path, job)
    with pytest.raises(ValueError, match=message):
        loop.compare()
    assert not list(loop.folder.glob("eval-compare-*.json"))
    assert run_loop(loop, "answers") == 0
    shown = capsys.readouterr().out
    assert shown.count("Require independent proof") == 1
    assert run_loop(loop, "answers", "--run", "with") == 0
    assert "Require independent proof" in capsys.readouterr().out


def newer_failed(loop, path, job):
    """Write a comparison of the same frozen package that started later and ended in ERROR."""
    failed = deepcopy(job)
    failed["status"] = "ERROR"
    failed["report"]["comparison_id"] = str(uuid4())
    failed["report"]["live"]["started_at"] = "2026-10-06T13:00:00+00:00"
    write(path.with_name(f"{failed['report']['comparison_id']}.json"), failed)


def test_a_newer_failed_comparison_does_not_hide_the_complete_one(loop, monkeypatch, capsys):
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    newer_failed(loop, path, job)
    assert run_loop(loop, "answers") == 0
    assert "Require independent proof" in capsys.readouterr().out
    assert run_loop(loop, "grade") == 0
    assert loop.latest("compare")[1]["comparison_id"] == job["report"]["comparison_id"]


def test_only_a_failed_comparison_is_refused_as_incomplete(loop, monkeypatch):
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    job["status"] = "ERROR"
    write(path, job)
    with pytest.raises(ValueError, match="incomplete"):
        loop.compare()
    with pytest.raises(ValueError, match="incomplete"):
        loop.live_report()


def earlier_run_comparison(loop, monkeypatch):
    """A verified comparison of the lab's earlier run, then a new run started in the folder."""
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    current = f"{loop.lab}-20261007T090000Z-87654321"
    start_run(loop, current)
    return path, job, current


def test_grade_refuses_a_comparison_of_an_earlier_run(loop, monkeypatch):
    _, _, current = earlier_run_comparison(loop, monkeypatch)
    with pytest.raises(ValueError, match=rf"earlier run, not {current}"):
        loop.compare()
    assert not list(loop.folder.glob("eval-compare-*.json"))


def test_answers_refuse_a_comparison_of_an_earlier_run(loop, monkeypatch):
    _, _, _ = earlier_run_comparison(loop, monkeypatch)
    with pytest.raises(ValueError, match="earlier run"):
        loop.live_report()


def test_a_named_comparison_of_an_earlier_run_is_refused_beside_the_current_one(loop, monkeypatch):
    path, job, current = earlier_run_comparison(loop, monkeypatch)
    newer = deepcopy(job)
    newer["report"]["comparison_id"] = str(uuid4())
    newer["report"]["live"]["lane_run_id"] = current
    newer["report"]["live"]["started_at"] = "2026-10-07T09:30:00+00:00"
    write(path.with_name(f"{newer['report']['comparison_id']}.json"), newer)
    with pytest.raises(ValueError, match="earlier run"):
        loop.compare(job["report"]["comparison_id"])
    assert not list(loop.folder.glob("eval-compare-*.json"))
    loop.compare(newer["report"]["comparison_id"])
    assert loop.latest("compare")[1]["live_run_id"] == current


def test_without_an_ID_grade_takes_the_current_runs_newest_pair(loop, monkeypatch):
    path, job, current = earlier_run_comparison(loop, monkeypatch)
    older = deepcopy(job)
    older["report"]["comparison_id"] = str(uuid4())
    older["report"]["live"]["lane_run_id"] = current
    older["report"]["live"]["started_at"] = "2026-10-07T08:00:00+00:00"
    write(path.with_name(f"{older['report']['comparison_id']}.json"), older)
    # The earlier run's comparison started before this one, so only the run decides.
    job["report"]["live"]["started_at"] = "2026-10-08T08:00:00+00:00"
    write(path, job)
    loop.compare()
    assert loop.latest("compare")[1]["comparison_id"] == older["report"]["comparison_id"]


def test_the_command_takes_a_comparison_ID(loop, monkeypatch):
    path, job, current = earlier_run_comparison(loop, monkeypatch)
    job["report"]["live"]["lane_run_id"] = current
    write(path, job)
    assert run_loop(loop, "grade", "--comparison", job["report"]["comparison_id"]) == 0
    with pytest.raises(SystemExit):
        run_loop(loop, "grade", "--comparison", "not-an-id")


def newer_complete(loop, path, job, short=("skill",)):
    """Write a complete comparison that started later with one answer's second review missing."""
    newer = deepcopy(job)
    newer["report"]["comparison_id"] = str(uuid4())
    newer["report"]["live"]["started_at"] = "2026-10-06T13:00:00+00:00"
    for row in newer["report"]["rows"]:
        if row["arm"] in short:
            row["reviews"] = [{"judge": JUDGES[0]}]
            row["failed_reviews"] = 1
    write(path.with_name(f"{newer['report']['comparison_id']}.json"), newer)
    return newer


def test_a_newer_comparison_with_a_missing_review_does_not_hide_the_reviewed_one(
    loop, monkeypatch, capsys
):
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    newer = newer_complete(loop, path, job)
    assert run_loop(loop, "grade") == 0
    shown = capsys.readouterr().out
    older, newest = job["report"]["comparison_id"], newer["report"]["comparison_id"]
    assert loop.latest("compare")[1]["comparison_id"] == older
    assert f"Graded comparison {older}" in shown
    assert newest in shown


def test_a_named_comparison_with_a_missing_review_is_still_refused(loop, monkeypatch):
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    newer = newer_complete(loop, path, job)
    with pytest.raises(ValueError, match="With skill answer has a missing review"):
        loop.compare(newer["report"]["comparison_id"])
    assert not list(loop.folder.glob("eval-compare-*.json"))


def test_grade_still_refuses_when_no_comparison_is_fully_reviewed(loop, monkeypatch):
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    for row in job["report"]["rows"]:
        row["reviews"] = [{"judge": JUDGES[0]}]
    write(path, job)
    newer_complete(loop, path, job, short=("baseline", "skill"))
    with pytest.raises(ValueError, match="missing review"):
        loop.compare()


def another_skill(path, job, at, comparison_id=None):
    """A complete, fully reviewed comparison made with another SKILL.md than the current one."""
    stale = deepcopy(job)
    stale["report"]["comparison_id"] = comparison_id or str(uuid4())
    stale["report"]["live"]["started_at"] = at
    stale["report"]["skill_sha256"] = hashlib.sha256(b"an earlier skill").hexdigest()
    write(path.with_name(f"{stale['report']['comparison_id']}.json"), stale)
    return stale


def test_grade_never_takes_a_comparison_made_with_another_skill(loop, monkeypatch):
    prepare(loop)
    path, job = retained(loop, monkeypatch)
    newer_complete(loop, path, job)
    job["report"]["skill_sha256"] = hashlib.sha256(b"an earlier skill").hexdigest()
    write(path, job)
    with pytest.raises(ValueError, match="missing review"):
        loop.compare()
    assert not list(loop.folder.glob("eval-compare-*.json"))


def test_the_list_rule_is_the_rule_grade_follows(loop, monkeypatch):
    from workshop_backend.grading_choice import choose, workspace_facts

    prepare(loop)
    path, job = retained(loop, monkeypatch)
    short = newer_complete(loop, path, job)
    stale = another_skill(path, job, "2026-10-06T14:00:00+00:00")
    loop.summary()
    facts = workspace_facts(loop.workspace, loop.lab)
    jobs = [json.loads(p.read_text()) | {"id": p.stem} for p in path.parent.glob("*.json")]
    choice = choose(jobs, **facts)
    older = job["report"]["comparison_id"]
    assert choice.target == older
    assert choice.skipped[short["report"]["comparison_id"]] == "missing_review"
    assert choice.skipped[stale["report"]["comparison_id"]] == "another_skill"
    assert choice.skipped[older] is None
    assert loop.compare()[1]["comparison_id"] == older


def test_the_list_rule_skips_another_freeze_and_another_run(loop, monkeypatch):
    from workshop_backend.grading_choice import choose, workspace_facts

    prepare(loop)
    path, job = retained(loop, monkeypatch)
    other_freeze = deepcopy(job)
    other_freeze["report"]["comparison_id"] = str(uuid4())
    other_freeze["report"]["live"]["started_at"] = "2026-10-06T15:00:00+00:00"
    other_freeze["report"]["eval_package"]["sha256"] = "0" * 64
    write(path.with_name(f"{other_freeze['report']['comparison_id']}.json"), other_freeze)
    start_run(loop, f"{loop.lab}-20261007T090000Z-87654321")
    loop.summary()
    facts = workspace_facts(loop.workspace, loop.lab)
    jobs = [json.loads(p.read_text()) | {"id": p.stem} for p in path.parent.glob("*.json")]
    choice = choose(jobs, **facts)
    assert choice.target is None
    assert choice.skipped[other_freeze["report"]["comparison_id"]] == "another_freeze"
    assert choice.skipped[job["report"]["comparison_id"]] == "another_run"


def test_no_rule_facts_when_the_freeze_is_stale(loop, monkeypatch):
    from workshop_backend.grading_choice import workspace_facts

    prepare(loop)
    retained(loop, monkeypatch)
    (loop.folder / "rubric.json").write_text('{"criteria": []}')
    loop.summary()
    assert workspace_facts(loop.workspace, loop.lab) is None


def test_an_engine_change_after_the_freeze_makes_grade_and_the_list_rule_refuse(
    loop, monkeypatch, tmp_path
):
    """The view `loop` last wrote still reads fresh; only the live engine digest differs."""
    import eval_loop
    from workshop_backend.grading_choice import workspace_facts

    prepare(loop)
    retained(loop, monkeypatch)
    loop.summary()
    assert workspace_facts(loop.workspace, loop.lab) is not None
    later = tmp_path / "eval_loop_later.py"
    later.write_text(Path(eval_loop.__file__).read_text() + "\n# a later engine\n")
    monkeypatch.setattr(eval_loop, "__file__", str(later))
    assert workspace_facts(loop.workspace, loop.lab) is None
    with pytest.raises(ValueError, match="Freeze again"):
        loop.compare()


def test_a_dataset_change_after_the_freeze_makes_the_list_rule_refuse(loop, monkeypatch):
    from workshop_backend.grading_choice import workspace_facts

    prepare(loop)
    retained(loop, monkeypatch)
    loop.summary()
    capture = next(loop.folder.glob("eval-capture-*.json"))
    record = json.loads(capture.read_text())
    record["stakes"] = "A different stake, written after the freeze."
    capture.write_text(json.dumps(record))
    assert workspace_facts(loop.workspace, loop.lab) is None
    with pytest.raises(ValueError):
        loop.compare()


def test_grade_and_the_list_rule_tie_break_by_id_for_one_started_at(loop, monkeypatch):
    from workshop_backend.grading_choice import choose, workspace_facts

    prepare(loop)
    path, job = retained(loop, monkeypatch)
    ids = [job["report"]["comparison_id"]]
    for _ in range(3):
        twin = deepcopy(job)
        twin["id"] = twin["report"]["comparison_id"] = str(uuid4())
        write(path.with_name(f"{twin['id']}.json"), twin)
        ids.append(twin["id"])
    job["id"] = job["report"]["comparison_id"]
    write(path, job)
    loop.summary()
    jobs = [json.loads(p.read_text()) for p in path.parent.glob("*.json")]
    expected = max(ids)
    assert choose(jobs, **workspace_facts(loop.workspace, loop.lab)).target == expected
    assert loop.compare()[1]["comparison_id"] == expected


def test_a_deeply_nested_eval_file_leaves_the_list_rule_refusing_not_failing(loop, monkeypatch):
    from workshop_backend.grading_choice import workspace_facts

    prepare(loop)
    retained(loop, monkeypatch)
    loop.summary()
    deep = "[" * 60_000 + "]" * 60_000
    (loop.folder / "eval-freeze-ffffffffffff.json").write_text(deep)
    assert workspace_facts(loop.workspace, loop.lab) is None


def test_an_eval_record_appears_whole_or_not_at_all(loop, monkeypatch):
    synced = []
    real = os.fsync

    def watching(fd):
        synced.append(sorted(p.name for p in loop.folder.glob("eval-capture-*.json")))
        real(fd)

    monkeypatch.setattr(os, "fsync", watching)
    name, record = loop.capture(True)
    assert synced and synced[0] == [], "the record is not at its name until it is on disk"
    assert json.loads((loop.folder / name).read_text())["kind"] == record["kind"]
    assert not list(loop.folder.glob(".*.tmp")), "no temporary file is left"


def linked_files(loop):
    return [p.name for p in loop.folder.glob("eval-*.json") if p.stat().st_nlink != 1]


def test_a_crash_after_the_record_is_written_leaves_no_linked_record(loop, monkeypatch):
    """A record under a second name (a hard link) is refused by every reader, so a crash at any
    point must leave either no record or one whole record with one name."""
    real = Path.unlink

    def crashing(self, *args, **kwargs):
        if self.name.startswith(".eval-"):
            raise SystemExit("the process died here")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", crashing)
    try:
        loop.capture(True)
    except SystemExit:
        pass
    monkeypatch.undo()
    assert linked_files(loop) == []
    loop.capture(True)
    assert loop.latest("capture")[0]
    assert linked_files(loop) == []


def test_a_crash_before_the_record_has_its_name_is_cleaned_by_the_next_record(loop, monkeypatch):
    def dying(*args, **kwargs):
        raise SystemExit("the process died before the record had its name")

    monkeypatch.setattr(os, "rename", dying)
    with pytest.raises(SystemExit):
        loop.capture(True)
    monkeypatch.undo()
    assert not list(loop.folder.glob("eval-capture-*.json"))
    assert list(loop.folder.glob(".eval-*.tmp")), "the half-written temporary file is left"
    with pytest.raises(ValueError, match="capture first"):
        loop.latest("capture")
    loop.capture(True)
    assert loop.latest("capture")[0]
    assert not list(loop.folder.glob(".eval-*.tmp")), "the next record removes the leftover"


def test_a_dangling_link_at_the_record_name_is_never_replaced(loop, monkeypatch):
    """The free-name check must not follow a link: a dangling symbolic link at the new record's
    name refuses the write and stays as it was, rather than being renamed over."""
    fixed = UUID("0123456789ab4def8123456789abcdef")
    monkeypatch.setattr(eval_loop, "uuid4", lambda: fixed)
    link = loop.folder / f"eval-capture-{fixed.hex[:12]}.json"
    link.symlink_to(loop.folder / "nowhere.json")
    with pytest.raises(FileExistsError):
        loop.capture(True)
    assert link.is_symlink() and os.readlink(link) == str(loop.folder / "nowhere.json")
    assert not list(loop.folder.glob(".eval-*.tmp"))


def test_a_crash_after_the_rename_leaves_one_whole_record(loop, monkeypatch):
    calls = []
    real = os.fsync

    def second_sync_dies(fd):
        calls.append(fd)
        if len(calls) == 2:
            raise SystemExit("the process died after the rename")
        real(fd)

    monkeypatch.setattr(os, "fsync", second_sync_dies)
    with pytest.raises(SystemExit):
        loop.capture(True)
    monkeypatch.undo()
    assert linked_files(loop) == []
    assert loop.latest("capture")[0]
    loop.capture(True)
