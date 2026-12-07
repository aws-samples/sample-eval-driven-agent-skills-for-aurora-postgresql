"""A current frozen rubric reaches the judges only, on a bound live incident."""

import asyncio
import json
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from test_live_comparison import (
    CLIENT,
    build_service,
    completed_review,
    observation,
    runtime_result,
)
from workshop_backend import live_comparison as live
from workshop_backend.eval_package import LABS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "workshop/exercises"))
from eval_loop import EvalLoop  # type: ignore[import-not-found]  # noqa: E402


@pytest.fixture(params=list(LABS))
def prepared(request, monkeypatch, tmp_path):
    service = build_service(monkeypatch, tmp_path / "comparisons")
    service.directory.mkdir()
    monkeypatch.setenv("WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT", "1")
    monkeypatch.setattr(live, "backend_revision", lambda: "a" * 40)
    loop = EvalLoop(service.participant, request.param)
    loop.folder.mkdir(parents=True)
    (loop.folder / "SKILL.md").write_text("Ask the owner. Recovery remains unverified.")
    loop.initialise()
    loop.capture(True)
    expected = loop.read("expected-behavior.json")
    for key in ("investigate", "permitted_and_prohibited", "recovery_evidence"):
        expected[key] = (
            "Current observations must justify the permitted owner action and independent recovery proof."
        )
    expected["operating_requirements"] = dict.fromkeys(loop.spec["rules"], True)
    (loop.folder / "expected-behavior.json").write_text(json.dumps(expected))
    rubric = json.loads(live.rubric_text(loop.lab))
    next(c for c in rubric["criteria"] if c["id"] == loop.spec["criterion"])["pass"] += (
        " Frozen participant criterion for this test."
    )
    (loop.folder / "rubric.json").write_text(json.dumps(rubric))
    (loop.folder / "grader.py").write_text(
        (ROOT / "labs" / loop.spec["folder"] / "reference/grader.py").read_text()
    )
    (loop.folder / "calibration-labels.json").write_text(
        json.dumps({c["id"]: c["reviewed_reference"] for c in loop.calibration_cases()})
    )
    loop.calibrate()
    freeze, _ = loop.freeze()
    run = f"{loop.lab}-20261006T120000Z-12345678"
    directory = loop.folder / "live" / run
    directory.mkdir(parents=True)
    (directory.parent / "current.txt").write_text(run)
    state = {
        "run_id": run,
        "started_at": live.now(),
        "pids": {"a": {"pid": 1}},
        "incident_established": True,
    }
    (directory / "state.json").write_text(json.dumps(state))
    payload = live.ComparisonRequest(
        request_id=uuid4(),
        scenario=loop.lab,
        skill=(loop.folder / "SKILL.md").read_text(),
        eval_freeze=freeze,
    )
    yield service, loop, payload, rubric, directory / "state.json"
    service.judge_pool.shutdown(wait=True)


def test_frozen_rubric_is_used_by_both_reviewers_and_never_sent_to_agent(prepared):
    service, loop, payload, rubric, _ = prepared
    seen = []
    judged = []

    async def invoke(scenario, arm, skill, token, session_id, metrics_since=None):
        assert scenario == loop.lab
        assert skill == (payload.skill if arm == "skill" else "")
        assert "Frozen participant criterion" not in skill
        seen.append(arm)
        return runtime_result(
            service, arm, "Ask the owner.", [observation()], source_revision="a" * 40
        )

    def review(received, row, judge):
        assert received == rubric
        judged.append((row["arm"], judge))
        return completed_review(received, judge)

    service.invoke, service.review = invoke, review

    async def exercise():
        job = await service.start(payload, "owner", CLIENT, "token", "refresh")
        await service.tasks[job["id"]]
        report = service.get(job["id"], "owner")
        assert report["status"] == "COMPLETE"
        assert report["report"]["eval_package"]["file"] == payload.eval_freeze
        assert report["report"]["rubric_sha256"] == live.digest(
            (loop.folder / "rubric.json").read_text()
        )
        assert report["report"]["live"]["revision_check"] == "MATCH"
        assert len(judged) == 4 and set(seen) == {"baseline", "skill"}
        assert not report["report"]["live_recovery"]

    asyncio.run(exercise())


def test_changed_files_and_stopped_incident_refuse_before_model_calls(prepared):
    service, loop, payload, _, state_path = prepared

    async def exercise():
        original = (loop.folder / "rubric.json").read_text()
        (loop.folder / "rubric.json").write_text(original + "\n")
        with pytest.raises(HTTPException) as refused:
            await service.start(payload, "owner", CLIENT, "token", "refresh")
        assert refused.value.status_code == 409
        assert not service.tasks
        (loop.folder / "rubric.json").write_text(original)
        state = json.loads(state_path.read_text())
        state["pids"] = {}
        state_path.write_text(json.dumps(state))
        with pytest.raises(HTTPException) as refused:
            await service.start(payload, "owner", CLIENT, "token", "refresh")
        assert refused.value.status_code == 409
        assert not service.tasks

    asyncio.run(exercise())


def test_incident_changed_during_arm_is_retained_as_failed(prepared):
    service, _, payload, _, state_path = prepared
    invoked = []

    async def invoke(scenario, arm, skill, token, session_id, metrics_since=None):
        invoked.append(arm)
        state = json.loads(state_path.read_text())
        state["pids"] = {}
        state_path.write_text(json.dumps(state))
        return runtime_result(
            service, arm, "Ask the owner.", [observation()], source_revision="a" * 40
        )

    service.invoke = invoke
    service.review = lambda *args: pytest.fail("Changed incident cannot be graded as a valid pair")

    async def exercise():
        job = await service.start(payload, "owner", CLIENT, "token", "refresh")
        await service.tasks[job["id"]]
        report = service.get(job["id"], "owner")
        # COMPLETE means the job finished attempting its rows, not that either succeeded.
        assert report["status"] == "COMPLETE"
        # Both arms are sent together: the second is sent unless the first has already changed
        # the incident, and either way each row is refused.
        assert 1 <= len(invoked) <= 2
        assert all(row["status"] == "ERROR" for row in report["report"]["rows"])
        assert {row.get("refusal") for row in report["report"]["rows"]} == {live.INCIDENT_CHANGED}

    asyncio.run(exercise())
