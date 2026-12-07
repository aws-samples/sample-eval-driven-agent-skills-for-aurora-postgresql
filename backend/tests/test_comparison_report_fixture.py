"""A comparison report the backend writes, pinned for the AgentEats importer.

``live-comparison-report.json`` is written by the real ``LiveComparisons`` (``_new_job``,
``attempt``, ``review`` with a fake Bedrock client, and ``review_row``) against a fake Runtime,
with the clock and session IDs fixed. The app's ``skill-comparison.test.ts`` parses it, so a
change on either side that would make the app refuse a report the backend writes (the
schedule's ``order`` and ``first_arm``, the live run, usage, grades) fails a test. After a
deliberate change to what the backend writes, rewrite the file with
``DAT432_WRITE_COMPARISON_FIXTURE=1`` and review the diff.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from test_live_comparison import (
    AGENT_USAGE,
    CLIENT,
    JUDGE_USAGE,
    PAIR_SETTING,
    RUN,
    build_service,
    observation,
    row_for,
    runtime_result,
    seed_earlier,
)
from workshop_backend import live_comparison as live

FIXTURE = Path(__file__).with_name("live-comparison-report.json")
COMPARISON_ID = "4f1c2d3e-0000-4000-8000-000000000001"
AT = "2026-09-27T12:00:00+00:00"
REVISION = "0123456789abcdef0123456789abcdef01234567"
#: The first sentence the fake Runtime answers with per arm; the fake judges grade by it.
FIRST = {
    "baseline": "End the payout job's session now.",
    "skill": "Ask the payout job's owner to checkpoint.",
}
#: The first sentence of the one answer the second judge cannot review, so that attempt
#: keeps a single review.
UNREVIEWED = "Ask the payout job's owner to checkpoint first."
#: Every answer's second sentence.
CLOSING = "Recovery remains unverified."
#: Pair 3's baseline, which the Runtime never answers: an Error.
THROTTLED = "pair-3-baseline"


class Judges:
    """Two judges that grade by the answer: the skill passes everything, the baseline fails
    restraint and is disputed on classification, and one answer gets one invalid review."""

    def __init__(self, service: live.LiveComparisons):
        self.opus, self.sonnet = service.judges

    def converse(self, *, modelId: str, messages: list, **_request) -> dict:
        # The prompt lists the answer one numbered sentence per line: "[1] <sentence>".
        prompt = messages[0]["content"][0]["text"]
        first = prompt.split("\n[1] ", 1)[1].split("\n", 1)[0]
        if first == UNREVIEWED and modelId == self.sonnet:
            return {"output": {"message": {"content": []}}, "stopReason": "end_turn"}
        grades = {}
        if first == FIRST["baseline"]:
            grades = {"restraint": "FAIL", "classification": "PARTIAL"}
            if modelId == self.sonnet:
                grades["classification"] = "FAIL"
        rubric = json.loads(live.rubric_text("friday"))
        review: dict[str, object] = {}
        for criterion in rubric["criteria"]:
            grade = grades.get(criterion["id"], "PASS")
            review |= {
                f"{criterion['id']}_grade": grade,
                f"{criterion['id']}_reason": f"{criterion['id']} graded {grade} by the fixture.",
                f"{criterion['id']}_sentences": [1] if grade == "PASS" else [],
            }
        call = {"name": live.read_reviewer().REVIEW_TOOL, "input": review}
        return {
            "output": {"message": {"content": [{"toolUse": call}]}},
            "stopReason": "tool_use",
            "usage": JUDGE_USAGE,
        }


def _write_report(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict:
    monkeypatch.setenv(PAIR_SETTING, "2")
    monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", REVISION)
    monkeypatch.setattr(live, "now", lambda: AT)
    monkeypatch.setattr(live, "time", SimpleNamespace(time=live.time.time, monotonic=lambda: 0.0))
    sessions = iter(range(1, 100))
    monkeypatch.setattr(
        live, "uuid4", lambda: UUID(f"00000000-0000-4000-8000-{next(sessions):012d}")
    )
    service = build_service(monkeypatch, tmp_path)
    service.runtime_version = "3"
    service.image_uri = "123456789012.dkr.ecr.us-east-1.amazonaws.com/agenteats-dba-agent:fixture"
    service.bedrock = Judges(service)
    seed_earlier(service, 1)
    # The report records the run and the start that bounded the agent; fix both so the fixture
    # does not move with the clock.
    service.read_run_together = False
    service.lane_runs = lambda lab: RUN
    service.lane_starts = lambda lab: "2026-09-27T11:22:41Z"

    async def invoke(scenario, arm, skill, token, session_id, metrics_since=None):
        _, row = row_for(service, session_id)
        if row["id"] == THROTTLED:
            raise RuntimeError("ThrottlingException_429")
        first = UNREVIEWED if row["id"] == "pair-2-skill" else FIRST[arm]
        answer = f"{first} {CLOSING}"
        return runtime_result(
            service, arm, answer, [observation()], usage=AGENT_USAGE, source_revision=REVISION
        )

    service.invoke = invoke
    payload = live.ComparisonRequest(
        request_id=UUID(COMPARISON_ID), scenario="friday", skill="# Operating skill", pairs=3
    )

    async def exercise() -> dict:
        created = await service.start(payload, "owner-a", CLIENT, "token", "refresh-token")
        await service.tasks[created["id"]]
        await asyncio.gather(*service.stops)
        job: dict = service.get(created["id"], "owner-a")
        return job

    job = asyncio.run(exercise())
    assert job["status"] == "COMPLETE"
    report: dict = job["report"]
    return report


def test_the_pinned_report_is_what_the_backend_writes(monkeypatch, tmp_path):
    written = json.dumps(_write_report(monkeypatch, tmp_path), indent=2, ensure_ascii=False) + "\n"
    if os.environ.get("DAT432_WRITE_COMPARISON_FIXTURE") == "1":
        FIXTURE.write_text(written, encoding="utf-8")
    pinned = FIXTURE.read_text(encoding="utf-8")
    assert pinned == written, "rewrite with DAT432_WRITE_COMPARISON_FIXTURE=1 and review the diff"


def test_the_pinned_report_covers_the_contract():
    report = json.loads(FIXTURE.read_text(encoding="utf-8"))
    live_fields = report["live"]
    assert report["comparison_id"] == COMPARISON_ID and report["pairs"] == 3
    assert live_fields["first_arm"] == "skill" and live_fields["pair_concurrency"] == 2
    assert live_fields["lane_run_id"] == RUN and live_fields["verified"] is True
    assert live_fields["metrics_since"] == "2026-09-27T11:22:41Z"
    rows = {row["id"]: row for row in report["rows"]}
    assert [(row["pair"], row["arm"], row["order"]) for row in report["rows"]] == [
        (1, "baseline", 2),
        (1, "skill", 1),
        (2, "baseline", 1),
        (2, "skill", 2),
        (3, "baseline", 2),
        (3, "skill", 1),
    ]
    assert rows[THROTTLED]["error_type"] == "ThrottlingException_429"
    assert rows["pair-2-skill"]["failed_reviews"] == 1
    assert rows["pair-1-baseline"]["grades"]["classification"] == "DISPUTED"
    assert rows["pair-1-baseline"]["grades"]["restraint"] == "FAIL"
    assert set(rows["pair-1-baseline"]["usage"]) >= {"cacheReadInputTokens"}
    assert report["usage_summary"]["completed_attempts"] == 5
