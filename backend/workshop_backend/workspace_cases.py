"""Practice cases and the newest ``check`` and ``submit`` results, read only, for verified sign-in.

``GET /agenteats/workspace/<lab>/cases`` lists the lab's cases as ``inspect <lab>`` prints
them, and ``GET .../cases/<name>`` answers one case's record as ``inspect <lab> --case NAME``
prints it. Both call the very functions the CLI calls (``workshop/exercises/cases.py``,
loaded by path as the other workshop modules are), so a case reads the same in the terminal
and in the app. ``GET .../check-results`` answers the newest ``result-practice-*.json`` that
``check`` wrote, and under ``submit`` the newest ``result-regression-*.json`` that ``submit``
wrote (null before one exists): each case's verdict and, for a case the participant's recovery
check got wrong, a plain hint from ``workshop/exercises/case-hints.json``. ``submit`` writes a
practice result first, so a failing regression case is shown beside it, not behind it. No route
runs the participant's code, opens a database session, takes a lock or calls a model; each reads files
through the same confined, link-refusing primitives as the other loaders.
"""

from __future__ import annotations

import functools
import json
import os
import re
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from workshop_backend.auth import require_api_key
from workshop_backend.live_comparison import LANE_LAB_FOLDER, SHA256, aware_instant
from workshop_backend.workspace_files import (
    EVALUATOR,
    LABS,
    REPO,
    Linked,
    Missing,
    Refused,
    answer,
    directory,
    module_at,
    parsed_json,
    read_file,
    sha256_or_none,
    verified_participant,
)

CASES = REPO / "workshop/exercises/cases.py"
HINTS = REPO / "workshop/exercises/case-hints.json"
RESULT_NAMES = {
    suite: re.compile(rf"result-{suite}-[0-9a-f]{{12}}\.json")
    for suite in ("practice", "regression")
}
#: ``cases.py`` names start lower case; a few go on with capitals (``payment_currency_EUR``).
CASE_NAME = re.compile(r"[a-z][A-Za-z0-9_]{0,63}")
#: ``gate.run_suite`` writes at most 30 short rows; a larger file is not one of its results.
MAX_RESULT_BYTES = 65_536
MAX_EVALUATOR_BYTES = 1_048_576
#: The longest error or value kept from an authored check, in characters.
MAX_TEXT = 300
ERROR_HINT = (
    "Your check raised an error or ran out of time on this case, so it gave no answer. Read the "
    "error, then open the case to see the record your code was given."
)
NOT_BOOL_HINT = (
    "Your check must return exactly True or False. Make every path end in a True or False."
)
ACCEPTED_HINT = (
    "Your check said yes to a record that must be rejected. Open the case to see which part of "
    "the record is wrong, then require its opposite."
)
REJECTED_HINT = (
    "Your check said no to a record that must be accepted. Open the case to see what it holds, "
    "then loosen the clause that refused it."
)


@functools.cache
def cases_module() -> ModuleType:
    """``workshop/exercises/cases.py``: authored data only, no lane or backend imports."""
    return module_at(CASES, "workshop_exercises_cases")


@functools.cache
def hint_table() -> dict[str, dict[str, str]]:
    """The hint for each practice case, by lab and case name, and those every lab shares."""
    table: dict[str, dict[str, str]] = json.loads(HINTS.read_text(encoding="utf-8"))
    return table


def hint_for(lab: str, outcome: dict[str, Any]) -> str | None:
    """A plain hint for a case the participant's check got wrong; None when it got it right.

    A case with an error or a value that is not a bool gets a general hint about that. Any
    other wrong answer gets the case's own hint, or the general one for its direction.
    """
    if outcome["passed"]:
        return None
    if "error" in outcome:
        return ERROR_HINT
    if outcome.get("actual") not in ("True", "False"):
        return NOT_BOOL_HINT
    table = hint_table()
    specific = table.get(lab, {}).get(outcome["case"]) or table["shared"].get(outcome["case"])
    if specific:
        return specific
    return ACCEPTED_HINT if outcome["expected"] is False else REJECTED_HINT


def listing_body(root: Path, lab: str) -> dict[str, Any]:
    """Every case's name, suite and expected verdict, as ``inspect <lab>`` lists them."""
    return {"lab": lab, "cases": cases_module().listing(lab)}


def case_body(lab: str, name: str) -> dict[str, Any]:
    """One case with its evidence, as ``inspect <lab> --case NAME`` prints it.

    Raises:
        Missing: The lab has no case of that name.
    """
    found = cases_module().case_named(lab, name)
    if found is None:
        raise Missing
    return {"lab": lab, **found}


def clipped(value: object) -> str:
    """An authored check's text kept to one bounded line."""
    return " ".join(str(value).split())[:MAX_TEXT]


def outcome_row(lab: str, row: object) -> dict[str, Any] | None:
    """One outcome of a result file in the answer's shape, or None when it is not one."""
    if not isinstance(row, dict) or not isinstance(row.get("case"), str):
        return None
    if not CASE_NAME.fullmatch(row["case"]) or not isinstance(row.get("passed"), bool):
        return None
    if not isinstance(row.get("expected"), bool):
        return None
    shaped: dict[str, Any] = {
        "case": row["case"],
        "expected": row["expected"],
        "passed": row["passed"],
    }
    if "actual" in row:
        shaped["actual"] = clipped(row["actual"])
    if "error" in row:
        shaped["error"] = clipped(row["error"])
    shaped["hint"] = hint_for(lab, shaped)
    return shaped


def newest_result(folder: int, suite: str) -> tuple[str, datetime, dict[str, Any]] | None:
    """The newest usable ``result-<suite>-*.json`` by its own ``completed_at``.

    A result that does not parse, is not an object or lacks a timezone-aware ``completed_at``
    is skipped, as is one with another name: ``write_json`` links a result into place before
    it removes the temporary name.

    Raises:
        Refused: The folder cannot be listed.
    """
    try:
        names = sorted(name for name in os.listdir(folder) if RESULT_NAMES[suite].fullmatch(name))
    except OSError:
        raise Refused from None
    best: tuple[datetime, str, dict[str, Any]] | None = None
    for name in names:
        try:
            data, _ = read_file(folder, name, MAX_RESULT_BYTES)
            record = parsed_json(data)
        except (Missing, Linked, ValueError):
            continue
        completed = aware_instant(record.get("completed_at")) if isinstance(record, dict) else None
        if completed is not None and (best is None or (completed, name) > best[:2]):
            best = (completed, name, record)
    return (best[1], best[0], best[2]) if best else None


def result_body(
    lab: str, found: tuple[str, datetime, dict[str, Any]], current: str | None
) -> dict[str, Any]:
    """One result file's verdicts, and whether it tested the evaluator on disk now.

    Raises:
        Refused: No row of the result is usable, or it is another lab's.
    """
    name, completed, record = found
    outcomes = [row for item in record.get("outcomes", []) if (row := outcome_row(lab, item))]
    artifacts = record.get("artifacts")
    tested = artifacts.get(EVALUATOR) if isinstance(artifacts, dict) else None
    tested = tested if isinstance(tested, str) and SHA256.fullmatch(tested) else None
    if not outcomes or record.get("scenario") != lab:
        raise Refused
    return {
        "file": name,
        "completed_at": completed.isoformat(),
        "passed": all(row["passed"] for row in outcomes),
        "evaluator_sha256": tested,
        "matches_current_evaluator": tested is not None and tested == current,
        "outcomes": outcomes,
    }


def submitted_body(
    lab: str, found: tuple[str, datetime, dict[str, Any]] | None, current: str | None
) -> dict[str, Any] | None:
    """The ``submit`` result's verdicts, or None when there is none or it cannot be read: a bad
    regression file never takes the practice result down with it."""
    if found is None:
        return None
    try:
        return result_body(lab, found, current)
    except Refused:
        return None


def check_results_body(root: Path, lab: str) -> dict[str, Any]:
    """The newest practice result and, under ``submit``, the newest regression result.

    Raises:
        Missing: No ``check`` has written a result yet.
        Refused: The folder or a result cannot be read safely, or no row of it is usable.
    """
    with directory(root, LANE_LAB_FOLDER[lab]) as folder:
        practice = newest_result(folder, "practice")
        if practice is None:
            raise Missing
        try:
            regression = newest_result(folder, "regression")
        except Refused:
            regression = None
        current = sha256_or_none(folder, EVALUATOR, MAX_EVALUATOR_BYTES)
    return {
        "lab": lab,
        **result_body(lab, practice, current),
        "submit": submitted_body(lab, regression, current),
    }


router = APIRouter(
    prefix="/agenteats/workspace",
    dependencies=[Depends(require_api_key), Depends(verified_participant)],
)


@router.get("/{lab}/cases")
async def read_cases(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "cases", listing_body)


@router.get("/{lab}/cases/{name}")
async def read_case(lab: str, name: str, request: Request) -> JSONResponse:
    if lab not in LABS or CASE_NAME.fullmatch(name) is None:
        raise HTTPException(404, "Not found")
    return await answer(request, lab, "cases", lambda root, chosen: case_body(chosen, name))


@router.get("/{lab}/check-results")
async def read_check_results(lab: str, request: Request) -> JSONResponse:
    return await answer(request, lab, "check-results", check_results_body)
