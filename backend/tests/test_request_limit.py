"""Process-local admission limits used by the current AgentEats HTTP paths."""

import pytest
from workshop_backend.request_limit import (
    PartitionedRequestLimiter,
    RequestLimited,
    RequestLimiter,
)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def limiter(*, concurrent: int = 2, per_minute: int = 3):
    clock = Clock()
    return (
        RequestLimiter(
            label="test",
            max_concurrent=concurrent,
            max_per_minute=per_minute,
            clock=clock,
        ),
        clock,
    )


def partitioned_limiter(
    *,
    global_concurrent: int = 4,
    global_per_minute: int = 120,
    subject_concurrent: int = 2,
    subject_per_minute: int = 30,
    max_subjects: int = 1024,
):
    clock = Clock()
    return (
        PartitionedRequestLimiter(
            label="test",
            global_max_concurrent=global_concurrent,
            global_max_per_minute=global_per_minute,
            subject_max_concurrent=subject_concurrent,
            subject_max_per_minute=subject_per_minute,
            max_subjects=max_subjects,
            clock=clock,
        ),
        clock,
    )


def test_concurrency_is_bounded_and_release_returns_the_slot() -> None:
    subject, _ = limiter(concurrent=1, per_minute=0)
    subject.acquire()
    with pytest.raises(RequestLimited, match="concurrent"):
        subject.acquire()
    subject.release()
    subject.acquire()
    assert subject.active == 1


def test_sliding_rate_limit_has_an_actionable_retry_after() -> None:
    subject, clock = limiter(concurrent=0, per_minute=1)
    subject.acquire()
    subject.release()
    with pytest.raises(RequestLimited) as refused:
        subject.acquire()
    assert refused.value.retry_after is not None
    clock.now += refused.value.retry_after
    subject.acquire()


def test_zero_disables_each_limit_and_negative_values_are_rejected() -> None:
    subject, _ = limiter(concurrent=0, per_minute=0)
    for _ in range(100):
        subject.acquire()
    assert subject.active == 100
    with pytest.raises(ValueError, match="non-negative"):
        RequestLimiter(label="bad", max_concurrent=-1, max_per_minute=1)


def test_partitioned_rate_limits_isolate_callers() -> None:
    subject, _ = partitioned_limiter(
        global_concurrent=0,
        global_per_minute=0,
        subject_concurrent=0,
        subject_per_minute=2,
    )
    for _ in range(2):
        subject.acquire("caller-a")
        subject.release("caller-a")

    with pytest.raises(RequestLimited, match="caller"):
        subject.acquire("caller-a")

    subject.acquire("caller-b")
    assert subject.active_for("caller-b") == 1


def test_partitioned_global_rate_limit_caps_aggregate_starts() -> None:
    subject, _ = partitioned_limiter(
        global_concurrent=0,
        global_per_minute=2,
        subject_concurrent=0,
        subject_per_minute=0,
    )
    for caller in ("caller-a", "caller-b"):
        subject.acquire(caller)
        subject.release(caller)

    with pytest.raises(RequestLimited, match="overall"):
        subject.acquire("caller-c")


def test_partitioned_global_rejections_do_not_allocate_caller_buckets() -> None:
    subject, _ = partitioned_limiter(
        global_concurrent=0,
        global_per_minute=1,
        subject_concurrent=0,
        subject_per_minute=10,
    )
    subject.acquire("caller-a")
    subject.release("caller-a")

    for caller in ("caller-b", "caller-c"):
        with pytest.raises(RequestLimited, match="overall"):
            subject.acquire(caller)

    assert subject.subject_count == 1


def test_partitioned_concurrency_enforces_caller_then_global_bounds() -> None:
    subject, _ = partitioned_limiter(
        global_concurrent=2,
        global_per_minute=0,
        subject_concurrent=1,
        subject_per_minute=0,
    )
    subject.acquire("caller-a")
    with pytest.raises(RequestLimited, match="caller"):
        subject.acquire("caller-a")

    subject.acquire("caller-b")
    with pytest.raises(RequestLimited, match="overall"):
        subject.acquire("caller-c")

    subject.release("caller-a")
    subject.acquire("caller-c")
    assert subject.active == 2


def test_partitioned_retry_after_tracks_the_expiring_caller_window() -> None:
    subject, clock = partitioned_limiter(
        global_concurrent=0,
        global_per_minute=0,
        subject_concurrent=0,
        subject_per_minute=1,
    )
    subject.acquire("caller-a")
    subject.release("caller-a")

    with pytest.raises(RequestLimited) as refused:
        subject.acquire("caller-a")

    assert refused.value.retry_after is not None
    clock.now += refused.value.retry_after
    subject.acquire("caller-a")


def test_partitioned_subject_registry_is_bounded_and_expired() -> None:
    subject, clock = partitioned_limiter(
        global_concurrent=0,
        global_per_minute=0,
        subject_concurrent=0,
        subject_per_minute=1,
        max_subjects=1,
    )
    subject.acquire("caller-a")
    subject.release("caller-a")

    with pytest.raises(RequestLimited, match="distinct"):
        subject.acquire("caller-b")

    clock.now += subject.WINDOW_SECONDS + 1
    subject.acquire("caller-b")
    assert subject.subject_count == 1


def test_partitioned_subject_registry_retry_covers_the_last_retained_start() -> None:
    subject, clock = partitioned_limiter(
        global_concurrent=0,
        global_per_minute=0,
        subject_concurrent=0,
        subject_per_minute=2,
        max_subjects=1,
    )
    subject.acquire("caller-a")
    subject.release("caller-a")
    clock.now += subject.WINDOW_SECONDS - 1
    subject.acquire("caller-a")
    subject.release("caller-a")

    with pytest.raises(RequestLimited, match="distinct") as refused:
        subject.acquire("caller-b")

    assert refused.value.retry_after is not None
    clock.now += refused.value.retry_after
    subject.acquire("caller-b")


def test_partitioned_subject_registry_is_unused_when_caller_limits_are_disabled() -> None:
    subject, _ = partitioned_limiter(
        global_concurrent=0,
        global_per_minute=0,
        subject_concurrent=0,
        subject_per_minute=0,
        max_subjects=1,
    )
    for index in range(100):
        caller = f"caller-{index}"
        subject.acquire(caller)
        subject.release(caller)

    assert subject.subject_count == 0
    assert subject.active == 0


@pytest.mark.parametrize(
    (
        "global_max_concurrent",
        "global_max_per_minute",
        "subject_max_concurrent",
        "subject_max_per_minute",
        "max_subjects",
    ),
    [
        (-1, 1, 1, 1, 1),
        (1, -1, 1, 1, 1),
        (1, 1, -1, 1, 1),
        (1, 1, 1, -1, 1),
        (1, 1, 1, 1, 0),
    ],
)
def test_partitioned_limits_reject_invalid_configuration(
    global_max_concurrent: int,
    global_max_per_minute: int,
    subject_max_concurrent: int,
    subject_max_per_minute: int,
    max_subjects: int,
) -> None:
    with pytest.raises(ValueError):
        PartitionedRequestLimiter(
            label="bad",
            global_max_concurrent=global_max_concurrent,
            global_max_per_minute=global_max_per_minute,
            subject_max_concurrent=subject_max_concurrent,
            subject_max_per_minute=subject_max_per_minute,
            max_subjects=max_subjects,
        )
