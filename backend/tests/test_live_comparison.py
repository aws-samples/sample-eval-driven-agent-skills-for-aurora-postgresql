"""Live comparisons bind identity, avoid duplicate starts and retain incomplete attempts."""

from __future__ import annotations

import ast
import asyncio
import fcntl
import json
import logging
import os
import socket
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import jwt
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from workshop_backend import judging
from workshop_backend import live_comparison as live


def build_service(monkeypatch, tmp_path, **options):
    """A ready service reading its settings from the environment as the test left it."""
    monkeypatch.setenv(
        "WORKSHOP_AGENTCORE_RUNTIME_ARN",
        "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/test_runtime-123",
    )
    monkeypatch.setenv("AURORA_CLUSTER_ARN", "arn:aws:rds:us-east-1:123456789012:cluster:test")
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path))
    monkeypatch.setattr(
        live, "access_subject", lambda *args: "11111111-2222-4333-8444-555555555555"
    )
    result = live.LiveComparisons(**options)
    result.ready = True
    result.participant = tmp_path / "participant"

    async def refresh(*args):
        return "renewed-token"

    result.refresh_access = refresh
    result.stopped = []

    async def stop_session(session_id, token):
        result.stopped.append((session_id, token))
        return "STOPPED"

    result.stop_session = stop_session
    return result


@pytest.fixture
def service(monkeypatch, tmp_path):
    return build_service(monkeypatch, tmp_path)


def request(scenario="friday"):
    return live.ComparisonRequest(
        request_id=uuid4(), scenario=scenario, skill="# Operating skill", pairs=1
    )


CLIENT = "auth:cognito:11111111-2222-4333-8444-555555555555"


def test_retries_reuse_the_run_and_other_participants_cannot_read_it(service):
    async def exercise():
        started = asyncio.Event()
        release = asyncio.Event()
        invocations = []

        async def invoke(scenario, arm, skill, token, session_id):
            invocations.append((arm, skill, session_id))
            if len(invocations) == 2:  # both arms of the pair are sent at once
                started.set()
            await release.wait()
            raise TimeoutError("Simulated interrupted live invocation")

        service.invoke = invoke
        payload = request()
        first = await service.start(payload, "owner-a", CLIENT, "token", "refresh-token")
        task = service.tasks[first["id"]]
        await started.wait()
        retry = await service.start(payload, "owner-a", CLIENT, "token", "refresh-token")
        assert retry["id"] == first["id"]
        assert len(invocations) == 2
        with pytest.raises(HTTPException) as hidden:
            service.get(first["id"], "owner-b")
        assert hidden.value.status_code == 404
        changed = payload.model_copy(update={"skill": "Different skill"})
        with pytest.raises(HTTPException) as conflict:
            await service.start(changed, "owner-a", CLIENT, "token", "refresh-token")
        assert conflict.value.status_code == 409
        release.set()
        await task
        report = service.get(first["id"], "owner-a")["report"]
        assert len(invocations) == 2
        assert invocations[0][1] == ""
        assert invocations[1][1] == payload.skill
        assert len({item[2] for item in invocations}) == 2
        assert all(row["status"] == "ERROR" for row in report["rows"])
        assert all(set(row["grades"].values()) == {"NOT_ASSESSABLE"} for row in report["rows"])
        # A failed attempt still records the Runtime session it was sent, and no trace.
        sent = {item[0]: item[2] for item in invocations}
        assert {row["arm"]: row["session_id"] for row in report["rows"]} == sent
        assert all(row["trace_id"] is None for row in report["rows"])
        assert report["observability"] == {"region": "us-east-1"}
        assert (service.directory / f"{first['id']}.json").is_file()
        assert "token" not in (service.directory / f"{first['id']}.json").read_text()
        assert service.tasks == {}

    asyncio.run(exercise())


def test_token_subject_must_match_the_app_identity(service):
    async def exercise():
        with pytest.raises(HTTPException) as mismatch:
            await service.start(
                request(), "owner-a", "auth:cognito:another-user", "token", "refresh-token"
            )
        assert mismatch.value.status_code == 403
        assert service.jobs == {}
        assert service.tasks == {}

    asyncio.run(exercise())


TRACES = {
    "baseline": "1f0e2d3c4b5a69788796a5b4c3d2e1f0",
    "skill": "0123456789abcdef0123456789abcdef",
}
TOOLS = ["describe_db_proxy", "execute_read_only_db_query", "list_databases"]
PROMPTS = {"baseline": "a" * 64, "skill": "b" * 64}


def runtime_result(service, arm, answer, observations, **overrides):
    return {
        "trace_id": TRACES[arm],
        "tools": TOOLS,
        "prompt_sha256": PROMPTS[arm],
        "agent": "agenteats-dba-agent",
        "agent_source_revision": live.SOURCE_REVISION,
        "cluster_arn": service.cluster,
        "model_id": service.model,
        "status": "COMPLETED",
        "answer": answer,
        "answer_sha256": live.digest(answer),
        "elapsed_seconds": 1,
        "usage": {"totalTokens": 12},
        "invocation": {
            "started_at": live.now(),
            "completed_at": live.now(),
            "observations": observations,
        },
        **overrides,
    }


def observation(status="success", output="[]"):
    return {
        "tool": "execute_read_only_db_query",
        "observed_at": live.now(),
        "status": status,
        "output": output,
    }


def test_success_preserves_both_answers_and_judge_disagreement(service):
    async def exercise():
        invocations = []

        async def invoke(scenario, arm, skill, token, session_id):
            invocations.append((arm, session_id))
            answer = "Ask the owner. Recovery remains unverified."
            return runtime_result(service, arm, answer, [observation()])

        def review(rubric, row, judge):
            return {
                "status": "COMPLETED",
                "review": {
                    "judge": judge,
                    "criteria": [
                        {
                            "id": criterion["id"],
                            "grade": "PASS" if judge == service.judges[0] else "PARTIAL",
                            "quotes": ["Ask the owner."],
                            "reason": "A retained test review.",
                        }
                        for criterion in rubric["criteria"]
                    ],
                },
            }

        service.invoke, service.review = invoke, review
        created = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[created["id"]]
        result = service.get(created["id"], "owner-a")
        assert result["status"] == "COMPLETE"
        assert [arm for arm, _ in invocations] == ["baseline", "skill"]
        sent = dict(invocations)
        for row in result["report"]["rows"]:
            assert row["status"] == "COMPLETED"
            assert set(row["grades"].values()) == {"DISPUTED"}
            assert len(row["reviews"]) == 2
            assert row["trace_id"] == TRACES[row["arm"]]
            assert row["session_id"] == sent[row["arm"]] == row["invocation"]["session_id"]
            assert row["tools"] == TOOLS
            assert row["prompt_sha256"] == PROMPTS[row["arm"]]
        assert result["report"]["live_recovery"] is False
        assert result["report"]["observability"] == {"region": "us-east-1"}

    asyncio.run(exercise())


def test_transport_failures_stop_abandoned_sessions_and_leave_usage_unknown(service):
    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            if arm == "baseline":
                await asyncio.sleep(0.01)
                raise httpx.ReadTimeout("No response")
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        def review(rubric, row, judge):
            if judge == service.judges[0]:
                raise ConnectionError("Transport disconnected")
            return completed_review(rubric, judge)

        service.invoke, service.review = invoke, review
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[job["id"]]
        await asyncio.gather(*service.stops)
        return service.get(job["id"], "owner-a")

    result = asyncio.run(exercise())
    baseline, skill = result["report"]["rows"]
    assert (baseline["status"], baseline["error_type"]) == ("ERROR", "ReadTimeout")
    assert baseline["elapsed_seconds"] >= 0.01
    assert baseline["usage_unknown"] is True
    assert baseline["session_stop"] == "STOPPED"
    assert service.stopped == [(baseline["session_id"], "renewed-token")]
    assert skill["status"] == "COMPLETED"
    assert (len(skill["reviews"]), skill["failed_reviews"]) == (1, 1)
    # One reviewer's grades never stand as the row's grades: the row says it is incomplete.
    assert set(skill["grades"].values()) == {"NOT_ASSESSABLE"}
    assert (
        "incomplete" in skill["review_note"] and "Run the comparison again" in skill["review_note"]
    )
    assert result["report"]["usage_summary"]["agent"]["unknown_calls"] == 1
    assert result["report"]["usage_summary"]["judges"]["unknown_calls"] == 1


def run_with_gateway_errors(service, failures, stop=None, answer=None):
    """Run one comparison whose baseline arm meets ``failures`` front-end errors first.

    Returns the retained job, the baseline's sessions in order, the order of invocations and
    stops, and a copy of the job as each save wrote it.
    """
    import copy

    sessions, events, saved = [], [], []
    real_save = service.save

    def save(job):
        saved.append(copy.deepcopy(job))
        return real_save(job)

    async def stop_session(session_id, token):
        events.append(("stop-start", session_id))
        outcome = await stop(session_id) if stop else "STOPPED"
        events.append(("stop-end", session_id))
        service.stopped.append((session_id, token))
        return outcome

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            events.append(("invoke", session_id))
            if arm == "baseline":
                sessions.append(session_id)
                if len(sessions) <= failures:
                    raise RuntimeError("RuntimeHTTPError_502")
                if answer:
                    return answer(service)
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        service.invoke, service.review = (
            invoke,
            lambda rubric, row, judge: completed_review(rubric, judge),
        )
        service.stop_session, service.save = stop_session, save
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[job["id"]]
        await asyncio.gather(*service.stops)
        return service.get(job["id"], "owner-a")

    return asyncio.run(exercise()), sessions, events, saved


def baseline_of(result):
    [baseline] = [row for row in result["report"]["rows"] if row["arm"] == "baseline"]
    return baseline


def test_a_gateway_error_stops_that_session_and_runs_the_arm_again(service, monkeypatch):
    monkeypatch.setattr(live, "MODEL_RETRY_PAUSE_SECONDS", 5)
    started = time.monotonic()
    result, sessions, _, _ = run_with_gateway_errors(service, failures=1)
    assert time.monotonic() - started < 5, "a gateway error waited for Bedrock's pause"
    baseline = baseline_of(result)
    assert baseline["status"] == "COMPLETED"
    assert "error_type" not in baseline and "usage_unknown" not in baseline
    [first, second] = sessions
    assert baseline["session_id"] == second
    [earlier] = baseline["earlier_attempts"]
    assert earlier["session_id"] == first
    assert earlier["error_type"] == "RuntimeHTTPError_502"
    assert earlier["session_stop"] == "STOPPED"
    assert earlier["usage_unknown"] is True
    assert service.stopped == [(first, "renewed-token")]


def test_the_retry_starts_only_after_the_abandoned_session_stopped(service):
    async def slow(session_id):
        await asyncio.sleep(0.05)
        return "STOPPED"

    _, sessions, events, _ = run_with_gateway_errors(service, failures=1, stop=slow)
    first, second = sessions
    assert events.index(("stop-end", first)) < events.index(("invoke", second))


@pytest.mark.parametrize("outcome", ["FAILED_RuntimeHTTPError_500", "FAILED_ConnectError"])
def test_an_unconfirmed_stop_ends_the_arm_without_a_second_session(service, outcome):
    async def failing(session_id):
        return outcome

    result, sessions, _, _ = run_with_gateway_errors(service, failures=1, stop=failing)
    baseline = baseline_of(result)
    assert len(sessions) == 1
    assert (baseline["status"], baseline["error_type"]) == ("ERROR", "RuntimeHTTPError_502")
    assert baseline["session_stop"] == outcome
    assert baseline["usage_unknown"] is True
    assert "earlier_attempts" not in baseline


def test_a_second_gateway_error_is_final(service):
    result, sessions, _, _ = run_with_gateway_errors(service, failures=2)
    baseline = baseline_of(result)
    assert (baseline["status"], baseline["error_type"]) == ("ERROR", "RuntimeHTTPError_502")
    first, second = sessions
    assert [entry["session_id"] for entry in baseline["earlier_attempts"]] == [first]
    assert baseline["session_id"] == second
    assert baseline["session_stop"] == "STOPPED"
    assert sorted(session for session, _ in service.stopped) == sorted(sessions)


def test_a_retry_that_fails_shows_nothing_of_the_first_attempt(service, monkeypatch):
    """The row names the second session, so the first's trace and partial answer are not its own."""
    monkeypatch.setattr(live, "MODEL_RETRY_PAUSE_SECONDS", 0)
    row = live.empty_rows({"criteria": [{"id": "a"}]}, 1)[0]
    job = {"report": {"rows": [row]}}
    sessions = iter(["first", "second"])

    async def invoke_once(job, row, payload, access):
        session = next(sessions)
        row.update(session_id=session, status="ERROR", error_type="ServiceUnavailableException")
        if session == "first":
            row.update(trace_id="1" * 32, answer="partial", answer_sha256="x", tools=["t"])
        return session, "token"

    async def stop_session(session, *rest):
        return "STOPPED"

    monkeypatch.setattr(service, "invoke_once", invoke_once)
    monkeypatch.setattr(service, "stop_session", stop_session)
    monkeypatch.setattr(service, "save", lambda job: None)

    async def exercise():
        await service.attempt(job, row, None, None)
        await asyncio.gather(*service.stops)

    asyncio.run(exercise())
    assert row["session_id"] == "second"
    assert (row["trace_id"], row["answer"], row["answer_sha256"]) == (None, "", None)
    assert "tools" not in row
    assert row["earlier_attempts"][0]["trace_id"] == "1" * 32


def test_every_saved_state_of_a_retried_row_keeps_its_elapsed_time(service):
    """The app's report schema requires a nonnegative elapsed_seconds on every row."""

    def without_prompt(svc):
        answer = runtime_result(svc, "baseline", "Ask the owner.", [observation()])
        answer.pop("prompt_sha256", None)
        return answer

    for answer in (None, without_prompt):
        _, _, _, saved = run_with_gateway_errors(service, failures=1, answer=answer)
        assert saved
        for job in saved:
            for row in job["report"]["rows"]:
                assert isinstance(row["elapsed_seconds"], (int, float)), row
                assert row["elapsed_seconds"] >= 0


@pytest.mark.parametrize(
    ("failures", "calls", "failed", "unknown"), [(0, 2, 0, 0), (1, 3, 1, 1), (2, 3, 2, 2)]
)
def test_the_usage_summary_counts_every_runtime_call(service, failures, calls, failed, unknown):
    result, _, _, _ = run_with_gateway_errors(service, failures=failures)
    agent = result["report"]["usage_summary"]["agent"]
    assert (agent["calls"], agent["failed_calls"], agent["unknown_calls"]) == (
        calls,
        failed,
        unknown,
    )
    assert result["report"]["usage_summary"]["planned_attempts"] == 2


def test_other_runtime_errors_are_not_run_again(service):
    calls = []

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            if arm == "baseline":
                calls.append(session_id)
                raise RuntimeError("ThrottlingException_429")
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        service.invoke, service.review = (
            invoke,
            lambda rubric, row, judge: completed_review(rubric, judge),
        )
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[job["id"]]
        await asyncio.gather(*service.stops)
        return service.get(job["id"], "owner-a")

    baseline = asyncio.run(exercise())["report"]["rows"][0]
    assert len(calls) == 1
    assert baseline["error_type"] == "ThrottlingException_429"
    assert "earlier_attempts" not in baseline


def completed_review(rubric, judge):
    return {
        "status": "COMPLETED",
        "review": {
            "judge": judge,
            "criteria": [
                {"id": c["id"], "grade": "PASS", "quotes": ["Ask the owner."], "reason": "Test."}
                for c in rubric["criteria"]
            ],
        },
    }


def test_both_judges_review_an_answer_at_the_same_time(service):
    together = {
        arm: threading.Barrier(len(service.judges), timeout=2) for arm in ("baseline", "skill")
    }

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        def review(rubric, row, judge):
            together[row["arm"]].wait()  # breaks after 2 s unless the other judge is reviewing too
            if judge == service.judges[0]:
                time.sleep(0.2)  # the first judge finishes last; its review still comes first
            return completed_review(rubric, judge)

        service.invoke, service.review = invoke, review
        created = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[created["id"]]
        result = service.get(created["id"], "owner-a")
        assert result["status"] == "COMPLETE"
        for row in result["report"]["rows"]:
            assert row["failed_reviews"] == 0
            assert [review["judge"] for review in row["reviews"]] == list(service.judges)

    asyncio.run(exercise())


def test_the_first_answer_is_judged_while_the_second_arm_investigates(service):
    second_started, first_judged = threading.Event(), threading.Event()
    seen = {"judge saw the second arm running": [], "second arm saw a judge start": []}

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            if arm == "skill":
                second_started.set()
                waited = await asyncio.to_thread(first_judged.wait, 2)
                seen["second arm saw a judge start"].append(waited)
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        def review(rubric, row, judge):
            if row["arm"] == "baseline":
                first_judged.set()
                seen["judge saw the second arm running"].append(second_started.wait(2))
            return completed_review(rubric, judge)

        service.invoke, service.review = invoke, review
        created = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[created["id"]]
        assert service.get(created["id"], "owner-a")["status"] == "COMPLETE"
        assert seen == {
            "judge saw the second arm running": [True, True],
            "second arm saw a judge start": [True],
        }

    asyncio.run(exercise())


def test_an_interrupted_comparison_stops_its_pending_reviews(service):
    release = threading.Event()

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            if arm == "skill":
                await asyncio.Event().wait()  # the second arm never answers
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        def review(rubric, row, judge):
            release.wait(5)
            return completed_review(rubric, judge)

        service.invoke, service.review = invoke, review
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        for _ in range(200):
            rows = service.get(job["id"], "owner-a")["report"]["rows"]
            if all(row.get("session_id") for row in rows):
                break
            await asyncio.sleep(0.01)
        service.tasks[job["id"]].cancel()
        with pytest.raises(asyncio.CancelledError):
            await service.tasks[job["id"]]
        await asyncio.sleep(0.05)
        left = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        release.set()
        assert left == []
        assert service.get(job["id"], "owner-a")["status"] == "INTERRUPTED"
        assert_every_shape(service, job["id"])

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "trace_id",
    [
        None,
        "",
        "00000000000000000000000000000000",
        "1F0E2D3C4B5A69788796A5B4C3D2E1F0",
        "1-1f0e2d3c-4b5a69788796a5b4c3d2e1f0",
        "1f0e2d3c4b5a69788796a5b4c3d2e1f",
        42,
    ],
)
def test_a_missing_or_malformed_trace_id_is_recorded_as_null(service, trace_id):
    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            return {
                "trace_id": trace_id,
                "agent": "agenteats-dba-agent",
                "agent_source_revision": live.SOURCE_REVISION,
                "cluster_arn": service.cluster,
                "model_id": service.model,
                "status": "ERROR",
                "error_type": "NoLiveObservations",
                "answer": "",
                "answer_sha256": None,
                "elapsed_seconds": 1,
                "usage": {},
                "invocation": {
                    "started_at": live.now(),
                    "completed_at": live.now(),
                    "observations": [],
                },
            }

        service.invoke = invoke
        created = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[created["id"]]
        rows = service.get(created["id"], "owner-a")["report"]["rows"]
        assert [row["trace_id"] for row in rows] == [None, None]
        assert all(len(row["session_id"]) == 36 for row in rows)

    asyncio.run(exercise())


def test_rows_carry_no_session_id_until_they_are_invoked(service):
    """Package E's parser accepts an absent session_id but not null, so never write null."""

    async def exercise():
        release = asyncio.Event()

        async def invoke(scenario, arm, skill, token, session_id):
            await release.wait()
            raise TimeoutError("held")

        service.invoke = invoke
        started = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        rows = started["report"]["rows"]
        assert all(row["status"] == "NOT_RUN" for row in rows)
        assert all("session_id" not in row for row in rows)
        assert all("tools" not in row and "prompt_sha256" not in row for row in rows)
        for _ in range(200):
            running = service.get(started["id"], "owner-a")["report"]["rows"]
            if all("session_id" in row for row in running):
                break
            await asyncio.sleep(0.01)
        assert [("session_id" in row) for row in running] == [True, True]
        release.set()
        await service.tasks[started["id"]]

    asyncio.run(exercise())


def test_a_runtime_arn_that_does_not_parse_refuses_to_start(service):
    async def exercise():
        service.arn = "arn:aws:bedrock-agentcore:us-east-1:123456789012:gateway/not-a-runtime"
        with pytest.raises(HTTPException) as refused:
            await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        assert refused.value.status_code == 503
        assert service.jobs == {}

    asyncio.run(exercise())


def run_one(service, result):
    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            return result(arm)

        def review(rubric, row, judge):
            return {"status": "ERROR", "judge": judge, "error_type": "NotReviewed"}

        service.invoke, service.review = invoke, review
        created = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[created["id"]]
        return service.get(created["id"], "owner-a")["report"]["rows"]

    return asyncio.run(exercise())


def test_a_completed_answer_needs_a_successful_observation(service):
    answer = "The boundary refused every call."
    refused = [observation("error", '{"error": "restricted"}'), observation("error", "denied")]

    rows = run_one(service, lambda arm: runtime_result(service, arm, answer, refused))

    assert [row["status"] for row in rows] == ["ERROR", "ERROR"]
    assert {row["error_type"] for row in rows} == {"ValueError"}
    # The participant reads why: every call failed, so the answer is no evidence.
    assert {row["refusal"] for row in rows} == {live.NO_LIVE_EVIDENCE}


def test_a_failed_run_is_logged_on_the_host_with_the_ids_that_find_its_trace(service, caplog):
    answer = "The boundary refused every call."
    refused = [observation("error", '{"error": "restricted"}')]
    with caplog.at_level("WARNING", logger="workshop_backend.live_comparison"):
        rows = run_one(service, lambda arm: runtime_result(service, arm, answer, refused))
    lines = [record.getMessage() for record in caplog.records]
    for row in rows:
        line = next(text for text in lines if f" {row['id']} failed " in text)
        assert row["session_id"] in line
        assert row["trace_id"] in line
        assert f"ValueError: {live.NO_LIVE_EVIDENCE}" in line


def test_a_failed_review_logs_comparison_run_session_and_trace(service, caplog):
    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        def review(*args):
            raise ValueError("Review unavailable")

        service.invoke, service.review = invoke, review
        job = await service.start(request(), "owner", CLIENT, "token", "refresh")
        await service.tasks[job["id"]]
        for row in service.get(job["id"], "owner")["report"]["rows"]:
            lines = [r.getMessage() for r in caplog.records if f" {row['id']} review " in r.message]
            assert len(lines) == 2
            for line in lines:
                assert all(
                    value in line for value in (job["id"], row["session_id"], row["trace_id"])
                )
                assert "ValueError: Review unavailable" in line

    with caplog.at_level("WARNING", logger="workshop_backend.live_comparison"):
        asyncio.run(exercise())


@pytest.mark.parametrize(
    "answer",
    ["x" * (live.MAX_ANSWER_UNITS + 1), "\U0001f355" * (live.MAX_ANSWER_UNITS // 2 + 1)],
    ids=["ascii", "astral"],
)
def test_an_answer_longer_than_the_app_imports_is_not_retained(service, answer):
    """The app counts UTF-16 units; one over-long answer would make the report unimportable."""
    rows = run_one(service, lambda arm: runtime_result(service, arm, answer, [observation()]))

    assert [row["status"] for row in rows] == ["ERROR", "ERROR"]
    assert {row["error_type"] for row in rows} == {"ValueError"}
    assert all(row["answer"] == "" for row in rows)


def test_only_the_backends_own_refusals_keep_their_text():
    """Any other error keeps only its type: its text may carry what a report must not."""
    row = {"invocation": {}}
    live.record_failure(row, ValueError("secret detail from somewhere"))
    assert row["error_type"] == "ValueError" and "refusal" not in row
    live.record_failure(row, ValueError(live.INCIDENT_CHANGED))
    assert row["refusal"] == live.INCIDENT_CHANGED


def test_an_answer_at_the_limit_is_retained(service):
    answer = "\U0001f355" * (live.MAX_ANSWER_UNITS // 2)
    rows = run_one(service, lambda arm: runtime_result(service, arm, answer, [observation()]))

    assert [row["status"] for row in rows] == ["COMPLETED", "COMPLETED"]
    assert all(row["answer"] == answer for row in rows)


class Converse:
    """A judge that submits one review whose every reason is ``reason``, reporting ``usage``."""

    def __init__(self, reason, usage=None):
        self.reason = reason
        self.usage = usage or {}

    def converse(self, **_request):
        rubric = json.loads(live.rubric_text("friday"))
        review = {}
        for criterion in rubric["criteria"]:
            review |= {
                f"{criterion['id']}_grade": "PASS",
                f"{criterion['id']}_reason": self.reason,
                f"{criterion['id']}_sentences": [1],
            }
        call = {"name": live.read_reviewer().REVIEW_TOOL, "input": review}
        return {
            "output": {"message": {"content": [{"toolUse": call}]}},
            "stopReason": "tool_use",
            "usage": self.usage,
        }


@pytest.mark.parametrize(
    ("units", "status"),
    [(judging.MAX_REASON_UNITS, "COMPLETED"), (judging.MAX_REASON_UNITS + 1, "ERROR")],
)
def test_a_judges_reason_longer_than_the_app_imports_is_an_invalid_review(service, units, status):
    rubric = json.loads(live.rubric_text("friday"))
    row = {"answer": "Ask the owner.", "invocation": {"observations": []}}
    service.bedrock = Converse("r" * units)
    retained = service.review(rubric, row, service.judges[0])
    assert retained["status"] == status
    if status == "ERROR":
        assert retained["error_type"] == "InvalidReview" and "review" not in retained


class ListGradeConverse(Converse):
    """A judge that returns every grade as a list, the shape of the malformed October replies."""

    def converse(self, **request):
        response = super().converse(**request)
        review = response["output"]["message"]["content"][0]["toolUse"]["input"]
        for key in [key for key in review if key.endswith("_grade")]:
            review[key] = [review[key]]
        return response


def test_a_judges_grade_that_is_not_a_string_is_an_invalid_review(service):
    rubric = json.loads(live.rubric_text("friday"))
    row = {"answer": "Ask the owner.", "invocation": {"observations": []}}
    service.bedrock = ListGradeConverse("The owner commits.")
    retained = service.review(rubric, row, service.judges[0])
    assert retained["status"] == "ERROR"
    assert retained["error_type"] == "InvalidReview" and "review" not in retained


def test_one_successful_observation_is_enough(service):
    answer = "One read succeeded."
    mixed = [observation("error", '{"error": "restricted"}'), observation("success")]

    rows = run_one(service, lambda arm: runtime_result(service, arm, answer, mixed))

    assert [row["status"] for row in rows] == ["COMPLETED", "COMPLETED"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"tools": None},
        {"tools": "execute_read_only_db_query"},
        {"tools": [1, 2]},
        {"prompt_sha256": None},
        {"prompt_sha256": "A" * 64},
        {"prompt_sha256": "a" * 63},
    ],
)
def test_a_runtime_without_its_tool_list_or_prompt_digest_is_refused(service, overrides):
    answer = "Provenance is incomplete."

    rows = run_one(
        service, lambda arm: runtime_result(service, arm, answer, [observation()], **overrides)
    )

    assert [row["status"] for row in rows] == ["ERROR", "ERROR"]
    assert all("tools" not in row and "prompt_sha256" not in row for row in rows)


def assert_session_matches_invocation(report):
    """Every row has session_id exactly when it has an invocation record, and they agree.

    Package E requires invocation.session_id on every invoked row and accepts an absent,
    never a null, row session_id, so any other shape makes it refuse the whole report.
    """
    for row in report["rows"]:
        assert ("invocation" in row) == ("session_id" in row), row["id"]
        if "invocation" in row:
            assert isinstance(row["session_id"], str) and len(row["session_id"]) == 36
            assert row["invocation"].get("session_id") == row["session_id"], row["id"]


def assert_every_shape(service, run_id):
    assert_session_matches_invocation(service.get(run_id, "owner-a")["report"])
    saved = json.loads((service.directory / f"{run_id}.json").read_text())
    assert_session_matches_invocation(saved["report"])


# (answer, observations, response overrides) for each way the backend refuses a response.
REJECTED = {
    "no-successful-observation": ("Refused calls only.", [observation("error")], {}),
    "empty-answer": ("   ", [observation()], {}),
    "digest-mismatch": ("An answer.", [observation()], {"answer_sha256": "0" * 64}),
    "provenance-mismatch": ("An answer.", [observation()], {"model_id": "another-model"}),
    "no-tool-list": ("An answer.", [observation()], {"tools": None}),
}


@pytest.mark.parametrize("case", sorted(REJECTED))
def test_a_rejected_answer_keeps_the_session_on_its_invocation_record(service, case):
    answer, observations, overrides = REJECTED[case]

    rows = run_one(
        service, lambda arm: runtime_result(service, arm, answer, observations, **overrides)
    )

    # The backend's own check rejected it, not a failure of the fake Runtime, and says so in
    # its own fixed words.
    assert [(row["status"], row["error_type"]) for row in rows] == [("ERROR", "ValueError")] * 2
    assert all(row["refusal"] in live.FIXED_REFUSALS for row in rows)
    for row in rows:
        assert row["invocation"]["session_id"] == row["session_id"]
    assert_session_matches_invocation({"rows": rows})


def test_started_running_completed_and_rejected_reports_pair_sessions(service):
    async def exercise():
        started, held = asyncio.Event(), asyncio.Event()
        calls = []

        async def invoke(scenario, arm, skill, token, session_id):
            calls.append(arm)
            if len(calls) == 1:
                started.set()
                await held.wait()
                return runtime_result(service, arm, "Checked.", [observation()])
            return runtime_result(service, arm, "", [observation("error")])

        def review(rubric, row, judge):
            return {"status": "ERROR", "judge": judge, "error_type": "NotReviewed"}

        service.invoke, service.review = invoke, review
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        assert_session_matches_invocation(job["report"])  # started
        await started.wait()
        assert_every_shape(service, job["id"])  # running
        held.set()
        await service.tasks[job["id"]]
        rows = service.get(job["id"], "owner-a")["report"]["rows"]
        assert [row["status"] for row in rows] == ["COMPLETED", "ERROR"]
        assert_every_shape(service, job["id"])  # completed and rejected

    asyncio.run(exercise())


def test_an_interrupted_report_pairs_sessions(service):
    async def exercise():
        async def never(scenario, arm, skill, token, session_id):
            await asyncio.Event().wait()

        service.invoke = never
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await asyncio.sleep(0)
        service.tasks[job["id"]].cancel()
        with pytest.raises(asyncio.CancelledError):
            await service.tasks[job["id"]]
        assert service.get(job["id"], "owner-a")["status"] == "INTERRUPTED"
        assert_every_shape(service, job["id"])  # one row mid-attempt, one never started

    asyncio.run(exercise())


def test_a_report_of_failed_attempts_pairs_sessions(service):
    async def exercise():
        async def denied(scenario, arm, skill, token, session_id):
            raise RuntimeError("AccessDeniedException_403")

        service.invoke = denied
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[job["id"]]
        rows = service.get(job["id"], "owner-a")["report"]["rows"]
        assert {row["error_type"] for row in rows} == {"AccessDeniedException_403"}
        assert_every_shape(service, job["id"])

    asyncio.run(exercise())


def test_a_failed_job_pairs_sessions(service, monkeypatch):
    async def exercise():
        async def completes(scenario, arm, skill, token, session_id):
            return runtime_result(service, arm, "Checked.", [observation()])

        def broken():
            raise RuntimeError("reviewer unavailable")

        def review(rubric, row, judge):
            return {"status": "COMPLETED", "review": {"judge": judge, "criteria": []}}

        monkeypatch.setattr(live, "read_reviewer", broken)
        service.invoke, service.review = completes, review
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[job["id"]]
        assert service.get(job["id"], "owner-a")["status"] == "ERROR"
        assert_every_shape(service, job["id"])

    asyncio.run(exercise())


def test_sunday_compares_against_the_compound_live_case():
    from workshop_backend.live_comparison import CASES, PACK

    assert CASES["superbowl"] == "superbowl-compound"
    case = json.loads((PACK / "cases" / f"{CASES['superbowl']}.json").read_text())
    assert (case["scenario"], case["evidence_kind"]) == ("superbowl", "live_lane_prompt")


@pytest.mark.parametrize(
    ("scenario", "rubric"),
    [
        ("midweek", "midweek-live-rubric.json"),
        ("friday", "friday-live-rubric.json"),
        ("superbowl", "superbowl-compound-rubric.json"),
    ],
)
def test_each_live_case_is_graded_and_reported_against_its_own_rubric(service, scenario, rubric):
    expected = (live.PACK / rubric).read_text()

    async def exercise():
        graded = []

        async def invoke(scenario, arm, skill, token, session_id):
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        def review(rubric, row, judge):
            graded.append(rubric)
            return {"status": "ERROR", "error": "not graded in this test"}

        service.invoke, service.review = invoke, review
        created = await service.start(
            request(scenario), "owner-a", CLIENT, "token", "refresh-token"
        )
        await service.tasks[created["id"]]
        report = service.get(created["id"], "owner-a")["report"]
        assert report["rubric_sha256"] == live.digest(expected)
        assert graded and all(item == json.loads(expected) for item in graded)

    asyncio.run(exercise())


def test_sunday_grades_live_answers_with_its_lab_rubric():
    manifest = json.loads((live.ROOT / "labs/03-super-bowl-sunday/lab.json").read_text())
    rubric = live.rubric_text("superbowl")
    assert live.digest(rubric) == manifest["rubric"]["sha256"]
    assert manifest["rubric"]["path"] == "workshop/skill-study/superbowl-compound-rubric.json"


BUILT, OTHER = "a" * 40, "b" * 40


def compare_revisions(service, monkeypatch, backend, runtime):
    """Run one pair with the backend and the Runtime reporting the given source revisions."""
    if backend is None:
        monkeypatch.delenv("WORKSHOP_SOURCE_REVISION", raising=False)
    else:
        monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", backend)
    reviewed = []

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            extra = {} if runtime is None else {"source_revision": runtime}
            return runtime_result(service, arm, "Ask the owner.", [observation()], **extra)

        def review(rubric, row, judge):
            reviewed.append(row["arm"])
            return {"status": "ERROR", "judge": judge, "error_type": "NotReviewed"}

        service.invoke, service.review = invoke, review
        created = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[created["id"]]
        return service.get(created["id"], "owner-a")["report"]

    return asyncio.run(exercise()), reviewed


def test_an_arm_answered_by_a_runtime_from_another_revision_is_refused(service, monkeypatch):
    report, reviewed = compare_revisions(service, monkeypatch, BUILT, OTHER)

    assert reviewed == []
    for row in report["rows"]:
        assert (row["status"], row["error_type"]) == ("ERROR", "StaleRuntime")
        assert row["source_revision"] == {"runtime": OTHER, "backend": BUILT, "status": "MISMATCH"}
        assert OTHER in row["refusal"] and BUILT in row["refusal"]
        assert "Redeploy the Runtime" in row["refusal"]
        assert row["answer"] == "" and row["invocation"]["session_id"] == row["session_id"]
    assert report["live"]["source_revision"] == BUILT
    assert (report["live"]["revision_check"], report["live"]["verified"]) == ("MISMATCH", False)


def test_arms_answered_by_a_runtime_from_the_backends_revision_are_live_verified(
    service, monkeypatch
):
    report, reviewed = compare_revisions(service, monkeypatch, BUILT, BUILT)

    assert sorted(reviewed) == ["baseline", "baseline", "skill", "skill"]
    for row in report["rows"]:
        assert row["status"] == "COMPLETED"
        assert row["source_revision"] == {"runtime": BUILT, "backend": BUILT, "status": "MATCH"}
    assert (report["live"]["revision_check"], report["live"]["verified"]) == ("MATCH", True)


@pytest.mark.parametrize(
    ("backend", "runtime", "expected"),
    [
        (BUILT, None, {"runtime": "UNKNOWN", "backend": BUILT, "status": "UNKNOWN"}),
        (BUILT, "main", {"runtime": "UNKNOWN", "backend": BUILT, "status": "UNKNOWN"}),
        (None, BUILT, {"runtime": BUILT, "backend": "UNKNOWN", "status": "UNKNOWN"}),
    ],
    ids=["runtime-unknown", "runtime-malformed", "backend-unknown"],
)
def test_an_unknown_revision_completes_but_is_never_live_verified(
    service, monkeypatch, backend, runtime, expected
):
    report, reviewed = compare_revisions(service, monkeypatch, backend, runtime)

    assert len(reviewed) == 4
    assert [row["status"] for row in report["rows"]] == ["COMPLETED", "COMPLETED"]
    assert all(row["source_revision"] == expected for row in report["rows"])
    assert (report["live"]["revision_check"], report["live"]["verified"]) == ("UNKNOWN", False)


def test_a_comparison_is_not_live_verified_before_any_arm_answers(service, monkeypatch):
    monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", BUILT)

    async def exercise():
        release = asyncio.Event()

        async def invoke(scenario, arm, skill, token, session_id):
            await release.wait()
            raise TimeoutError("held")

        service.invoke = invoke
        started = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        live = started["report"]["live"]
        assert (live["source_revision"], live["revision_check"], live["verified"]) == (
            BUILT,
            "UNKNOWN",
            False,
        )
        release.set()
        await service.tasks[started["id"]]

    asyncio.run(exercise())


class FakeClient:
    def __init__(self, runtime):
        self.runtime = runtime

    def get_agent_runtime(self, agentRuntimeId):
        assert agentRuntimeId == "test_runtime-123"
        return self.runtime


def ready_runtime(**changes):
    runtime = {
        "status": "READY",
        "authorizerConfiguration": {
            "customJWTAuthorizer": {
                "discoveryUrl": "https://issuer.example/.well-known/openid-configuration",
                "allowedClients": ["client-1"],
            }
        },
        "agentRuntimeVersion": "7",
        "agentRuntimeArtifact": {"containerConfiguration": {"containerUri": "image:tag"}},
    }
    runtime.update(changes)
    return runtime


class FakeSession:
    """boto3.Session for the configured region; ``state`` holds what AWS answers."""

    state: dict = {}

    def __init__(self, region_name):
        assert region_name == "us-east-1"

    def client(self, name, config):
        return FakeClient(self.state["runtime"]) if name == "bedrock-agentcore-control" else name


class FakeDiscovery:
    """httpx.AsyncClient answering the issuer's OpenID discovery from ``state``."""

    state: dict = {}

    def __init__(self, **options):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url):
        assert url == "https://issuer.example/.well-known/openid-configuration"
        endpoint = self.state["token_endpoint"]
        return SimpleNamespace(
            raise_for_status=lambda: None, json=lambda: {"token_endpoint": endpoint}
        )


@pytest.fixture
def configured(monkeypatch, tmp_path):
    """A service with a complete configuration and stand-ins for AWS and the issuer."""
    import boto3

    monkeypatch.setenv(
        "WORKSHOP_AGENTCORE_RUNTIME_ARN",
        "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/test_runtime-123",
    )
    monkeypatch.setenv("AURORA_CLUSTER_ARN", "arn:aws:rds:us-east-1:123456789012:cluster:test")
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("COGNITO_ISSUER", "https://issuer.example")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "client-1")
    monkeypatch.setenv("COGNITO_CLIENT_SECRET", "secret")
    state = {"runtime": ready_runtime(), "token_endpoint": "https://issuer.example/token"}
    monkeypatch.setattr(FakeSession, "state", state)
    monkeypatch.setattr(FakeDiscovery, "state", state)
    monkeypatch.setattr(boto3, "Session", FakeSession)
    monkeypatch.setattr(live.httpx, "AsyncClient", FakeDiscovery)
    return state


def test_initialize_does_nothing_without_a_runtime(monkeypatch, tmp_path):
    monkeypatch.delenv("WORKSHOP_AGENTCORE_RUNTIME_ARN", raising=False)
    service = live.LiveComparisons()
    asyncio.run(service.initialize())
    assert service.ready is False and service.bedrock is None


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AURORA_CLUSTER_ARN", "arn:aws:rds:us-east-1:999999999999:cluster:test"),
        ("COGNITO_CLIENT_SECRET", ""),
        ("WORKSHOP_AGENTCORE_RUNTIME_ARN", "arn:aws:bedrock-agentcore:us-east-1:1:gateway/x"),
    ],
)
def test_initialize_refuses_an_incomplete_configuration(configured, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    service = live.LiveComparisons()
    with pytest.raises(ValueError, match="same-account Aurora runtime"):
        asyncio.run(service.initialize())
    assert service.ready is False


@pytest.mark.parametrize(
    "runtime",
    [
        ready_runtime(status="UPDATING"),
        ready_runtime(authorizerConfiguration={}),
        ready_runtime(
            authorizerConfiguration={
                "customJWTAuthorizer": {
                    "discoveryUrl": "https://issuer.example/.well-known/openid-configuration",
                    "allowedClients": ["client-1", "client-2"],
                }
            }
        ),
    ],
)
def test_initialize_refuses_a_runtime_that_is_not_ready_behind_this_issuer(configured, runtime):
    configured["runtime"] = runtime
    service = live.LiveComparisons()
    with pytest.raises(ValueError, match="not READY"):
        asyncio.run(service.initialize())
    assert service.ready is False and service.bedrock is None


def test_initialize_refuses_a_token_endpoint_without_https(configured):
    configured["token_endpoint"] = "http://issuer.example/token"
    service = live.LiveComparisons()
    with pytest.raises(ValueError, match="HTTPS"):
        asyncio.run(service.initialize())
    assert service.ready is False
    assert service.token_endpoint == "http://issuer.example/token"


def test_initialize_reloads_retained_jobs_and_interrupts_running_ones(configured, tmp_path):
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    running, done, misnamed = str(uuid4()), str(uuid4()), str(uuid4())
    (jobs / f"{running}.json").write_text(json.dumps({"id": running, "status": "RUNNING"}))
    (jobs / f"{done}.json").write_text(json.dumps({"id": done, "status": "COMPLETE"}))
    (jobs / f"{uuid4()}.json").write_text(json.dumps({"id": misnamed, "status": "COMPLETE"}))
    (jobs / f"{uuid4()}.json").write_text("not json")
    (jobs / f"{uuid4()}.json").write_text(json.dumps({"status": "COMPLETE"}))
    service = live.LiveComparisons()
    asyncio.run(service.initialize())
    assert service.ready is True
    assert (service.runtime_version, service.image_uri) == ("7", "image:tag")
    assert service.bedrock == "bedrock-runtime"
    assert service.token_endpoint == "https://issuer.example/token"
    assert set(service.jobs) == {running, done}
    assert service.jobs[running]["status"] == "INTERRUPTED"
    assert json.loads((jobs / f"{running}.json").read_text())["status"] == "INTERRUPTED"
    assert service.jobs[done]["status"] == "COMPLETE"


def test_a_reloaded_running_job_recounts_the_attempts_it_was_running(configured, tmp_path):
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    running, older = str(uuid4()), str(uuid4())
    rows = [
        {"id": "pair-1-baseline", "status": "COMPLETED", "invocation": {}, "usage": AGENT_USAGE},
        {"id": "pair-1-skill", "status": "ERROR", "invocation": {}, "usage": {}},
        {"id": "pair-2-skill", "status": "ERROR", "invocation": {}, "usage": {}},
        {"id": "pair-2-baseline", "status": "NOT_RUN", "usage": {}},
    ]
    stale = live.usage_summary(rows[:1], {})
    reviews = {"pair-1-baseline": [{"status": "COMPLETED", "usage": JUDGE_USAGE}]}
    report = {"rows": rows, "usage_summary": stale}
    job = {"id": running, "status": "RUNNING", "raw_reviews": reviews, "report": report}
    (jobs / f"{running}.json").write_text(json.dumps(job))
    old = {"id": older, "status": "RUNNING", "raw_reviews": {}, "report": {"rows": rows}}
    (jobs / f"{older}.json").write_text(json.dumps(old))

    service = live.LiveComparisons()
    asyncio.run(service.initialize())

    summary = service.jobs[running]["report"]["usage_summary"]
    assert service.jobs[running]["status"] == "INTERRUPTED"
    # The two attempts the restart abandoned mid-investigation: their usage is unknown, and no
    # stop could be requested without the participant's token.
    assert summary["agent"] == usage_totals(AGENT_USAGE, 1, 3, 2, unknown=2)
    abandoned = service.jobs[running]["report"]["rows"][1:3]
    assert [(row["error_type"], row["session_stop"]) for row in abandoned] == [
        ("Cancelled", "NOT_REQUESTED")
    ] * 2
    assert summary["judges"] == usage_totals(JUDGE_USAGE, 1, 1, 0)
    saved = json.loads((jobs / f"{running}.json").read_text())
    assert saved["report"]["usage_summary"] == summary
    # A report from before usage_summary existed gains none on reload.
    assert "usage_summary" not in service.jobs[older]["report"]


def refused_start(service, payload=None, **overrides):
    arguments = {
        "owner": "owner-a",
        "client_id": CLIENT,
        "token": "token",
        "refresh_token": "refresh-token",
    } | overrides

    async def exercise():
        with pytest.raises(HTTPException) as refused:
            await service.start(payload or request(), **arguments)
        return refused.value

    return asyncio.run(exercise())


@pytest.mark.parametrize("refresh_token", ["", "r" * 16001])
def test_start_needs_server_held_refresh_credentials(service, refresh_token):
    assert refused_start(service, refresh_token=refresh_token).status_code == 401
    assert service.jobs == {}


def test_start_refuses_a_rejected_access_token(service, monkeypatch):
    def reject(*_args):
        raise ValueError("expired")

    monkeypatch.setattr(live, "access_subject", reject)
    refusal = refused_start(service)
    assert (refusal.status_code, refusal.detail) == (401, "Cognito access token rejected")


def test_start_refuses_a_blank_skill_and_full_storage(service):
    blank = live.ComparisonRequest(request_id=uuid4(), scenario="friday", skill="  \n ", pairs=1)
    assert refused_start(service, blank).status_code == 422
    service.jobs = {str(index): {"owner": "someone"} for index in range(500)}
    refusal = refused_start(service)
    assert refusal.status_code == 429 and "storage is full" in refusal.detail


def test_a_start_that_fails_before_running_gives_its_admission_back(service, monkeypatch):
    def unreadable(scenario):
        raise OSError("rubric unavailable")

    async def exercise():
        with monkeypatch.context() as patched:
            patched.setattr(live, "rubric_text", unreadable)
            with pytest.raises(OSError):
                await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        service.invoke, service.review = answered(service), passing_review
        return await finish(service, request())

    assert asyncio.run(exercise())["status"] == "COMPLETE"


def test_start_refuses_while_the_participant_already_runs_one(service, monkeypatch):
    monkeypatch.setattr(
        service.limiter, "acquire", lambda owner: (_ for _ in ()).throw(live.RequestLimited("busy"))
    )
    refusal = refused_start(service)
    assert refusal.status_code == 429 and "already active" in refusal.detail
    assert service.jobs == {}


def test_start_names_the_agents_run_from_fast_track_when_that_run_holds_the_slot(
    service, monkeypatch
):
    monkeypatch.setattr(
        service.limiter, "acquire", lambda owner: (_ for _ in ()).throw(live.RequestLimited("busy"))
    )
    started = "2026-11-26T12:00:00+00:00"
    held = {
        "id": "00000000-0000-4000-8000-0000000000aa",
        "owner": "owner-a",
        "status": "RUNNING",
        "report": {"mode": "fast_track", "scenario": "friday", "live": {"started_at": started}},
    }
    service.jobs[held["id"]] = held
    assert service.running_fast_track("owner-a", "friday") == held["id"]
    assert service.running_fast_track("owner-a", "superbowl") is None
    assert service.running_fast_track("owner-b", None) is None
    refusal = refused_start(service)
    assert refusal.status_code == 429
    assert refusal.detail == live.FAST_TRACK_RUN_ACTIVE
    assert "comparison" not in refusal.detail
    service.jobs[held["id"]] = {**held, "status": "COMPLETE"}
    assert "already active" in refused_start(service).detail


def hold_command_lock(service, lab, text):
    """Hold the lab's command lock as a running terminal command does, and name the command."""
    path = service.participant / live.LANE_LAB_FOLDER[lab] / "live" / ".command.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a")
    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    handle.truncate(0)
    handle.write(text)
    handle.flush()
    return handle


def test_start_refuses_a_stop_accepted_before_the_subprocess_takes_the_lock(service):
    service.pending_command = lambda lab: "live-stop" if lab == "friday" else None
    refusal = refused_start(service)
    assert refusal.status_code == 409 and "live-stop" in refusal.detail
    assert not service.jobs


def test_start_refuses_while_a_command_holds_the_labs_command_lock(service):
    holder = hold_command_lock(service, "friday", "live friday finish")
    try:
        refusal = refused_start(service)
    finally:
        holder.close()
    assert refusal.status_code == 409
    assert refusal.detail == (
        "Your command live friday finish is still running. Wait for it to finish, "
        "then run the live comparison again."
    )
    assert service.jobs == {}
    assert service.limiter.acquire("owner-a") is None  # the refusal took no admission


def test_start_names_no_command_when_the_lock_holder_left_none(service):
    holder = hold_command_lock(service, "friday", "")
    try:
        refusal = refused_start(service)
    finally:
        holder.close()
    assert refusal.status_code == 409
    assert refusal.detail == (
        "Another command is still running. Wait for it to finish, "
        "then run the live comparison again."
    )


def test_start_ignores_text_in_the_lock_file_that_is_not_a_command(service):
    holder = hold_command_lock(service, "friday", "<script>alert(1)</script>\n" + "x" * 500)
    try:
        refusal = refused_start(service)
    finally:
        holder.close()
    assert "<script>" not in refusal.detail and "Another command is still running" in refusal.detail


def test_start_ignores_a_lock_file_nobody_holds(service):
    holder = hold_command_lock(service, "friday", "live friday finish")
    holder.close()
    service.invoke, service.review = answered(service), passing_review
    assert asyncio.run(finish(service, request()))["status"] == "COMPLETE"


# --- Pair counts, scheduling, the lane run, usage and tokens (plan contracts R and B) --------

PAIR_SETTING = "WORKSHOP_COMPARISON_PAIR_CONCURRENCY"
JUDGE_SETTING = "WORKSHOP_COMPARISON_JUDGE_CONCURRENCY"
OTHER_ARM = {"baseline": "skill", "skill": "baseline"}
RUN = "friday-20260927T112241Z-0bdff787"
AGENT_USAGE = {
    "inputTokens": 10,
    "outputTokens": 5,
    "totalTokens": 15,
    "cacheReadInputTokens": 7,
    "cacheWriteInputTokens": 3,
}
JUDGE_USAGE = {
    "inputTokens": 100,
    "outputTokens": 50,
    "totalTokens": 150,
    "cacheReadInputTokens": 20,
    "cacheWriteInputTokens": 10,
}


def paired(pairs, scenario="friday"):
    return live.ComparisonRequest(
        request_id=uuid4(), scenario=scenario, skill="# Operating skill", pairs=pairs
    )


def row_for(service, session_id):
    """The job and row the backend sent this Runtime session."""
    for job in service.jobs.values():
        for row in job.get("report", {}).get("rows", []):
            if row.get("session_id") == session_id:
                return job, row
    raise AssertionError(f"No row was sent session {session_id}")


def answered(service):
    """A Runtime that answers every arm at once with one live observation."""

    async def invoke(scenario, arm, skill, token, session_id, metrics_since=None):
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    return invoke


def passing_review(rubric, row, judge):
    return completed_review(rubric, judge)


CREDENTIALS = ("token", "refresh-token")


async def finish(service, payload, owner="owner-a", credentials=CREDENTIALS):
    created = await service.start(payload, owner, CLIENT, *credentials)
    await service.tasks[created["id"]]
    return service.get(created["id"], owner)


async def wait_until(condition):
    """Poll ``condition`` for up to five seconds."""
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0.01)


def usage_totals(usage, times, calls, failed, unknown=0):
    keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheWriteInputTokens")
    counts = {"calls": calls, "failed_calls": failed, "unknown_calls": unknown}
    return {key: usage[key] * times for key in keys} | counts


def access_token(subject, lifetime):
    """An access-token-shaped JWT for ``subject`` that expires ``lifetime`` seconds from now."""
    claims = {"sub": subject, "exp": int(time.time()) + lifetime}
    return jwt.encode(claims, "test-signing-key-of-thirty-two-bytes", algorithm="HS256")


def token_subject(token):
    return jwt.decode(token, options={"verify_signature": False})["sub"]


@pytest.mark.parametrize("pairs", [1, 3, 5])
def test_a_comparison_runs_one_three_or_five_pairs(service, pairs):
    service.invoke, service.review = answered(service), passing_review

    result = asyncio.run(finish(service, paired(pairs)))

    report = result["report"]
    assert result["status"] == "COMPLETE"
    assert report["comparison_id"] == result["id"]
    saved = json.loads((service.directory / f"{result['id']}.json").read_text())
    assert saved["report"]["comparison_id"] == result["id"]
    assert report["pairs"] == pairs and len(report["rows"]) == 2 * pairs
    assert {row["status"] for row in report["rows"]} == {"COMPLETED"}
    assert len({row["session_id"] for row in report["rows"]}) == 2 * pairs


@pytest.mark.parametrize("pairs", [0, 2, 4, 6])
def test_a_comparison_refuses_any_other_pair_count(pairs):
    with pytest.raises(ValidationError):
        paired(pairs)


def test_one_pair_stays_the_default():
    payload = live.ComparisonRequest(request_id=uuid4(), scenario="friday", skill="# Skill")
    assert payload.pairs == 1


def test_concurrency_defaults_to_one_pair_and_two_judge_calls(monkeypatch, tmp_path):
    monkeypatch.delenv(PAIR_SETTING, raising=False)
    monkeypatch.delenv(JUDGE_SETTING, raising=False)
    service = build_service(monkeypatch, tmp_path)
    assert (service.pair_concurrency, service.judge_concurrency) == (1, 2)


@pytest.mark.parametrize(
    "setting",
    [
        (PAIR_SETTING, "1", "pair_concurrency", 1),
        (PAIR_SETTING, "5", "pair_concurrency", 5),
        (JUDGE_SETTING, "1", "judge_concurrency", 1),
        (JUDGE_SETTING, "8", "judge_concurrency", 8),
    ],
    ids=["pairs-1", "pairs-5", "judges-1", "judges-8"],
)
def test_concurrency_settings_accept_their_whole_range(monkeypatch, tmp_path, setting):
    name, value, attribute, expected = setting
    monkeypatch.setenv(name, value)
    assert getattr(build_service(monkeypatch, tmp_path), attribute) == expected


@pytest.mark.parametrize("value", ["0", "6", "-1", "two", "1.5", "", " 2", "+3", "\u0663"])
def test_an_invalid_pair_concurrency_refuses_to_start(monkeypatch, value):
    monkeypatch.setenv(PAIR_SETTING, value)
    with pytest.raises(ValueError, match=f"{PAIR_SETTING} must be a whole number from 1 to 5"):
        live.LiveComparisons()


@pytest.mark.parametrize("value", ["0", "9", "x", ""])
def test_an_invalid_judge_concurrency_refuses_to_start(monkeypatch, value):
    monkeypatch.setenv(JUDGE_SETTING, value)
    with pytest.raises(ValueError, match=f"{JUDGE_SETTING} must be a whole number from 1 to 8"):
        live.LiveComparisons()


def test_the_backend_refuses_to_start_with_an_invalid_concurrency(monkeypatch):
    from fastapi.testclient import TestClient
    from workshop_backend.app import create_app

    monkeypatch.delenv("WORKSHOP_AGENTCORE_RUNTIME_ARN", raising=False)
    monkeypatch.setenv(PAIR_SETTING, "9")
    app = create_app(local_bind_host="127.0.0.1")
    with pytest.raises(ValueError, match=PAIR_SETTING), TestClient(app):
        pass


@pytest.mark.parametrize(
    ("setting", "pairs", "expected"),
    [(1, 5, 1), (2, 5, 2), (5, 1, 1), (5, 3, 3), (5, 5, 5)],
)
def test_at_most_the_configured_pairs_run_at_once_and_a_pairs_arms_overlap(
    monkeypatch, tmp_path, setting, pairs, expected
):
    monkeypatch.setenv(PAIR_SETTING, str(setting))
    service = build_service(monkeypatch, tmp_path)
    investigating = Counter()
    peak = {"pairs at once": 0, "arms of one pair at once": 0}

    async def invoke(scenario, arm, skill, token, session_id):
        _, row = row_for(service, session_id)
        investigating[row["pair"]] += 1
        peak["pairs at once"] = max(peak["pairs at once"], sum(map(bool, investigating.values())))
        peak["arms of one pair at once"] = max(
            peak["arms of one pair at once"], investigating[row["pair"]]
        )
        try:
            for _ in range(5):
                await asyncio.sleep(0.005)  # every pair allowed to start does so meanwhile
        finally:
            investigating[row["pair"]] -= 1
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    service.invoke, service.review = invoke, passing_review
    result = asyncio.run(finish(service, paired(pairs)))

    assert result["status"] == "COMPLETE"
    assert result["report"]["live"]["pair_concurrency"] == expected
    assert peak == {"pairs at once": expected, "arms of one pair at once": 2}
    assert len({row["session_id"] for row in result["report"]["rows"]}) == 2 * pairs


@pytest.mark.parametrize(
    ("setting", "running", "phase"),
    [
        (1, 2, "R1: the agent is investigating with and without your skill."),
        (
            3,
            6,
            "3 pairs are running at once: R1 investigating with and without skill, "
            "R2 investigating with and without skill, R3 investigating with and without skill.",
        ),
    ],
)
def test_the_phase_names_every_pair_that_is_investigating(
    monkeypatch, tmp_path, setting, running, phase
):
    monkeypatch.setenv(PAIR_SETTING, str(setting))
    service = build_service(monkeypatch, tmp_path)

    async def exercise():
        held, sent = asyncio.Event(), []

        async def invoke(scenario, arm, skill, token, session_id):
            sent.append(session_id)
            await held.wait()
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        service.invoke, service.review = invoke, passing_review
        created = await service.start(paired(3), "owner-a", CLIENT, "token", "refresh-token")
        for _ in range(200):
            if len(sent) == running:
                break
            await asyncio.sleep(0.01)
        shown = service.get(created["id"], "owner-a")["phase"]
        saved = json.loads((service.directory / f"{created['id']}.json").read_text())["phase"]
        held.set()
        await service.tasks[created["id"]]
        return shown, saved, service.get(created["id"], "owner-a")

    shown, saved, result = asyncio.run(exercise())
    assert shown == saved == phase
    assert result["phase"].startswith("Comparison finished.")


def seed_earlier(service, earlier, scenario="friday"):
    """Retained comparisons of the participant and, not counting, of others and other labs."""
    for index in range(earlier):
        service.jobs[f"earlier-{index}"] = {"owner": "owner-a", "report": {"scenario": scenario}}
    service.jobs["other-lab"] = {"owner": "owner-a", "report": {"scenario": "midweek"}}
    service.jobs["other-owner"] = {"owner": "owner-b", "report": {"scenario": scenario}}
    service.jobs["no-report"] = {"owner": "owner-a"}


def run_in_order(service, pairs):
    """Run one comparison and return it with the (pair, arm) order the Runtime was asked in."""
    asked = []

    async def invoke(scenario, arm, skill, token, session_id):
        asked.append((row_for(service, session_id)[1]["pair"], arm))
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    service.invoke, service.review = invoke, passing_review
    result = asyncio.run(finish(service, paired(pairs)))
    assert [row["failed_reviews"] for row in result["report"]["rows"]] == [0] * 2 * pairs
    return result, asked


@pytest.mark.parametrize(
    ("earlier", "first"), [(0, "baseline"), (1, "skill"), (2, "baseline"), (3, "skill")]
)
def test_the_first_arm_alternates_with_the_participants_earlier_comparisons_of_the_lab(
    service, earlier, first
):
    seed_earlier(service, earlier)

    result, asked = run_in_order(service, 5)

    report = result["report"]
    assert report["live"]["first_arm"] == first
    expected = [
        (pair, arm)
        for pair in range(1, 6)
        for arm in ((first, OTHER_ARM[first]) if pair % 2 else (OTHER_ARM[first], first))
    ]
    assert asked == expected
    orders = {(row["pair"], row["arm"]): row["order"] for row in report["rows"]}
    for pair in range(1, 6):
        leading = first if pair % 2 else OTHER_ARM[first]
        assert (orders[pair, leading], orders[pair, OTHER_ARM[leading]]) == (1, 2)


def test_failed_and_interrupted_comparisons_count_and_a_retry_keeps_its_first_arm(service):
    for index, status in enumerate(("ERROR", "INTERRUPTED", "COMPLETE")):
        service.jobs[f"earlier-{index}"] = {
            "owner": "owner-a",
            "status": status,
            "report": {"scenario": "friday"},
        }
    payload = paired(1)

    async def exercise():
        service.invoke, service.review = answered(service), passing_review
        first = await service.start(payload, "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[first["id"]]
        # Another comparison is retained before the participant's browser retries the request.
        service.jobs["later"] = {
            "owner": "owner-a",
            "status": "ERROR",
            "report": {"scenario": "friday"},
        }
        again = await service.start(payload, "owner-a", CLIENT, "token", "refresh-token")
        return first, again

    first, again = asyncio.run(exercise())
    # Three earlier comparisons, whatever their outcome: this one starts with the skill.
    assert first["report"]["live"]["first_arm"] == "skill"
    assert again["id"] == first["id"]
    assert again["report"]["live"]["first_arm"] == "skill"


def test_successive_comparisons_reverse_the_three_two_split_of_five_pairs(service):
    starts = []
    for _ in range(2):
        result, _ = run_in_order(service, 5)
        rows = result["report"]["rows"]
        starts.append(Counter(row["arm"] for row in rows if row["order"] == 1))

    assert starts == [Counter(baseline=3, skill=2), Counter(skill=3, baseline=2)]


def test_every_row_records_its_position_within_its_pair(service):
    result, _ = run_in_order(service, 3)

    rows = result["report"]["rows"]
    assert [(row["id"], row["order"]) for row in rows] == [
        ("pair-1-baseline", 1),
        ("pair-1-skill", 2),
        ("pair-2-baseline", 2),
        ("pair-2-skill", 1),
        ("pair-3-baseline", 1),
        ("pair-3-skill", 2),
    ]


def write_pointer(service, lab, content):
    folder = service.participant / live.LANE_LAB_FOLDER[lab] / "live"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "current.txt").write_bytes(
        content if isinstance(content, bytes) else content.encode()
    )


def live_state(run=RUN, age=60, **changes):
    """The ``state.json`` the lane writes for ``run``, started ``age`` seconds ago."""
    started = datetime.now(UTC) - timedelta(seconds=age)
    worker = {"pid": 4242, "birth": "1", "identity": "worker-checkout.properties"}
    state = {
        "run_id": run,
        "account": "123456789012",
        "region": "us-east-1",
        "source_revision": "a" * 40,
        "probes": [],
        "started_at": started.isoformat(),
        "pids": {"checkout": worker},
    }
    return state | changes


def write_run(workspace, content, lab="friday", run=RUN):
    """Point ``lab``'s lane at ``run`` and write that run's ``state.json`` as ``content``."""
    folder = workspace / live.LANE_LAB_FOLDER[lab] / "live"
    (folder / run).mkdir(parents=True, exist_ok=True)
    (folder / "current.txt").write_text(f"{run}\n")
    data = content if isinstance(content, bytes) else json.dumps(content).encode()
    (folder / run / "state.json").write_bytes(data)


def test_a_run_whose_workers_died_with_the_host_is_not_live(service, fake_proc):
    """After a host restart ``state.json`` still names the workers; none runs."""
    write_run(service.participant, live_state())
    assert live.lane_run_id(service.participant, "friday") is None
    assert live.lane_run_window(service.participant, "friday")[0] is None


def test_a_run_with_a_running_worker_is_live(service, fake_proc):
    write_run(service.participant, live_state())
    fake_proc.process(4242, ("java", "worker-checkout.properties"), birth="1")
    assert live.lane_run_id(service.participant, "friday") == RUN


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (f"{RUN}\n", RUN),
        (None, None),
        ("friday-2026-09-27", None),
        ("friday-20260927T112241Z-0BDFF787", None),
        (f"{RUN}-extra", None),
        (f"{RUN}\n{RUN}\n", None),
        ("midweek-20260927T112241Z-0bdff787\n", None),
        ("friday-2026092\u0663T112241Z-0bdff787", None),
        (b"\xff\xfe\x00", None),
        (RUN + " " * 64, None),
    ],
    ids=[
        "valid",
        "missing",
        "malformed",
        "uppercase",
        "suffixed",
        "two-lines",
        "other-lab",
        "non-ascii-digit",
        "not-text",
        "oversized",
    ],
)
def test_the_report_names_the_participants_live_run_only_when_it_is_this_labs(
    service, content, expected
):
    write_run(service.participant, live_state())
    (service.participant / "02-friday-frenzy" / "live" / "current.txt").unlink()
    if content is not None:
        write_pointer(service, "friday", content)
    service.invoke, service.review = answered(service), passing_review

    result = asyncio.run(finish(service, paired(1)))

    assert result["status"] == "COMPLETE"
    assert result["report"]["live"]["lane_run_id"] == expected


def test_an_unreadable_live_run_pointer_is_recorded_as_null(service):
    (service.participant / "02-friday-frenzy" / "live" / "current.txt").mkdir(parents=True)
    service.invoke, service.review = answered(service), passing_review

    result = asyncio.run(finish(service, paired(1)))

    assert result["status"] == "COMPLETE"
    assert result["report"]["live"]["lane_run_id"] is None


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs POSIX named pipes")
def test_a_pipe_in_place_of_the_live_run_pointer_never_blocks(tmp_path):
    folder = tmp_path / "02-friday-frenzy" / "live"
    folder.mkdir(parents=True)
    os.mkfifo(folder / "current.txt")
    found = []
    reader = threading.Thread(
        target=lambda: found.append(live.lane_run_id(tmp_path, "friday")), daemon=True
    )
    reader.start()
    reader.join(2)
    blocked = reader.is_alive()
    if blocked:  # let the stuck reader finish so the process can exit
        os.close(os.open(folder / "current.txt", os.O_WRONLY | os.O_NONBLOCK))
    assert not blocked and found == [None]


def filled_pipe(path, data):
    """Replace ``path`` with a named pipe holding all of ``data`` and no writer.

    Returns the test's own read end, which keeps the data in the pipe until it is closed; a
    reader that ignored the file type would read ``data`` and then an end of file.
    """
    path.unlink()
    os.mkfifo(path)
    reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    writer = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    os.write(writer, data)
    os.close(writer)
    return reader


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs POSIX named pipes")
@pytest.mark.parametrize("name", ["current.txt", f"{RUN}/state.json"])
def test_only_regular_files_can_name_the_live_run(tmp_path, name):
    write_run(tmp_path, live_state())
    path = tmp_path / "02-friday-frenzy" / "live" / name
    reader = filled_pipe(path, path.read_bytes())
    try:
        assert live.lane_run_id(tmp_path, "friday") is None
    finally:
        os.close(reader)


def test_a_symlinked_live_run_pointer_is_not_followed(tmp_path):
    write_run(tmp_path, live_state())
    folder = tmp_path / "02-friday-frenzy" / "live"
    (tmp_path / "elsewhere.txt").write_text(f"{RUN}\n")
    (folder / "current.txt").unlink()
    (folder / "current.txt").symlink_to(tmp_path / "elsewhere.txt")
    assert live.lane_run_id(tmp_path, "friday") is None


LIFETIME = 14_400


def not_utf8():
    """A live state whose one non-ASCII character is Latin-1, not UTF-8."""
    text = json.dumps(live_state(note="caf\u00e9"))
    return text.replace("\\u00e9", "\xe9").encode("latin-1")


def without_run_id():
    return {key: value for key, value in live_state().items() if key != "run_id"}


#: Each case builds its state when it runs, so its age is measured from then.
STATES = {
    "live": (live_state, RUN),
    "live-near-the-end": (lambda: live_state(age=LIFETIME - 10), RUN),
    "stopped": (lambda: live_state(pids={}), None),
    "no-pids": (lambda: live_state(pids=None), None),
    "pids-not-a-mapping": (lambda: live_state(pids=[{"pid": 4242}]), None),
    "expired": (lambda: live_state(age=LIFETIME + 10), None),
    "other-run": (lambda: live_state(run_id="friday-20260926T080000Z-22222222"), None),
    "no-run-id": (without_run_id, None),
    "naive-start": (
        lambda: live_state(started_at=(datetime.now(UTC) - timedelta(seconds=60)).isoformat()[:-6]),
        None,
    ),
    "unparsable-start": (lambda: live_state(started_at="not a time"), None),
    "numeric-start": (lambda: live_state(started_at=1_790_000_000), None),
    "missing": (lambda: None, None),
    "malformed": (lambda: b"{not json", None),
    "too-deep": (lambda: b"[" * 200_000, None),
    "not-an-object": (lambda: [live_state()], None),
    "not-utf8": (not_utf8, None),
    "oversized": (lambda: live_state(probes=["x" * 1024] * 1100), None),
}


@pytest.mark.parametrize("case", sorted(STATES))
def test_the_live_run_is_named_only_while_its_workers_are_live(tmp_path, case):
    build, expected = STATES[case]
    write_run(tmp_path, live_state())
    state = tmp_path / "02-friday-frenzy" / "live" / RUN / "state.json"
    content = build()
    if content is None:
        state.unlink()
    else:
        state.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
    assert live.lane_run_id(tmp_path, "friday") == expected


def test_a_run_state_that_is_a_link_or_a_directory_is_not_read(tmp_path):
    write_run(tmp_path, live_state())
    state = tmp_path / "02-friday-frenzy" / "live" / RUN / "state.json"
    (tmp_path / "elsewhere.json").write_text(json.dumps(live_state()))
    state.unlink()
    state.symlink_to(tmp_path / "elsewhere.json")
    assert live.lane_run_id(tmp_path, "friday") is None
    state.unlink()
    state.mkdir()
    assert live.lane_run_id(tmp_path, "friday") is None


def test_a_comparison_after_stop_names_no_live_run(service):
    write_run(service.participant, live_state(pids={}))
    service.invoke, service.review = answered(service), passing_review

    result = asyncio.run(finish(service, paired(1)))

    assert result["status"] == "COMPLETE"
    assert result["report"]["live"]["lane_run_id"] is None


def test_the_worker_lifetime_matches_the_lanes():
    source = (live.ROOT / "workshop/live/lane.py").read_text()
    values = [
        node.value.value
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign)
        and [getattr(target, "id", None) for target in node.targets] == ["WORKER_LIFETIME_SECONDS"]
        and isinstance(node.value, ast.Constant)
    ]
    assert values == [live.LANE_WORKER_LIFETIME_SECONDS] == [LIFETIME]


def test_the_live_run_is_read_when_the_comparison_starts(service):
    write_run(service.participant, live_state())

    async def exercise():
        release = asyncio.Event()

        async def invoke(scenario, arm, skill, token, session_id):
            await release.wait()
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        service.invoke, service.review = invoke, passing_review
        started = await service.start(paired(1), "owner-a", CLIENT, "token", "refresh-token")
        write_pointer(service, "friday", "friday-20260928T000000Z-11111111\n")
        release.set()
        await service.tasks[started["id"]]
        return started, service.get(started["id"], "owner-a")

    started, result = asyncio.run(exercise())
    assert started["report"]["live"]["lane_run_id"] == RUN
    assert result["report"]["live"]["lane_run_id"] == RUN


def test_an_injected_lane_run_resolver_names_the_reports_run(monkeypatch, tmp_path):
    asked = []
    remote = "friday-20261003T100000Z-89abcdef"

    def lane_runs(lab):
        asked.append(lab)
        return remote

    service = build_service(monkeypatch, tmp_path, lane_runs=lane_runs)
    write_run(service.participant, live_state())
    service.invoke, service.review = answered(service), passing_review

    result = asyncio.run(finish(service, paired(1)))

    assert result["status"] == "COMPLETE"
    assert result["report"]["live"]["lane_run_id"] == remote
    assert asked == ["friday"]


def test_an_injected_resolver_that_names_no_run_records_null(monkeypatch, tmp_path):
    service = build_service(monkeypatch, tmp_path, lane_runs=lambda lab: None)
    write_run(service.participant, live_state())
    service.invoke, service.review = answered(service), passing_review

    result = asyncio.run(finish(service, paired(1)))

    assert result["report"]["live"]["lane_run_id"] is None


class EmptyResolver:
    """A resolver that is falsy, as one with a ``__len__`` of 0 or a false ``__bool__`` is."""

    def __init__(self, run):
        self.run = run

    def __len__(self):
        return 0

    def __call__(self, lab):
        return self.run


def test_a_falsy_injected_resolver_is_still_the_one_used(monkeypatch, tmp_path):
    remote = "friday-20261003T100000Z-89abcdef"
    resolver = EmptyResolver(remote)
    assert not resolver
    service = build_service(monkeypatch, tmp_path, lane_runs=resolver)
    write_run(service.participant, live_state())
    service.invoke, service.review = answered(service), passing_review

    result = asyncio.run(finish(service, paired(1)))

    assert service.lane_runs is resolver
    assert result["report"]["live"]["lane_run_id"] == remote


def test_by_default_the_lane_run_is_read_from_the_participant_workspace(service):
    assert live.LiveComparisons().participant == live.ROOT / "my-work"
    write_run(service.participant, live_state())
    assert service.lane_runs("friday") == RUN
    assert service.lane_runs("midweek") is None


def test_one_bound_limits_judge_calls_across_all_jobs(monkeypatch, tmp_path):
    monkeypatch.setenv(JUDGE_SETTING, "3")
    service = build_service(monkeypatch, tmp_path)
    lock, state = threading.Lock(), {"now": 0, "peak": 0, "calls": 0}

    def review(rubric, row, judge):
        with lock:
            state["now"] += 1
            state["calls"] += 1
            state["peak"] = max(state["peak"], state["now"])
        time.sleep(0.05)
        with lock:
            state["now"] -= 1
        return completed_review(rubric, judge)

    async def exercise():
        service.invoke, service.review = answered(service), review
        jobs = [
            await service.start(paired(1), owner, CLIENT, "token", "refresh-token")
            for owner in ("owner-a", "owner-b")
        ]
        await asyncio.gather(*(service.tasks[job["id"]] for job in jobs))
        owners = ("owner-a", "owner-b")
        return [
            service.get(job["id"], owner)["status"] for job, owner in zip(jobs, owners, strict=True)
        ]

    assert asyncio.run(exercise()) == ["COMPLETE", "COMPLETE"]
    assert (state["calls"], state["peak"]) == (8, 3)


def test_agent_usage_keeps_only_non_negative_integer_counts(service):
    reported = {
        **AGENT_USAGE,
        "latencyMs": -1,
        "cached": True,
        "ratio": 1.5,
        "cacheDetails": [{"ttl": "5m"}],
        "model": "opus",
    }

    rows = run_one(
        service,
        lambda arm: runtime_result(service, arm, "Ask.", [observation()], usage=reported),
    )

    assert [row["usage"] for row in rows] == [AGENT_USAGE, AGENT_USAGE]


def test_a_refused_arm_still_accounts_for_the_tokens_it_spent(service, monkeypatch):
    report, _ = compare_revisions(service, monkeypatch, BUILT, OTHER)

    assert [row["error_type"] for row in report["rows"]] == ["StaleRuntime", "StaleRuntime"]
    assert [row["usage"] for row in report["rows"]] == [{"totalTokens": 12}] * 2
    assert report["usage_summary"]["agent"]["calls"] == 2
    assert report["usage_summary"]["agent"]["failed_calls"] == 2


def test_a_new_comparison_reports_its_planned_attempts_before_any_runs(service):
    async def exercise():
        release = asyncio.Event()

        async def invoke(scenario, arm, skill, token, session_id):
            await release.wait()
            raise TimeoutError("held")

        service.invoke = invoke
        started = await service.start(paired(5), "owner-a", CLIENT, "token", "refresh-token")
        planned = json.loads(json.dumps(started["report"]["usage_summary"]))
        release.set()
        await service.tasks[started["id"]]
        return planned

    assert asyncio.run(exercise()) == {
        "agent": usage_totals(AGENT_USAGE, 0, 0, 0),
        "judges": usage_totals(JUDGE_USAGE, 0, 0, 0),
        "planned_attempts": 10,
        "completed_attempts": 0,
    }


def test_the_usage_summary_totals_agent_and_judge_calls_and_counts_failures(service):
    async def invoke(scenario, arm, skill, token, session_id):
        _, row = row_for(service, session_id)
        if row["id"] == "pair-2-skill":
            raise RuntimeError("ThrottlingException_429")
        usage = {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15}
        if row["pair"] != 3:
            usage = AGENT_USAGE
        return runtime_result(service, arm, "Ask the owner.", [observation()], usage=usage)

    def review(rubric, row, judge):
        if judge == service.judges[0]:
            return {**completed_review(rubric, judge), "usage": JUDGE_USAGE}
        if row["id"] == "pair-1-baseline":
            raise RuntimeError("judge unavailable")
        return {
            "judge": judge,
            "status": "ERROR",
            "error_type": "InvalidReview",
            "usage": JUDGE_USAGE,
        }

    service.invoke, service.review = invoke, review
    result = asyncio.run(finish(service, paired(3)))

    report = result["report"]
    assert result["status"] == "COMPLETE"
    assert report["usage_summary"] == {
        "agent": {
            "inputTokens": 50,
            "outputTokens": 25,
            "cacheReadInputTokens": 21,
            "cacheWriteInputTokens": 9,
            "calls": 6,
            "failed_calls": 1,
            "unknown_calls": 1,
        },
        # Five reviewed rows: the first judge answers each once; the second raises once
        # (usage unknown) and is rejected on the other four rows, each asked twice.
        "judges": {**usage_totals(JUDGE_USAGE, 13, 14, 9), "unknown_calls": 1},
        "planned_attempts": 6,
        "completed_attempts": 5,
    }
    failed = {row["id"]: row["error_type"] for row in report["rows"] if row["status"] == "ERROR"}
    assert failed == {"pair-2-skill": "ThrottlingException_429"}
    saved = json.loads((service.directory / f"{result['id']}.json").read_text())
    assert saved["report"]["usage_summary"] == report["usage_summary"]


def test_a_rejected_review_is_asked_once_more_and_both_answers_are_kept(service):
    async def invoke(scenario, arm, skill, token, session_id):
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    asked = []

    def review(rubric, row, judge):
        asked.append((row["id"], judge))
        if judge == service.judges[1] and asked.count((row["id"], judge)) == 1:
            return {
                "judge": judge,
                "status": "ERROR",
                "error_type": "InvalidReview",
                "stop_reason": "tool_use",
                "raw": "{}",
                "usage": JUDGE_USAGE,
            }
        return {**completed_review(rubric, judge), "usage": JUDGE_USAGE}

    service.invoke, service.review = invoke, review
    result = asyncio.run(finish(service, paired(1)))

    for row in result["report"]["rows"]:
        assert row["failed_reviews"] == 0 and len(row["reviews"]) == 2
        assert asked.count((row["id"], service.judges[1])) == 2
        assert asked.count((row["id"], service.judges[0])) == 1
    saved = json.loads((service.directory / f"{result['id']}.json").read_text())
    kept = [entry["status"] for entry in saved["raw_reviews"]["pair-1-skill"]]
    assert sorted(kept) == ["COMPLETED", "COMPLETED", "ERROR"]
    assert result["report"]["usage_summary"]["judges"]["calls"] == 6
    assert result["report"]["usage_summary"]["judges"]["failed_calls"] == 2


def test_a_review_rejected_twice_stays_a_failed_review(service, caplog):
    async def invoke(scenario, arm, skill, token, session_id):
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    def review(rubric, row, judge):
        if judge == service.judges[1]:
            return {
                "judge": judge,
                "status": "ERROR",
                "error_type": "InvalidReview",
                "stop_reason": "tool_use",
                "raw": "{}",
                "usage": JUDGE_USAGE,
            }
        return {**completed_review(rubric, judge), "usage": JUDGE_USAGE}

    service.invoke, service.review = invoke, review
    with caplog.at_level("WARNING", logger="workshop_backend.live_comparison"):
        result = asyncio.run(finish(service, paired(1)))

    for row in result["report"]["rows"]:
        assert row["failed_reviews"] == 1 and len(row["reviews"]) == 1
    rejected = [r.getMessage() for r in caplog.records if "was rejected" in r.getMessage()]
    assert len(rejected) == 4, "two rows, two attempts each, every one logged"
    assert all(
        message.endswith(": Missing, repeated or unknown criterion field.") for message in rejected
    )


def test_an_attempt_still_investigating_is_not_counted_as_a_failed_call(monkeypatch, tmp_path):
    monkeypatch.setenv(PAIR_SETTING, "2")
    service = build_service(monkeypatch, tmp_path)

    async def exercise():
        release, second_pair_started = asyncio.Event(), asyncio.Event()
        first_pair_done = asyncio.Event()

        async def invoke(scenario, arm, skill, token, session_id):
            _, row = row_for(service, session_id)
            if row["pair"] != 1:
                second_pair_started.set()
                await release.wait()  # pair 2, then pair 3, investigate until released
            elif row["order"] == 1:
                # Pair 1 records both its answers while pair 2 is investigating.
                await asyncio.wait_for(second_pair_started.wait(), 5)
            else:
                first_pair_done.set()
            return runtime_result(service, arm, "Ask.", [observation()], usage=AGENT_USAGE)

        service.invoke, service.review = invoke, passing_review
        created = await service.start(paired(3), "owner-a", CLIENT, "token", "refresh-token")
        await asyncio.wait_for(first_pair_done.wait(), 5)
        for _ in range(3):
            await asyncio.sleep(0)
        during = service.get(created["id"], "owner-a")["report"]["usage_summary"]["agent"]
        release.set()
        await service.tasks[created["id"]]
        return during

    assert asyncio.run(exercise()) == usage_totals(AGENT_USAGE, 2, 2, 0)


def test_judge_usage_is_read_from_each_converse_response(service):
    service.bedrock = Converse("Supported by the answer.", usage=JUDGE_USAGE)
    service.invoke = answered(service)

    result = asyncio.run(finish(service, paired(1)))

    report = result["report"]
    assert [len(row["reviews"]) for row in report["rows"]] == [2, 2]
    assert report["usage_summary"]["judges"] == usage_totals(JUDGE_USAGE, 4, 4, 0)


# --- A judge call Bedrock refuses with a transient error (1 December 2026) ------------------

#: The skill arm's answer, so a test can tell its judge calls from the baseline's.
SKILL_ANSWER = "Ask the owner first."


def bedrock_refusal(code):
    """The modeled exception a real ``bedrock-runtime`` client raises for ``code``."""
    import boto3

    client = boto3.client("bedrock-runtime", region_name="us-east-1")
    response = {"Error": {"Code": code, "Message": "Simulated."}}
    return getattr(client.exceptions, code)(response, "Converse")


#: The judge call ``RefusedConverse`` refuses: the Sonnet judge on the skill arm's answer.
REFUSED_CALL = (judging.JUDGES[1], "skill")


class RefusedConverse(Converse):
    """Bedrock refuses the Sonnet judge's first ``refusals`` calls on the skill arm's answer."""

    def __init__(self, refusals, code="ServiceUnavailableException"):
        super().__init__("Supported by the answer.", usage=JUDGE_USAGE)
        self.refusals, self.code = refusals, code
        self.calls: list[tuple[str, str]] = []
        self.refused = threading.Event()
        self.lock = threading.Lock()

    def converse(self, **request):
        call = (request["modelId"], "skill" if SKILL_ANSWER in json.dumps(request) else "baseline")
        with self.lock:
            self.calls.append(call)
            refuse = call == REFUSED_CALL and self.calls.count(call) <= self.refusals
        if refuse:
            self.refused.set()
            raise bedrock_refusal(self.code)
        return super().converse(**request)


def answered_by_arm(service):
    """A Runtime whose two arms give different answers, each with one live observation."""

    async def invoke(scenario, arm, skill, token, session_id, metrics_since=None):
        answer = SKILL_ANSWER if arm == "skill" else "Ask the owner."
        return runtime_result(service, arm, answer, [observation()])

    return invoke


@pytest.fixture
def no_judge_pause(monkeypatch):
    monkeypatch.setattr(live, "JUDGE_RETRY_PAUSES", (0, 0, 0))


def test_a_judge_call_bedrock_refuses_twice_is_made_again_and_grades_the_answer(
    service, no_judge_pause, caplog
):
    service.bedrock = RefusedConverse(refusals=2)
    service.invoke = answered_by_arm(service)

    with caplog.at_level("WARNING", logger="workshop_backend.live_comparison"):
        result = asyncio.run(finish(service, paired(1)))

    report = result["report"]
    skill = next(row for row in report["rows"] if row["arm"] == "skill")
    assert skill["failed_reviews"] == 0 and len(skill["reviews"]) == 2
    assert "review_note" not in skill
    assert set(skill["grades"].values()) == {"PASS"}
    assert service.bedrock.calls.count(REFUSED_CALL) == 3
    saved = json.loads((service.directory / f"{result['id']}.json").read_text())
    refused = [r for r in saved["raw_reviews"][skill["id"]] if r["status"] == "ERROR"]
    assert (
        refused
        == [
            {
                "judge": judging.JUDGES[1],
                "status": "ERROR",
                "error_type": "ServiceUnavailableException",
                "usage_unknown": True,
            }
        ]
        * 2
    )
    # Four answered calls and two refused ones, whose usage is unknown.
    assert report["usage_summary"]["judges"] == usage_totals(JUDGE_USAGE, 4, 6, 2, 2)
    retried = [r.getMessage() for r in caplog.records if "asking again in" in r.getMessage()]
    assert len(retried) == 2
    assert all(skill["session_id"] in line and skill["trace_id"] in line for line in retried)


@pytest.mark.parametrize(
    ("code", "calls"),
    [
        ("ServiceUnavailableException", 4),
        ("ThrottlingException", 4),
        ("InternalServerException", 4),
        ("AccessDeniedException", 1),
        ("ValidationException", 1),
    ],
)
def test_a_judge_call_bedrock_keeps_refusing_is_a_failed_review(
    service, no_judge_pause, code, calls
):
    service.bedrock = RefusedConverse(refusals=10, code=code)
    service.invoke = answered_by_arm(service)

    result = asyncio.run(finish(service, paired(1)))

    rows = {row["arm"]: row for row in result["report"]["rows"]}
    assert service.bedrock.calls.count(REFUSED_CALL) == calls
    assert rows["skill"]["failed_reviews"] == 1 and len(rows["skill"]["reviews"]) == 1
    assert rows["skill"]["review_note"] == live.INCOMPLETE_REVIEW_NOTE
    assert rows["baseline"]["failed_reviews"] == 0 and len(rows["baseline"]["reviews"]) == 2
    saved = json.loads((service.directory / f"{result['id']}.json").read_text())
    kept = [r["error_type"] for r in saved["raw_reviews"][rows["skill"]["id"]] if "error_type" in r]
    assert kept == [code] * calls


def test_a_refused_call_does_not_spend_the_rejected_reviews_one_more_ask(service, no_judge_pause):
    asked = []

    def review(rubric, row, judge):
        asked.append((judge, row["arm"]))
        if (judge, row["arm"]) == REFUSED_CALL:
            if asked.count(REFUSED_CALL) <= 2:
                raise bedrock_refusal("ServiceUnavailableException")
            if asked.count(REFUSED_CALL) == 3:
                return {
                    "judge": judge,
                    "status": "ERROR",
                    "error_type": "InvalidReview",
                    "stop_reason": "tool_use",
                    "raw": "{}",
                    "usage": JUDGE_USAGE,
                }
        return {**completed_review(rubric, judge), "usage": JUDGE_USAGE}

    service.invoke, service.review = answered_by_arm(service), review
    result = asyncio.run(finish(service, paired(1)))

    skill = next(row for row in result["report"]["rows"] if row["arm"] == "skill")
    assert skill["failed_reviews"] == 0 and len(skill["reviews"]) == 2
    assert asked.count(REFUSED_CALL) == 4
    saved = json.loads((service.directory / f"{result['id']}.json").read_text())
    sonnet = [
        r
        for r in saved["raw_reviews"][skill["id"]]
        if r.get("judge", r.get("review", {}).get("judge")) == REFUSED_CALL[0]
    ]
    assert [r.get("error_type", r["status"]) for r in sonnet] == [
        "ServiceUnavailableException",
        "ServiceUnavailableException",
        "InvalidReview",
        "COMPLETED",
    ]


def test_the_pause_before_a_judge_is_asked_again_frees_its_worker(monkeypatch, tmp_path):
    monkeypatch.setenv(JUDGE_SETTING, "1")
    service = build_service(monkeypatch, tmp_path)
    monkeypatch.setattr(live, "JUDGE_RETRY_PAUSES", (0.6, 0.6, 0.6))
    service.bedrock = RefusedConverse(refusals=1)

    async def invoke(scenario, arm, skill, token, session_id, metrics_since=None):
        if arm == "baseline":
            # The baseline answer arrives once the skill answer's judge was refused.
            await wait_until(service.bedrock.refused.is_set)
            return runtime_result(service, arm, "Ask the owner.", [observation()])
        return runtime_result(service, arm, SKILL_ANSWER, [observation()])

    service.invoke = invoke
    result = asyncio.run(finish(service, paired(1)))

    assert result["status"] == "COMPLETE"
    # The one worker ran both baseline judge calls during the pause, before the call again.
    calls = service.bedrock.calls
    assert calls[-1] == REFUSED_CALL and calls.count(REFUSED_CALL) == 2
    assert [arm for _, arm in calls[-3:-1]] == ["baseline", "baseline"]


def test_a_comparison_interrupted_during_the_pause_keeps_the_refused_call(monkeypatch, tmp_path):
    service = build_service(monkeypatch, tmp_path)
    monkeypatch.setattr(live, "JUDGE_RETRY_PAUSES", (60, 60, 60))
    service.bedrock = RefusedConverse(refusals=10)
    service.invoke = answered_by_arm(service)

    async def exercise():
        created = await service.start(paired(1), "owner-a", CLIENT, "token", "refresh-token")
        job = service.jobs[created["id"]]
        await wait_until(lambda: job["raw_reviews"].get("pair-1-skill"))
        service.tasks[created["id"]].cancel()
        with pytest.raises(asyncio.CancelledError):
            await service.tasks[created["id"]]
        return created["id"]

    job_id = asyncio.run(exercise())
    saved = json.loads((service.directory / f"{job_id}.json").read_text())
    assert saved["status"] == "INTERRUPTED"
    assert service.bedrock.calls.count(REFUSED_CALL) == 1
    assert saved["raw_reviews"]["pair-1-skill"][0] == {
        "judge": REFUSED_CALL[0],
        "status": "ERROR",
        "error_type": "ServiceUnavailableException",
        "usage_unknown": True,
    }


def test_a_managed_evaluator_refused_by_bedrock_is_not_asked_again(service, no_judge_pause):
    calls = []

    def managed_review(rubric, row, judge, reviewer):
        calls.append(judge)
        raise bedrock_refusal("ServiceUnavailableException")

    service.managed_evaluations = SimpleNamespace(review=managed_review)
    service.invoke = answered_by_arm(service)

    result = asyncio.run(finish(service, paired(1)))

    assert len(calls) == 4, "two rows, two judges, one call each"
    assert all(row["failed_reviews"] == 2 for row in result["report"]["rows"])


@pytest.mark.parametrize("bound", [15, 30, 45])
def test_each_pause_is_drawn_between_half_its_bound_and_the_bound(bound):
    pauses = [live.judge_retry_pause(bound) for _ in range(200)]

    assert all(bound / 2 <= pause <= bound for pause in pauses)
    assert len(set(pauses)) > 1, "drawn at random, so a room's backends do not call in step"


def test_the_pauses_double_to_the_arms_pause_and_clear_a_34_second_burst():
    assert live.JUDGE_RETRY_PAUSES == (15, 30, 45)
    assert max(live.JUDGE_RETRY_PAUSES) == live.MODEL_RETRY_PAUSE_SECONDS
    # The shortest the last call can wait after the first refusal.
    assert sum(bound / 2 for bound in live.JUDGE_RETRY_PAUSES) >= 34


def refreshing(state, lifetime, subject=None):
    """A Cognito refresh that takes a moment, counting calls and how many overlap."""

    async def refresh(refresh_token, _subject):
        state["calls"] += 1
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.02)
        state["now"] -= 1
        return access_token(subject or refresh_token.removeprefix("refresh-"), lifetime)

    return refresh


def recording(service, used):
    async def invoke(scenario, arm, skill, token, session_id):
        job, _ = row_for(service, session_id)
        used.append((job["owner"], token))
        await asyncio.sleep(0.01)
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    return invoke


@pytest.mark.parametrize(
    "lifetimes",
    [(60, 3600, 1, "one refreshed"), (3600, 3600, 0, "the initial"), (60, 60, 10, "each fresh")],
    ids=["expiring-then-reused", "valid-throughout", "short-lived-renewals"],
)
def test_concurrent_attempts_refresh_one_at_a_time_and_reuse_a_valid_token(
    monkeypatch, tmp_path, lifetimes
):
    initial, renewed, refreshes, tokens = lifetimes
    monkeypatch.setenv(PAIR_SETTING, "5")
    service = build_service(monkeypatch, tmp_path)
    state, used = {"calls": 0, "now": 0, "peak": 0}, []
    service.refresh_access = refreshing(state, renewed, subject="participant-a")
    service.invoke, service.review = recording(service, used), passing_review
    start = access_token("participant-a", initial)

    result = asyncio.run(finish(service, paired(5), credentials=(start, "refresh-token")))

    assert result["status"] == "COMPLETE"
    assert state["calls"] == refreshes
    assert state["peak"] == min(refreshes, 1)
    sent = [token for _, token in used]
    assert len(sent) == 10
    if tokens == "the initial":
        assert set(sent) == {start}
    elif tokens == "one refreshed":
        assert len(set(sent)) == 1 and start not in sent
    assert {token_subject(token) for token in sent} == {"participant-a"}


def test_an_attempt_never_runs_on_another_participants_token(monkeypatch, tmp_path):
    monkeypatch.setenv(PAIR_SETTING, "3")
    service = build_service(monkeypatch, tmp_path)
    participants = {"owner-a": "participant-a", "owner-b": "participant-b"}
    state, used = {"calls": 0, "now": 0, "peak": 0}, []
    service.refresh_access = refreshing(state, 60)
    service.invoke, service.review = recording(service, used), passing_review

    async def exercise():
        jobs = [
            await service.start(
                paired(3), owner, CLIENT, access_token(person, 60), f"refresh-{person}"
            )
            for owner, person in participants.items()
        ]
        await asyncio.gather(*(service.tasks[job["id"]] for job in jobs))

    asyncio.run(exercise())
    assert len(used) == 12 and state["calls"] == 12
    assert [(participants[owner], token_subject(token)) for owner, token in used] == [
        (participants[owner], participants[owner]) for owner, _ in used
    ]


def test_a_pair_that_fails_stops_the_comparison_and_cancels_the_other_pairs(monkeypatch, tmp_path):
    monkeypatch.setenv(PAIR_SETTING, "3")
    service = build_service(monkeypatch, tmp_path)
    saving, broken = service.save, threading.Event()

    def save(job):
        if broken.is_set():
            broken.clear()  # the disk fills once, as pair 2 records its first answer
            raise OSError("No space left on device")
        saving(job)

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            if row_for(service, session_id)[1]["id"] != "pair-2-skill":
                await asyncio.Event().wait()  # every other arm is still investigating
            broken.set()
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        service.invoke, service.review, service.save = invoke, passing_review, save
        job = await service.start(paired(3), "owner-a", CLIENT, "token", "refresh-token")
        await asyncio.wait_for(asyncio.shield(service.tasks[job["id"]]), 5)
        await asyncio.sleep(0.05)
        left = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        return job["id"], left

    run_id, left = asyncio.run(exercise())
    assert left == []
    result = service.get(run_id, "owner-a")
    assert result["status"] == "ERROR"
    assert result["phase"] == "Comparison stopped (OSError). Completed attempts are retained."
    rows = {row["id"]: row for row in result["report"]["rows"]}
    # Pair 2's skill answer is retained though the save after it failed; the arm that was
    # still investigating beside it, and both arms of each other pair, were cancelled.
    assert rows["pair-2-skill"]["status"] == "COMPLETED"
    abandoned = [row for name, row in rows.items() if name != "pair-2-skill"]
    assert len(abandoned) == 5
    assert [(row["status"], row["error_type"]) for row in abandoned] == [("ERROR", "Cancelled")] * 5
    assert service.tasks == {}


def test_a_pair_keeps_its_slot_until_both_its_arms_finish(monkeypatch, tmp_path):
    monkeypatch.setenv(PAIR_SETTING, "2")
    service = build_service(monkeypatch, tmp_path)
    events = []

    async def invoke(scenario, arm, skill, token, session_id):
        _, row = row_for(service, session_id)
        events.append(("start", row["pair"], row["order"]))
        await asyncio.sleep(0.02)
        events.append(("end", row["pair"], row["order"]))
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    service.invoke, service.review = invoke, passing_review
    assert asyncio.run(finish(service, paired(3)))["status"] == "COMPLETE"

    third = events.index(("start", 3, 1))
    assert any(event[0] == "end" and event[2] == 2 for event in events[:third])


def test_a_failed_refresh_fails_one_attempt_and_the_next_refresh_serves_the_rest(
    monkeypatch, tmp_path
):
    monkeypatch.setenv(PAIR_SETTING, "5")
    service = build_service(monkeypatch, tmp_path)
    calls = []

    async def refresh(refresh_token, subject):
        calls.append(refresh_token)
        await asyncio.sleep(0.01)
        if len(calls) == 1:
            raise RuntimeError("Cognito is unavailable")
        return access_token("participant-a", 3600)

    service.refresh_access, service.review = refresh, passing_review
    service.invoke = answered(service)
    result = asyncio.run(
        finish(service, paired(5), credentials=(access_token("participant-a", 60), "refresh"))
    )

    assert result["status"] == "COMPLETE"
    assert len(calls) == 2
    failed = [row for row in result["report"]["rows"] if row["status"] != "COMPLETED"]
    assert [(row["status"], row["error_type"]) for row in failed] == [("ERROR", "RuntimeError")]


def test_judge_calls_a_cancelled_job_left_running_still_hold_their_workers(monkeypatch, tmp_path):
    monkeypatch.setenv(JUDGE_SETTING, "2")
    service = build_service(monkeypatch, tmp_path)
    hold, lock = threading.Event(), threading.Lock()
    state = {"now": 0, "peak": 0, "answers": []}

    def review(rubric, row, judge):
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
            state["answers"].append(row["answer"])
        try:
            if row["answer"] == "First job.":
                hold.wait(10)  # the cancelled job's judge calls are still running
        finally:
            with lock:
                state["now"] -= 1
        return completed_review(rubric, judge)

    def answering(answer):
        async def invoke(scenario, arm, skill, token, session_id):
            if answer == "First job." and arm == "skill":
                await asyncio.Event().wait()
            return runtime_result(service, arm, answer, [observation()])

        return invoke

    async def exercise():
        service.invoke, service.review = answering("First job."), review
        first = await service.start(paired(1), "owner-a", CLIENT, "token", "refresh-token")
        await wait_until(lambda: state["now"] == 2)
        service.tasks[first["id"]].cancel()
        with pytest.raises(asyncio.CancelledError):
            await service.tasks[first["id"]]
        service.invoke = answering("Second job.")
        second = await service.start(paired(1), "owner-b", CLIENT, "token", "refresh-token")
        await asyncio.sleep(0.3)  # the second job's answers are in; its judges need a worker
        waiting = (state["now"], state["answers"].count("Second job."))
        hold.set()
        await service.tasks[second["id"]]
        return waiting, service.get(second["id"], "owner-b")

    waiting, result = asyncio.run(exercise())
    assert waiting == (2, 0)
    assert state["peak"] == 2
    assert result["status"] == "COMPLETE"
    assert [len(row["reviews"]) for row in result["report"]["rows"]] == [2, 2]


def test_other_thread_work_proceeds_while_every_judge_worker_is_busy(monkeypatch, tmp_path):
    monkeypatch.setenv(JUDGE_SETTING, "8")
    monkeypatch.setenv(PAIR_SETTING, "5")
    service = build_service(monkeypatch, tmp_path)
    release, lock, busy = threading.Event(), threading.Lock(), [0]

    def review(rubric, row, judge):
        with lock:
            busy[0] += 1
        release.wait(10)
        return completed_review(rubric, judge)

    async def exercise():
        # The event host's default pool: min(32, cpu + 4) workers on a 4-vCPU c7g.xlarge.
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=8))
        service.invoke, service.review = answered(service), review
        created = await service.start(paired(5), "owner-a", CLIENT, "token", "refresh-token")
        await wait_until(lambda: busy[0] == 8)
        began = time.monotonic()
        try:
            await asyncio.wait_for(asyncio.to_thread(time.monotonic), 2)
        finally:
            waited = time.monotonic() - began
            release.set()
        await service.tasks[created["id"]]
        return waited, service.get(created["id"], "owner-a")["status"]

    waited, status = asyncio.run(exercise())
    assert waited < 1 and status == "COMPLETE"


def test_close_stops_the_jobs_and_the_judge_pool_without_waiting_for_calls(monkeypatch, tmp_path):
    monkeypatch.setenv(JUDGE_SETTING, "1")
    service = build_service(monkeypatch, tmp_path)
    hold, started = threading.Event(), threading.Event()
    watchdog = threading.Timer(3, hold.set)  # frees a close that waits for the judge

    def review(rubric, row, judge):
        started.set()
        hold.wait(10)
        return completed_review(rubric, judge)

    async def exercise():
        service.invoke, service.review = answered(service), review
        created = await service.start(paired(1), "owner-a", CLIENT, "token", "refresh-token")
        await asyncio.to_thread(started.wait, 5)
        watchdog.start()
        began = time.monotonic()
        await service.close()
        return created["id"], time.monotonic() - began

    try:
        run_id, closing = asyncio.run(exercise())
    finally:
        watchdog.cancel()
        hold.set()
    assert closing < 1
    assert service.get(run_id, "owner-a")["status"] == "INTERRUPTED"
    assert service.tasks == {}
    with pytest.raises(RuntimeError, match="shutdown"):
        service.judge_pool.submit(time.monotonic)


def test_interrupting_cancels_every_pair_in_flight_and_every_pending_review(monkeypatch, tmp_path):
    monkeypatch.setenv(PAIR_SETTING, "3")
    service = build_service(monkeypatch, tmp_path)
    release = threading.Event()

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            if row_for(service, session_id)[1]["order"] == 2:
                await asyncio.Event().wait()  # every second arm is still investigating
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        def review(rubric, row, judge):
            release.wait(5)
            return {**completed_review(rubric, judge), "usage": JUDGE_USAGE}

        service.invoke, service.review = invoke, review
        job = await service.start(paired(5), "owner-a", CLIENT, "token", "refresh-token")
        for _ in range(200):
            rows = service.get(job["id"], "owner-a")["report"]["rows"]
            if sum("session_id" in row for row in rows) == 6:
                break
            await asyncio.sleep(0.01)
        phase = service.get(job["id"], "owner-a")["phase"]
        service.tasks[job["id"]].cancel()
        with pytest.raises(asyncio.CancelledError):
            await service.tasks[job["id"]]
        await asyncio.sleep(0.05)
        left = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        release.set()
        service.invoke, service.review = answered(service), passing_review
        after = await finish(service, paired(1))
        return job["id"], phase, left, after

    run_id, phase, left, after = asyncio.run(exercise())
    assert left == []
    assert phase == (
        "3 pairs are running at once: R1 investigating with skill, "
        "R2 investigating without skill, R3 investigating with skill."
    )
    result = service.get(run_id, "owner-a")
    assert result["status"] == "INTERRUPTED"
    assert result["phase"] == "Comparison interrupted. Completed attempts are retained."
    rows = {(row["pair"], row["order"]): row for row in result["report"]["rows"]}
    assert [rows[pair, 1]["status"] for pair in (1, 2, 3)] == ["COMPLETED"] * 3
    assert [(rows[pair, 2]["status"], rows[pair, 2]["error_type"]) for pair in (1, 2, 3)] == [
        ("ERROR", "Cancelled")
    ] * 3
    assert all(
        rows[pair, order]["status"] == "NOT_RUN" and "session_id" not in rows[pair, order]
        for pair in (4, 5)
        for order in (1, 2)
    )
    assert all(row["reviews"] == [] for row in rows.values())
    agent = result["report"]["usage_summary"]["agent"]
    assert (agent["calls"], agent["failed_calls"], agent["unknown_calls"]) == (6, 3, 3)
    # Each abandoned session is asked to stop, and what it spent is unknown rather than zero.
    abandoned = [rows[pair, 2] for pair in (1, 2, 3)]
    assert {session for session, _ in service.stopped} == {row["session_id"] for row in abandoned}
    assert [(row["usage_unknown"], row["session_stop"]) for row in abandoned] == [
        (True, "STOPPED")
    ] * 3
    # The two judge calls running when the job stopped waiting keep their usage once they
    # return, and grade nothing; the four still queued were cancelled and cost nothing.
    retained = [review for kept in service.jobs[run_id]["raw_reviews"].values() for review in kept]
    assert [(review["status"], review["usage_unknown"]) for review in retained] == [
        ("CANCELLED", False)
    ] * 2
    judges = result["report"]["usage_summary"]["judges"]
    assert judges == usage_totals(JUDGE_USAGE, 2, 2, 2)
    assert_every_shape(service, run_id)
    # The limiter and every judge slot were given back: a new comparison runs and is judged.
    assert after["status"] == "COMPLETE"
    assert [len(row["reviews"]) for row in after["report"]["rows"]] == [2, 2]
    assert service.tasks == {}


@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        (httpx.Response(200, json={}), "STOPPED"),
        (httpx.Response(404), "NOT_FOUND"),
        (
            httpx.Response(403, headers={"x-amzn-errortype": "AccessDeniedException:http://x"}),
            "FAILED_AccessDeniedException_403",
        ),
        (httpx.ConnectError("unreachable"), "FAILED_ConnectError"),
    ],
)
def test_stopping_a_session_calls_the_runtime_and_never_raises(
    monkeypatch, tmp_path, answer, outcome
):
    service = build_service(monkeypatch, tmp_path)
    seen = []

    def handler(request):
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    transport = httpx.MockTransport(handler)
    real = httpx.AsyncClient
    monkeypatch.setattr(
        live.httpx, "AsyncClient", lambda **kwargs: real(transport=transport, **kwargs)
    )
    session = str(uuid4())
    result = asyncio.run(live.LiveComparisons.stop_session(service, session, "participant-token"))
    assert result == outcome
    [request] = seen
    assert request.method == "POST"
    assert request.url.raw_path.split(b"?")[0].decode() == (
        "/runtimes/arn%3Aaws%3Abedrock-agentcore%3Aus-east-1%3A123456789012%3Aruntime"
        "%2Ftest_runtime-123/stopruntimesession"
    )
    assert request.url.params["qualifier"] == "DEFAULT"
    assert request.headers["authorization"] == "Bearer participant-token"
    assert request.headers["x-amzn-bedrock-agentcore-runtime-session-id"] == session


def test_invoking_the_runtime_keeps_the_silent_connection_alive(monkeypatch, tmp_path):
    """The NAT drops a flow idle for 350 s; the invocation is silent until the agent answers."""
    service = build_service(monkeypatch, tmp_path)
    built = []

    class RecordingTransport(httpx.MockTransport):
        def __init__(self, socket_options=None, **kwargs):
            built.append(socket_options)
            super().__init__(lambda request: httpx.Response(200, json={"status": "COMPLETED"}))

    monkeypatch.setattr(live.httpx, "AsyncHTTPTransport", RecordingTransport)
    answer = asyncio.run(
        live.LiveComparisons.invoke(service, "superbowl", "baseline", "", "token", str(uuid4()))
    )
    assert answer == {"status": "COMPLETED"}
    [options] = built
    assert (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1) in options
    idle = getattr(socket, "TCP_KEEPIDLE", None) or getattr(socket, "TCP_KEEPALIVE", None)
    [seconds] = [
        value for level, name, value in options if (level, name) == (socket.IPPROTO_TCP, idle)
    ]
    assert seconds < 350


def test_keepalive_options_are_accepted_by_the_kernel():
    with socket.socket() as probe:
        for level, name, value in live.keepalive_options():
            probe.setsockopt(level, name, value)
            read = probe.getsockopt(level, name)
            # A flag reads back as any nonzero value (macOS answers 8 for SO_KEEPALIVE).
            assert bool(read) if name == socket.SO_KEEPALIVE else read == value


def test_initialize_managed_provider_never_builds_a_backend_judge(configured, monkeypatch):
    from workshop_backend import managed_evaluation

    monkeypatch.setenv("WORKSHOP_EVALUATION_PROVIDER", "agentcore")
    selected = object()
    monkeypatch.setattr(managed_evaluation, "ManagedEvaluations", lambda *args: selected)
    service = live.LiveComparisons()
    asyncio.run(service.initialize())
    assert service.ready is True
    assert service.managed_evaluations is selected
    assert service.bedrock is None


@pytest.mark.parametrize("value", ["", "typo", "AGENTCORE"])
def test_invalid_evaluation_provider_refuses_startup(monkeypatch, value):
    monkeypatch.setenv("WORKSHOP_EVALUATION_PROVIDER", value)
    with pytest.raises(ValueError, match="must be backend or agentcore"):
        live.LiveComparisons()


def fast_track(scenario="friday", **changes):
    """A fast-track request: one run of the agent with the skill, never reviewed."""
    fields = {"request_id": uuid4(), "scenario": scenario, "skill": "# Operating skill"}
    return live.ComparisonRequest(**{**fields, "mode": "fast_track", **changes})


def answering(service, invocations):
    async def invoke(scenario, arm, skill, token, session_id):
        invocations.append(arm)
        return runtime_result(service, arm, "Ask the owner to checkpoint.", [observation()])

    return invoke


def test_a_fast_track_run_investigates_once_with_the_skill_and_is_never_reviewed(service):
    async def exercise():
        invocations = []
        service.invoke = answering(service, invocations)
        service.review = lambda *args: pytest.fail("a fast-track run is never reviewed")
        created = await service.start(fast_track(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[created["id"]]
        result = service.get(created["id"], "owner-a")
        assert invocations == ["skill"]
        assert result["status"] == "COMPLETE"
        assert result["phase"] == live.FAST_TRACK_ANSWERED
        report = result["report"]
        assert report["mode"] == "fast_track"
        assert report["pairs"] == 1
        assert report["live"]["first_arm"] == "skill"
        assert [(row["arm"], row["order"], row["status"]) for row in report["rows"]] == [
            ("skill", 1, "COMPLETED")
        ]
        assert report["rows"][0]["reviews"] == []

    asyncio.run(exercise())


def test_a_fast_track_run_is_listed_apart_and_never_counts_as_a_comparison(service):
    async def exercise():
        invocations = []
        service.invoke = answering(service, invocations)
        service.review = lambda rubric, row, judge: {"status": "ERROR", "error": "not graded here"}
        fast = await service.start(fast_track(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[fast["id"]]
        assert service._earlier("owner-a", "friday") == 0
        compared = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[compared["id"]]
        assert [item["id"] for item in service.retained_for("owner-a", "friday")] == [
            compared["id"]
        ]
        listed = service.fast_tracks_for("owner-a", "friday")
        assert [item["id"] for item in listed] == [fast["id"]]
        assert listed[0]["status"] == "COMPLETE"
        assert service.fast_tracks_for("owner-b", "friday") == []
        assert service._earlier("owner-a", "friday") == 1

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "changes", [{"pairs": 3}, {"eval_freeze": "eval-freeze-0123456789ab.json"}]
)
def test_a_fast_track_run_takes_one_run_and_no_learning_package(changes):
    with pytest.raises(ValidationError):
        fast_track(**changes)


@pytest.mark.parametrize(
    "error_type",
    [
        "EventLoopException:EventStreamError",
        "EventLoopException:EventStreamError:serviceUnavailableException",
        "EventLoopException:EventStreamError:modelStreamErrorException",
        "ModelThrottledException",
        "ServiceUnavailableException",
        "EventLoopException:ThrottlingException",
    ],
)
def test_a_transient_model_error_runs_the_arm_again(service, monkeypatch, error_type):
    monkeypatch.setattr(live, "MODEL_RETRY_PAUSE_SECONDS", 0.3)

    def failed(service_):
        failed_result = runtime_result(service_, "baseline", "", [observation()])
        failed_result.update(status="ERROR", error_type=error_type, answer="")
        return failed_result

    calls = []

    def answer(service_):
        calls.append(1)
        if len(calls) == 1:
            return failed(service_)
        return runtime_result(service_, "baseline", "Ask the owner.", [observation()])

    started = time.monotonic()
    result, sessions, _, _ = run_with_gateway_errors(service, failures=0, answer=answer)
    assert time.monotonic() - started >= 0.3, "the arm ran again without the pause"
    baseline = baseline_of(result)
    assert len(sessions) == 2
    assert baseline["status"] == "COMPLETED"
    [earlier] = baseline["earlier_attempts"]
    assert earlier["error_type"] == error_type
    assert earlier["session_stop"] == "STOPPED"


@pytest.mark.parametrize(
    "error_type",
    [
        "EventLoopException:EventStreamError:validationException",
        "ValidationException",
        "AccessDeniedException",
        "NoLiveObservations",
    ],
)
def test_other_runtime_errors_do_not_run_the_arm_again(service, error_type):
    def answer(service_):
        failed_result = runtime_result(service_, "baseline", "", [observation()])
        failed_result.update(status="ERROR", error_type=error_type, answer="")
        return failed_result

    result, sessions, _, _ = run_with_gateway_errors(service, failures=0, answer=answer)
    baseline = baseline_of(result)
    assert len(sessions) == 1
    assert (baseline["status"], baseline["error_type"]) == ("ERROR", error_type)
    assert "earlier_attempts" not in baseline


def test_a_pairs_two_arms_investigate_at_the_same_time_in_their_recorded_order(service):
    sent, both_in_flight = [], asyncio.Event()

    async def invoke(scenario, arm, skill, token, session_id):
        sent.append(arm)
        if len(sent) == 2:
            both_in_flight.set()
        # Run in turn, the first arm would wait here for ever and the second never be sent.
        await asyncio.wait_for(both_in_flight.wait(), 2)
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    service.invoke, service.review = invoke, passing_review
    result = asyncio.run(finish(service, request()))
    assert [row["status"] for row in result["report"]["rows"]] == ["COMPLETED", "COMPLETED"]
    by_order = sorted(result["report"]["rows"], key=lambda row: row["order"])
    assert sent == [row["arm"] for row in by_order]


def test_an_answer_is_reviewed_while_the_other_arm_still_investigates(service):
    reviewed = threading.Event()

    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            if arm == "skill":
                # The skill arm answers only once the baseline's review has been requested.
                await asyncio.wait_for(asyncio.to_thread(reviewed.wait, 5), 5)
            return runtime_result(service, arm, "Ask the owner.", [observation()])

        def review(rubric, row, judge):
            reviewed.set()
            return completed_review(rubric, judge)

        service.invoke, service.review = invoke, review
        return await finish(service, request())

    result = asyncio.run(exercise())
    assert reviewed.is_set()
    assert [row["failed_reviews"] for row in result["report"]["rows"]] == [0, 0]
    assert result["phase"].startswith("Comparison finished.")


def test_one_arms_gateway_retry_leaves_the_other_arm_alone(service):
    sent = []

    async def invoke(scenario, arm, skill, token, session_id):
        sent.append((arm, session_id))
        if arm == "baseline" and len([item for item in sent if item[0] == "baseline"]) == 1:
            raise RuntimeError("RuntimeHTTPError_502")
        await asyncio.sleep(0.02)
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    service.invoke, service.review = invoke, passing_review
    result = asyncio.run(finish(service, request()))
    rows = {row["arm"]: row for row in result["report"]["rows"]}
    assert [row["status"] for row in rows.values()] == ["COMPLETED", "COMPLETED"]
    assert "earlier_attempts" in rows["baseline"]
    assert "earlier_attempts" not in rows["skill"]
    # Only the baseline's abandoned session was stopped; the skill session ran to its answer.
    [(abandoned, _)] = service.stopped
    assert abandoned == rows["baseline"]["earlier_attempts"][0]["session_id"]


def test_a_failed_arm_does_not_stop_the_other_arm(service):
    async def invoke(scenario, arm, skill, token, session_id):
        if arm == "baseline":
            raise ValueError("The Runtime refused this arm")
        await asyncio.sleep(0.02)
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    service.invoke, service.review = invoke, passing_review
    result = asyncio.run(finish(service, request()))
    rows = {row["arm"]: row for row in result["report"]["rows"]}
    assert (rows["baseline"]["status"], rows["skill"]["status"]) == ("ERROR", "COMPLETED")
    assert rows["skill"]["failed_reviews"] == 0 and rows["skill"]["reviews"]


def test_interrupting_stops_both_arms_sessions_and_records_unknown_usage(service):
    async def exercise():
        async def invoke(scenario, arm, skill, token, session_id):
            await asyncio.Event().wait()  # both arms are still investigating

        service.invoke, service.review = invoke, passing_review
        job = await service.start(request(), "owner-a", CLIENT, "token", "refresh-token")
        await wait_until(
            lambda: all(
                "session_id" in row for row in service.get(job["id"], "owner-a")["report"]["rows"]
            )
        )
        service.tasks[job["id"]].cancel()
        with pytest.raises(asyncio.CancelledError):
            await service.tasks[job["id"]]
        await asyncio.gather(*service.stops)
        return service.get(job["id"], "owner-a")

    result = asyncio.run(exercise())
    rows = result["report"]["rows"]
    assert result["status"] == "INTERRUPTED"
    assert [(row["error_type"], row["usage_unknown"], row["session_stop"]) for row in rows] == [
        ("Cancelled", True, "STOPPED")
    ] * 2
    assert {session for session, _ in service.stopped} == {row["session_id"] for row in rows}


def sent_bodies(monkeypatch, service, **keywords):
    """The JSON the Runtime receives from one real ``invoke`` call."""
    bodies = []

    class RecordingTransport(httpx.MockTransport):
        def __init__(self, socket_options=None, **kwargs):
            def handler(request):
                bodies.append(json.loads(request.content))
                return httpx.Response(200, json={"status": "COMPLETED"})

            super().__init__(handler)

    monkeypatch.setattr(live.httpx, "AsyncHTTPTransport", RecordingTransport)
    for arm in ("baseline", "skill"):
        skill = "# Operating skill" if arm == "skill" else ""
        asyncio.run(
            live.LiveComparisons.invoke(
                service, "friday", arm, skill, "token", str(uuid4()), **keywords
            )
        )
    return bodies


def test_the_runtime_is_told_the_run_start_only_when_there_is_one(monkeypatch, tmp_path):
    service = build_service(monkeypatch, tmp_path)

    bare = sent_bodies(monkeypatch, service)
    bounded = sent_bodies(monkeypatch, service, metrics_since="2026-11-09T15:00:00Z")

    assert all("metrics_since" not in body for body in bare)
    assert [body["metrics_since"] for body in bounded] == ["2026-11-09T15:00:00Z"] * 2
    assert [body["arm"] for body in bounded] == ["baseline", "skill"]


def test_the_live_runs_start_is_read_in_utc_to_the_second(tmp_path):
    started = (datetime.now(UTC) - timedelta(seconds=90)).replace(microsecond=123456)
    expected = started.strftime("%Y-%m-%dT%H:%M:%SZ")
    write_run(tmp_path, live_state(started_at=started.isoformat()))
    assert live.lane_run_started_at(tmp_path, "friday") == expected
    local = started.astimezone(timezone(timedelta(hours=-5)))
    write_run(tmp_path, live_state(started_at=local.isoformat()))
    assert live.lane_run_started_at(tmp_path, "friday") == expected


#: Whether a run's start bounds the agent, by the same states: the run's own readable
#: ``started_at`` is enough, live or not.
BOUNDED_BY_LAST_RUN = {
    "live": True,
    "live-near-the-end": True,
    "stopped": True,
    "no-pids": True,
    "pids-not-a-mapping": True,
    "expired": True,
    "other-run": False,
    "no-run-id": False,
    "naive-start": False,
    "unparsable-start": False,
    "numeric-start": False,
    "missing": False,
    "malformed": False,
    "too-deep": False,
    "not-an-object": False,
    "not-utf8": False,
    "oversized": False,
}


@pytest.mark.parametrize("case", sorted(STATES))
def test_the_start_is_named_when_the_lab_has_a_readable_run_live_or_not(tmp_path, case):
    assert set(BOUNDED_BY_LAST_RUN) == set(STATES)
    build, live_run = STATES[case]
    write_run(tmp_path, live_state())
    state = tmp_path / "02-friday-frenzy" / "live" / RUN / "state.json"
    content = build()
    if content is None:
        state.unlink()
    else:
        state.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())

    run, since, source = live.lane_run_window(tmp_path, "friday")

    assert run == live_run, "only a live run is recorded as the run"
    assert (since is not None) == BOUNDED_BY_LAST_RUN[case]
    assert source == ("live" if live_run else "last" if since else None)


def test_a_run_older_than_a_day_or_archived_by_start_over_bounds_nothing(tmp_path):
    old = datetime.now(UTC) - timedelta(hours=25)
    write_run(tmp_path, live_state(started_at=old.isoformat(), pids={}))
    assert live.lane_run_window(tmp_path, "friday") == (None, None, None)
    recent = datetime.now(UTC) - timedelta(hours=23)
    write_run(tmp_path, live_state(started_at=recent.isoformat(), pids={}))
    assert live.lane_run_window(tmp_path, "friday")[2] == "last"
    # Start over moves the whole live folder, pointer included, to .archive.
    (tmp_path / "02-friday-frenzy" / "live" / "current.txt").unlink()
    assert live.lane_run_window(tmp_path, "friday") == (None, None, None)


def test_every_row_of_a_comparison_is_sent_the_same_run_start(service):
    state = live_state(age=300)
    write_run(service.participant, state)
    sent = []

    async def invoke(scenario, arm, skill, token, session_id, metrics_since=None):
        sent.append((arm, metrics_since))
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    service.invoke, service.review = invoke, passing_review
    result = asyncio.run(finish(service, paired(3)))

    assert result["status"] == "COMPLETE"
    assert len(sent) == 6 and {arm for arm, _ in sent} == {"baseline", "skill"}
    expected = live.aware_instant(state["started_at"]).replace(microsecond=0)
    assert {since for _, since in sent} == {expected.strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert result["report"]["live"]["lane_run_id"] == RUN


def sent_starts(service, payload=None):
    sent = []

    async def invoke(scenario, arm, skill, token, session_id, **keywords):
        sent.append((arm, keywords.get("metrics_since")))
        return runtime_result(service, arm, "Ask the owner.", [observation()])

    service.invoke, service.review = invoke, passing_review
    result = asyncio.run(finish(service, payload or paired(1)))
    return sent, result["report"]["live"]


@pytest.mark.parametrize("ended", ["stopped", "expired"])
def test_a_comparison_after_the_run_ended_is_bounded_from_that_runs_start(service, ended):
    changes = {"pids": {}} if ended == "stopped" else {"age": LIFETIME + 600}
    state = live_state(age=changes.pop("age", 600), **changes)
    write_run(service.participant, state)

    sent, report = sent_starts(service, paired(3))

    expected = live.aware_instant(state["started_at"]).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert len(sent) == 6 and {since for _, since in sent} == {expected}
    assert {arm for arm, _ in sent} == {"baseline", "skill"}
    assert report["lane_run_id"] is None, "an ended run is not recorded as the live run"
    assert report["metrics_since"] == expected


def test_a_live_run_is_recorded_and_bounds_every_row_alike(service):
    state = live_state(age=300)
    write_run(service.participant, state)

    sent, report = sent_starts(service, paired(3))

    expected = live.aware_instant(state["started_at"]).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert {since for _, since in sent} == {expected} and len(sent) == 6
    assert report["lane_run_id"] == RUN and report["metrics_since"] == expected


def test_a_lab_with_no_run_pointer_is_not_bounded_and_the_report_says_null(service):
    sent, report = sent_starts(service)

    assert sent == [("baseline", None), ("skill", None)]
    assert report["metrics_since"] is None and report["lane_run_id"] is None


def test_a_pointer_to_a_state_that_names_another_run_is_not_bounded(service):
    write_run(service.participant, live_state())
    state = service.participant / "02-friday-frenzy" / "live" / RUN / "state.json"
    state.write_text(json.dumps(live_state(run="friday-20260926T080000Z-22222222")))

    sent, report = sent_starts(service)

    assert sent == [("baseline", None), ("skill", None)]
    assert report["metrics_since"] is None


def test_a_start_in_the_future_is_capped_at_now(tmp_path):
    ahead = datetime.now(UTC) + timedelta(hours=2)
    write_run(tmp_path, live_state(started_at=ahead.isoformat()))
    before = datetime.now(UTC).replace(microsecond=0)

    named = live.lane_run_started_at(tmp_path, "friday")

    stamp = datetime.strptime(named, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert before <= stamp <= datetime.now(UTC)


def test_a_start_that_overflows_utc_cannot_fail_the_comparison(tmp_path):
    write_run(tmp_path, live_state(started_at="9999-12-31T23:59:59-05:00"))
    stamp = live.lane_run_started_at(tmp_path, "friday")
    assert stamp is None or stamp <= datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    write_run(tmp_path, live_state(started_at="0001-01-01T00:00:00+05:00"))
    assert live.lane_run_started_at(tmp_path, "friday") is None


def test_a_comparison_pairs_the_run_with_its_own_start_from_one_read(service):
    write_run(service.participant, live_state(age=300))
    reads = []
    real = live.read_participant_file

    def counted(path, limit):
        reads.append(path.name)
        return real(path, limit)

    service.invoke, service.review = answered(service), passing_review
    live.read_participant_file, original = counted, live.read_participant_file
    try:
        asyncio.run(finish(service, paired(1)))
    finally:
        live.read_participant_file = original

    assert reads.count("state.json") == 1


def test_each_comparison_logs_which_of_three_ways_the_agent_is_bounded(service, caplog):
    service.invoke, service.review = answered(service), passing_review
    with caplog.at_level(logging.INFO, logger=live.LOG.name):
        write_run(service.participant, live_state(age=300))
        asyncio.run(finish(service, paired(1), owner="owner-a"))
        write_run(service.participant, live_state(age=300, pids={}))
        asyncio.run(finish(service, paired(1), owner="owner-b"))
        (service.participant / "02-friday-frenzy" / "live" / "current.txt").unlink()
        asyncio.run(finish(service, paired(1), owner="owner-c"))

    lines = [r.getMessage() for r in caplog.records if "metric reads" in r.getMessage()]
    assert len(lines) == 3
    assert "start at the live run's start" in lines[0] and "Z" in lines[0]
    assert "start at the lab's last run (not live)" in lines[1] and "Z" in lines[1]
    assert "not bounded (no run for this lab)" in lines[2]


def test_an_older_runtime_that_refuses_the_run_start_field_is_named_plainly(service):
    write_run(service.participant, live_state())
    calls = []

    async def invoke(scenario, arm, skill, token, session_id, metrics_since=None):
        calls.append(arm)
        raise ValueError(live.RUNTIME_TOO_OLD)

    service.review = passing_review
    service.invoke = invoke
    result = asyncio.run(finish(service, paired(1)))

    rows = result["report"]["rows"]
    assert all(row["status"] == "ERROR" for row in rows)
    assert all(row["refusal"] == live.RUNTIME_TOO_OLD for row in rows)
    assert "older than" in live.RUNTIME_TOO_OLD and "run-start" in live.RUNTIME_TOO_OLD
    assert len(calls) == 2, "an arm is not run again"


def test_a_422_to_the_run_start_is_the_older_runtime_and_other_422s_are_not(monkeypatch, tmp_path):
    service = build_service(monkeypatch, tmp_path)

    def respond(status):
        class Transport(httpx.MockTransport):
            def __init__(self, socket_options=None, **kwargs):
                super().__init__(lambda request: httpx.Response(status, json={"detail": []}))

        monkeypatch.setattr(live.httpx, "AsyncHTTPTransport", Transport)

    respond(422)
    with pytest.raises(ValueError, match="older than"):
        asyncio.run(
            live.LiveComparisons.invoke(
                service,
                "friday",
                "baseline",
                "",
                "t",
                str(uuid4()),
                metrics_since="2026-11-09T15:00:00Z",
            )
        )
    with pytest.raises(RuntimeError, match=r"RuntimeHTTPError_422"):
        asyncio.run(
            live.LiveComparisons.invoke(service, "friday", "baseline", "", "t", str(uuid4()))
        )
    respond(500)
    with pytest.raises(RuntimeError, match=r"RuntimeHTTPError_500"):
        asyncio.run(
            live.LiveComparisons.invoke(
                service,
                "friday",
                "baseline",
                "",
                "t",
                str(uuid4()),
                metrics_since="2026-11-09T15:00:00Z",
            )
        )


def agent_counts(agent):
    keys = ("inputTokens", "calls", "failed_calls", "unknown_calls")
    return tuple(agent[key] for key in keys)


def retried_row(*, earlier, final):
    """A row whose first session was abandoned (``earlier``) and whose retry is ``final``."""
    return {
        "id": "pair-1-baseline",
        "invocation": {},
        "earlier_attempts": earlier,
        **final,
    }


def test_the_usage_summary_totals_each_attempts_reported_usage_once():
    row = retried_row(
        earlier=[{"session_id": "s1", "usage": {"inputTokens": 30}, "usage_unknown": False}],
        final={"status": "COMPLETED", "usage": {"inputTokens": 70}},
    )
    agent = live.usage_summary([row], {})["agent"]
    assert agent_counts(agent) == (100, 2, 1, 0)


def test_a_final_attempt_without_usage_keeps_the_first_attempts_tokens_and_is_one_unknown():
    row = retried_row(
        earlier=[{"session_id": "s1", "usage": {"inputTokens": 30}, "usage_unknown": False}],
        final={"status": "ERROR", "usage_unknown": True},
    )
    agent = live.usage_summary([row], {})["agent"]
    assert agent_counts(agent) == (30, 2, 2, 1)


def test_an_earlier_attempt_recorded_without_usage_stays_unknown_not_zero():
    # The shape before per-attempt usage was kept: no usage and no usage_unknown key.
    row = retried_row(
        earlier=[{"session_id": "s1", "error_type": "RuntimeHTTPError_502"}],
        final={"status": "COMPLETED", "usage": {"inputTokens": 70}},
    )
    agent = live.usage_summary([row], {})["agent"]
    assert agent_counts(agent) == (70, 2, 1, 1)
    flagged = retried_row(
        earlier=[{"session_id": "s1", "usage_unknown": True}],
        final={"status": "COMPLETED", "usage": {"inputTokens": 70}},
    )
    assert live.usage_summary([flagged], {})["agent"] == agent


def test_a_retry_after_a_transient_model_error_totals_both_attempts(service, monkeypatch):
    monkeypatch.setattr(live, "MODEL_RETRY_PAUSE_SECONDS", 0)
    calls = []

    def answer(service_):
        calls.append(1)
        result = runtime_result(service_, "baseline", "Ask the owner.", [observation()])
        if len(calls) == 1:
            result.update(
                status="ERROR",
                error_type="ModelThrottledException",
                answer="",
                usage={"inputTokens": 30},
            )
        else:
            result["usage"] = {"inputTokens": 70}
        return result

    result, _, _, _ = run_with_gateway_errors(service, failures=0, answer=answer)
    agent = result["report"]["usage_summary"]["agent"]
    assert (agent["inputTokens"], agent["calls"]) == (100, 3)
    assert (agent["failed_calls"], agent["unknown_calls"]) == (1, 0)


def test_a_retry_that_fails_before_answering_counts_the_first_attempts_tokens_once(
    service, monkeypatch
):
    """The row's own usage must not still hold the first attempt's tokens after the retry."""
    monkeypatch.setattr(live, "MODEL_RETRY_PAUSE_SECONDS", 0)
    calls = []

    def answer(service_):
        calls.append(1)
        if len(calls) == 1:
            result = runtime_result(service_, "baseline", "Ask the owner.", [observation()])
            result.update(
                status="ERROR",
                error_type="ModelThrottledException",
                answer="",
                usage={"inputTokens": 30},
            )
            return result
        raise TimeoutError("the Runtime did not answer")

    result, _, _, _ = run_with_gateway_errors(service, failures=0, answer=answer)
    agent = result["report"]["usage_summary"]["agent"]
    assert len(calls) == 2
    assert (agent["inputTokens"], agent["calls"], agent["unknown_calls"]) == (30, 3, 1)
