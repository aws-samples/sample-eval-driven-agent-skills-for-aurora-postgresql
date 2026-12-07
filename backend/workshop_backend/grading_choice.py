"""Which retained comparison ``loop <lab> grade`` grades: one rule for the terminal and the page.

``workshop/exercises/eval_loop.py`` takes its verified pairs from ``verified_pair`` and its
grading target from ``choose``; the retained list calls ``choose`` too and says, for each
comparison, whether ``grade`` would take it and why not. A comparison is a candidate when it used
the current freeze, ran on the lab's current run, and is one complete, verified pair of the
current ``SKILL.md`` and rubric. Of the candidates ``grade`` takes the newest with both reviews
on both answers.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workshop_backend.judging import JUDGES


def reviewers(row: dict[str, Any]) -> int:
    """How many different AI reviewers kept a valid review of this answer."""
    return len({review.get("judge") for review in row.get("reviews", [])})


def fully_reviewed(job: dict[str, Any]) -> bool:
    """Whether both AI reviewers kept a review of every answer in ``job``."""
    return all(reviewers(row) >= len(JUDGES) for row in job["report"]["rows"])


def uses_freeze(job: dict[str, Any], package: dict[str, Any]) -> bool:
    """Whether ``job`` ran with the package frozen now."""
    linked = job["report"].get("eval_package", {})
    return bool(linked.get("sha256") == package["sha256"] and linked.get("file") == package["file"])


def _live_pair(job: dict[str, Any]) -> bool:
    """Whether ``job`` is one complete, live-verified pair with both answers completed."""
    report = job["report"]
    live = report.get("live", {})
    return not (
        job["status"] != "COMPLETE"
        or report.get("pairs") != 1
        or live.get("revision_check") != "MATCH"
        or live.get("verified") is not True
        or not live.get("lane_run_id")
        or len(report.get("rows", [])) != 2
        or {r.get("arm") for r in report["rows"]} != {"baseline", "skill"}
        or any(r.get("status") != "COMPLETED" for r in report["rows"])
    )


def verified_pair(job: dict[str, Any], package: dict[str, Any], skill_sha256: str) -> bool:
    """Whether ``job`` is one complete, verified pair of the current skill and rubric."""
    report = job["report"]
    rubric = hashlib.sha256(package["rubric_source"].encode()).hexdigest()
    return (
        _live_pair(job)
        and report.get("skill_sha256") == skill_sha256
        and report.get("rubric_sha256") == rubric
    )


def skip_reason(
    job: dict[str, Any], package: dict[str, Any], skill_sha256: str, run: str | None
) -> str | None:
    """Why ``grade`` leaves ``job`` out, or None when it is a candidate it could take."""
    report = job["report"]
    if not uses_freeze(job, package):
        return "another_freeze"
    if run is not None and report.get("live", {}).get("lane_run_id") != run:
        return "another_run"
    if not _live_pair(job):
        return "not_verified"
    if report.get("skill_sha256") != skill_sha256:
        return "another_skill"
    if report.get("rubric_sha256") != hashlib.sha256(package["rubric_source"].encode()).hexdigest():
        return "another_rubric"
    if not fully_reviewed(job):
        return "missing_review"
    return None


def newest_first_key(job: dict[str, Any]) -> tuple[str, str]:
    """Orders jobs by when they started, then by ID, so two that started at one instant tie-break
    the same way for the terminal and the list."""
    return job["report"]["live"]["started_at"], str(job.get("id", ""))


@dataclass(frozen=True)
class Choice:
    """The comparison ``grade`` takes (None when none qualifies) and each one's skip reason."""

    target: str | None
    skipped: dict[str, str | None]


def choose(
    jobs: list[dict[str, Any]],
    *,
    package: dict[str, Any],
    skill_sha256: str,
    run: str | None,
) -> Choice:
    """The newest comparison ``loop <lab> grade`` grades without ``--comparison``.

    Args:
        jobs: The lab's retained jobs, each with ``id``, ``status`` and ``report``.
        package: The current freeze, as ``load_package`` returns it.
        skill_sha256: The digest of the participant's ``SKILL.md`` now.
        run: The lab's current run, or None when it has none.
    """
    reasons = {job["id"]: skip_reason(job, package, skill_sha256, run) for job in jobs}
    open_ = [job for job in jobs if reasons[job["id"]] is None]
    best = max(open_, key=newest_first_key, default=None)
    return Choice(best["id"] if best else None, reasons)


def workspace_facts(root: Path, lab: str) -> dict[str, Any] | None:
    """What ``choose`` needs from the participant's workspace, or None when ``grade`` would
    refuse every comparison for the freeze itself: no freeze, or one that no longer matches the
    rubric files, the captured data, the capture's run, or the engine that wrote it.

    The freeze is judged by ``EvalLoop.frozen``, the very check ``grade`` makes, on what is on
    disk now, not by the view ``loop`` last wrote. Every participant file is read without
    following a link.
    """
    from workshop_backend.workspace_files import Missing, Refused

    try:
        loop = _eval_loop(root, lab)
        package = loop.frozen()
        skill = loop.digest_of("SKILL.md")
        run = loop.current_run_id()
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        RecursionError,
        MemoryError,
        Missing,
        Refused,
    ):
        return None
    return {"package": package, "skill_sha256": skill, "run": run}


def _eval_loop(root: Path, lab: str) -> Any:
    """The terminal's own ``EvalLoop`` for ``lab`` in the workspace at ``root``."""
    import sys

    exercises = str(Path(__file__).resolve().parents[2] / "workshop" / "exercises")
    if exercises not in sys.path:
        sys.path.insert(0, exercises)
    import eval_loop  # type: ignore[import-not-found]  # a workshop script, on sys.path above

    return eval_loop.EvalLoop(root, lab)
