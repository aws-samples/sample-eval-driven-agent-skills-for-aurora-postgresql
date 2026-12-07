"""The participant's latest graded live comparison, reduced to what a take-home kit may hold.

A retained comparison record also holds each agent run's tool observations, trace and session IDs,
the Runtime and cluster ARNs and its image. None of that leaves the host: ``comparison_export``
builds the kit's file field by field from an allow list, never by copying a record and deleting
from it. Text a reviewer or the agent wrote passes through ``scrub`` as well, because an answer
can repeat an identifier it read. ``scrub`` removes the shapes it knows (see ``kit_scrub``); a
name it does not know can remain, which is why the kit tells the participant to read the file.
"""

import json
from pathlib import Path

from kit_scrub import REMOVED, scrub
from plain_names import plain
from workshop_backend.grading_choice import fully_reviewed, newest_first_key
from workshop_backend.workspace_files import Missing, Refused

SCHEMA = "kit-comparison-v1"
SHOWN = {"baseline": "without_skill", "skill": "with_skill"}
_LABELS = Path(__file__).resolve().parents[1] / "labs/check-titles.json"
_TITLES = json.loads(_LABELS.read_text())
UNREADABLE = (KeyError, TypeError, AttributeError, ValueError, IndexError, StopIteration)

__all__ = ["REMOVED", "comparison_export", "comparison_for_kit", "scrub"]


def _current_hash(loop, name):
    try:
        return loop.digest_of(name)
    except (Missing, Refused):
        return None


def _eligible(job, run):
    """Whether ``job`` is a completed, verified live pair of this run with both reviews on both
    answers. Raises one of ``UNREADABLE`` when the record is not shaped like a comparison."""
    report = job["report"]
    live = report["live"]
    rows = report["rows"]
    return bool(
        job.get("status") == "COMPLETE"
        and live.get("verified") is True
        and live["started_at"]
        and (run is None or live.get("lane_run_id") == run)
        and sorted(row["arm"] for row in rows) == ["baseline", "skill"]
        and all(row["status"] == "COMPLETED" for row in rows)
        and fully_reviewed(job)
    )


def _title(lab, check):
    return _TITLES["by_lab"].get(lab, {}).get(check) or _TITLES["titles"].get(check, check)


def _review(review, check):
    found = next(item for item in review["criteria"] if item["id"] == check)
    return {
        "reviewer": review["judge"],
        "grade": found["grade"],
        "reason": scrub(found.get("reason", "")),
        "quotes": [scrub(quote) for quote in found.get("quotes", [])],
    }


def _changed(recorded, current):
    """Whether a file now differs from the one a comparison used; None, meaning unknown, when
    the record or the kit lacks a hash. A missing hash is never read as a match."""
    if recorded is None or current is None:
        return None
    return recorded != current


def _own_rubric(report):
    """Whether the comparison graded with the participant's frozen ``rubric.json``.

    Only a frozen comparison links the freeze (``eval_package``); without one the Runtime graded
    with the lab's standard rubric (``live_comparison.py``, ``rubric_text``), which the
    participant's file is never equal to. Comparing the two would call a rubric "changed" when
    nothing was, so for that case the question has no answer and the file says so.
    """
    return bool(report.get("eval_package"))


def _standing(report, skill, rubric):
    """How well a comparison fits the kit's own files: 2 for a known match, 1 when a hash is
    unknown, 0 for a known difference. A missing hash on either side is unknown, not a match."""
    answers = [_changed(report.get("skill_sha256"), skill)]
    if _own_rubric(report):
        answers.append(_changed(report.get("rubric_sha256"), rubric))
    if any(answer is True for answer in answers):
        return 0
    return 1 if any(answer is None for answer in answers) else 2


def comparison_export(loop, report):
    """The kit's ``evidence/comparison.json``, built only from the fields listed here.

    Args:
        loop: The participant's ``EvalLoop``.
        report: A comparison report ``comparison_for_kit`` chose.

    Returns:
        A JSON-ready dict: the comparison's ID, start time and agent model, the hashes of the
        skill and rubric it used and whether the kit's own files differ, each of the seven checks
        with each run's agreed result and both reviewers' grade, reason and quotes, and the two
        final answers.

    Raises:
        UNREADABLE: The report lacks a field or a criterion the export needs.
    """
    rows = {SHOWN[row["arm"]]: row for row in report["rows"]}
    checks = [
        {
            "id": check,
            "title": _title(loop.lab, check),
            "runs": {
                run: {
                    "agreed_result": row["grades"][check],
                    "reviews": [_review(review, check) for review in row["reviews"]],
                }
                for run, row in rows.items()
            },
        }
        for check in rows["with_skill"]["grades"]
    ]
    skill, rubric = report.get("skill_sha256"), report.get("rubric_sha256")
    own = _own_rubric(report)
    return plain(
        {
            "schema_version": SCHEMA,
            "lab": loop.lab,
            "comparison_id": report["comparison_id"],
            "started_at": report["live"]["started_at"],
            "model_id": report.get("model_id"),
            "skill_sha256": skill,
            "rubric_sha256": rubric,
            "skill_changed_since_comparison": _changed(skill, _current_hash(loop, "SKILL.md")),
            "rubric_source": "your_frozen_rubric" if own else "lab_standard_rubric",
            "rubric_changed_since_comparison": (
                _changed(rubric, _current_hash(loop, "rubric.json")) if own else None
            ),
            "checks": checks,
            "answers": {run: scrub(row["answer"]) for run, row in rows.items()},
        },
        loop.lab,
    )


def _unreadable(skipped, record, error):
    skipped.append({"record": record, "reason": scrub(f"{type(error).__name__}: {error}")})


def comparison_for_kit(loop):
    """The export of the lab's best graded comparison, and the records that were skipped.

    A comparison counts when it is a completed, verified live pair of the lab's current run with
    both reviews on both answers. Of those, the newest that is known to have used the kit's own
    ``SKILL.md`` (and, when graded with the participant's frozen rubric, ``rubric.json``) is
    chosen: its file describes the skill the kit holds. Next best is one whose hashes are
    unknown, then one known to differ. The file says which, with ``true``, ``false`` or ``null``
    (unknown), so the participant is not shown an old result as the current one. The rubric
    freeze is not needed.

    A record that cannot be read, or from which the file cannot be built, is skipped and listed
    with its reason: one damaged record never stops an export.

    Returns:
        ``(export, skipped)``: the file's content or None, and a list of
        ``{"record": ..., "reason": ...}``.
    """
    skipped = []
    run = loop.current_run_id()
    skill, rubric = _current_hash(loop, "SKILL.md"), _current_hash(loop, "rubric.json")
    candidates = []
    for job in loop.comparison_jobs(skipped=skipped):
        name = str(job.get("id", "?")) if isinstance(job, dict) else "?"
        try:
            if _eligible(job, run):
                standing = _standing(job["report"], skill, rubric)
                candidates.append((standing, newest_first_key(job), job))
        except UNREADABLE as error:
            _unreadable(skipped, name, error)
    for _, _, job in sorted(candidates, key=lambda item: item[:2], reverse=True):
        try:
            return comparison_export(loop, job["report"]), skipped
        except UNREADABLE as error:
            _unreadable(skipped, str(job.get("id", "?")), error)
    return None, skipped
