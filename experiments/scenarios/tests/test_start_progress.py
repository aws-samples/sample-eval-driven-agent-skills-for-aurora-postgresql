"""The Start incident record: stages in order, conditions as last observed, the lab's decision."""

from __future__ import annotations

import pytest

from workshop.live import start_progress as progress


def test_stages_record_when_they_began_and_ended_with_what_they_observed():
    state: dict = {}
    progress.begin(state, "healthy", "2026-10-08T10:00:00+00:00")
    progress.finish(state, "healthy", "2026-10-08T10:01:00+00:00", {"committed": 1200})
    progress.begin(state, "symptoms", "2026-10-08T10:01:05+00:00", limit_seconds=240)
    record = state[progress.KEY]
    assert [stage["id"] for stage in record["stages"]] == ["healthy", "symptoms"]
    assert record["stages"][0]["finished_at"] == "2026-10-08T10:01:00+00:00"
    assert record["stages"][0]["observed"] == {"committed": 1200}
    assert record["stages"][1]["finished_at"] is None
    assert record["stages"][1]["limit_seconds"] == 240
    assert record["observed_at"] == "2026-10-08T10:01:05+00:00"
    assert record["outcome"] is None


def test_a_reading_replaces_the_last_one_and_keeps_unknown_conditions_unknown():
    state: dict = {}
    progress.begin(state, "symptoms", "2026-10-08T10:00:00+00:00", limit_seconds=240)
    progress.watch(
        state,
        "symptoms",
        "2026-10-08T10:00:15+00:00",
        {"pinning": (None, {"samples": 0}), "failures": (False, {"checkouts": 4, "failed": 1})},
    )
    progress.watch(
        state,
        "symptoms",
        "2026-10-08T10:00:30+00:00",
        {"pinning": (True, {"samples": 2}), "failures": (False, {"checkouts": 20, "failed": 19})},
    )
    stage = state[progress.KEY]["stages"][0]
    assert stage["conditions"] == [
        {"id": "pinning", "met": True, "observed": {"samples": 2}},
        {"id": "failures", "met": False, "observed": {"checkouts": 20, "failed": 19}},
    ]
    assert state[progress.KEY]["observed_at"] == "2026-10-08T10:00:30+00:00"


@pytest.mark.parametrize(
    ("established", "outcome"), [(True, "established"), (False, "not_established")]
)
def test_the_outcome_copies_the_labs_own_decision(established, outcome):
    state: dict = {}
    progress.begin(state, "symptoms", "2026-10-08T10:00:00+00:00", limit_seconds=240)
    progress.conclude(state, "symptoms", "2026-10-08T10:04:00+00:00", established=established)
    assert state[progress.KEY]["outcome"] == outcome
    assert state[progress.KEY]["stages"][0]["finished_at"] == "2026-10-08T10:04:00+00:00"


def test_a_stage_that_never_began_cannot_be_finished():
    with pytest.raises(KeyError, match="has not begun"):
        progress.finish({}, "symptoms", "2026-10-08T10:00:00+00:00")


def test_an_interrupted_start_ends_its_open_stage_not_established():
    state: dict = {}
    progress.begin(state, "release", "2026-10-08T10:00:00+00:00")
    progress.abandon(state, "2026-10-08T10:00:09+00:00")
    record = state[progress.KEY]
    assert record["outcome"] == "not_established"
    assert record["stages"][0]["finished_at"] == "2026-10-08T10:00:09+00:00"


def test_abandon_keeps_a_decision_already_made_and_ignores_a_run_without_a_record():
    state: dict = {}
    progress.begin(state, "symptoms", "2026-10-08T10:00:00+00:00", limit_seconds=240)
    progress.conclude(state, "symptoms", "2026-10-08T10:02:00+00:00", established=True)
    progress.abandon(state, "2026-10-08T10:03:00+00:00")
    assert state[progress.KEY]["outcome"] == "established"
    empty: dict = {}
    progress.abandon(empty, "2026-10-08T10:03:00+00:00")
    assert empty == {}


@pytest.mark.parametrize("outcome", ["abandoned", "not established"])
def test_a_retry_starts_a_record_of_its_own(outcome):
    state: dict = {}
    progress.begin(state, "delivering", "2026-10-08T10:00:00+00:00")
    if outcome == "abandoned":
        progress.abandon(state, "2026-10-08T10:00:05+00:00")
    else:
        progress.conclude(state, "delivering", "2026-10-08T10:00:05+00:00", established=False)
    progress.begin(state, "delivering", "2026-10-08T10:05:00+00:00")
    record = state[progress.KEY]
    assert record["outcome"] is None, "a retry in progress is not a failed start"
    assert [stage["started_at"] for stage in record["stages"]] == ["2026-10-08T10:05:00+00:00"]
    progress.finish(state, "delivering", "2026-10-08T10:05:01+00:00")
    progress.begin(state, "symptoms", "2026-10-08T10:05:01+00:00")
    progress.conclude(state, "symptoms", "2026-10-08T10:06:00+00:00", established=True)
    assert [stage["id"] for stage in record["stages"]] == ["delivering", "symptoms"]
    assert all(stage["finished_at"] for stage in record["stages"])
