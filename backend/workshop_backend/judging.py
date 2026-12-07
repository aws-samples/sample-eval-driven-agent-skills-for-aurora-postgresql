"""Build each judge's Converse request and read its response.

The live comparison and the managed-evaluation experiment's evaluator both grade with this
module, so a judge sees the same prompt, context, settings and tool schema whichever of them
calls it. Retries and deadlines stay with the caller: each sets its own client timeouts and
attempt budget.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

JUDGES = ("global.anthropic.claude-opus-5", "global.anthropic.claude-sonnet-5")
MAX_REVIEW_TOKENS = 32000
#: The app imports a judge's reason of at most this many UTF-16 code units
#: (skill-comparison.ts); one longer reason would make the whole report unimportable.
MAX_REASON_UNITS = 5_000


def utf16_units(text: str) -> int:
    """The length JavaScript gives ``text``: UTF-16 code units, not code points."""
    return len(text.encode("utf-16-le")) // 2


def load_reviewer(path: Path) -> ModuleType:
    """Load the locked reviewer, ``workshop/skill-study/review.py``, from ``path``.

    The file sits in a directory that is not a package and is pinned by digest in
    ``workshop/skill-study/lock.json``, so it is loaded by path and never copied.

    Raises:
        ImportError: ``path`` is not a loadable Python file.
    """
    spec = importlib.util.spec_from_file_location("live_comparison_reviewer", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load the reviewer from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def review_request(
    reviewer: ModuleType, rubric: dict, answer: str, observations: list[dict], judge: str
) -> dict:
    """Return the keyword arguments of one judge's ``converse`` call.

    Args:
        reviewer: The module ``load_reviewer`` returned.
        rubric: The lab rubric, parsed.
        answer: The agent's retained answer, every continuation included.
        observations: The Runtime's retained tool observations, in order.
        judge: The judge's model ID, one of ``JUDGES``.

    Returns:
        The ``modelId``, ``messages``, ``inferenceConfig`` and ``toolConfig`` of the call.
    """
    context = json.dumps({"source": "live Aurora tool observations", "observations": observations})
    return {
        "modelId": judge,
        "messages": [
            {
                "role": "user",
                "content": [{"text": reviewer.structured_review_prompt(rubric, answer, context)}],
            }
        ],
        "inferenceConfig": {"maxTokens": MAX_REVIEW_TOKENS},
        "toolConfig": {
            "tools": [
                {
                    "toolSpec": {
                        "name": reviewer.REVIEW_TOOL,
                        "description": "Submit the evidence-backed criterion grades.",
                        "inputSchema": {"json": reviewer.review_schema(rubric)},
                    }
                }
            ],
            "toolChoice": {"auto": {}},
        },
    }


def retained_review(
    reviewer: ModuleType,
    rubric: dict,
    answer: str,
    judge: str,
    response: dict,
    *,
    completed_at: str,
) -> dict:
    """Return what is retained for one judge's response, valid or not.

    A response is retained as ``ERROR`` with ``InvalidReview`` and its raw text, and
    nothing is repaired, when it has a stop reason other than ``tool_use``, does not hold
    exactly one tool call, calls any tool other than the reviewer's ``REVIEW_TOOL``, holds
    a review that does not parse against the answer, or gives any reason longer than
    ``MAX_REASON_UNITS`` UTF-16 code units.

    Args:
        reviewer: The module ``load_reviewer`` returned.
        rubric: The lab rubric, parsed.
        answer: The answer the judge graded.
        judge: The judge's model ID.
        response: The ``converse`` response.
        completed_at: When the response arrived, as ISO 8601.

    Returns:
        The retained record: ``judge``, ``raw``, ``stop_reason``, ``max_tokens``,
        ``usage`` and ``completed_at``, with ``status`` ``COMPLETED`` and the parsed
        ``review``, or ``status`` ``ERROR`` and ``error_type`` ``InvalidReview``.
    """
    blocks = response["output"]["message"]["content"]
    calls = [block["toolUse"] for block in blocks if "toolUse" in block]
    raw = (
        json.dumps(calls[0]["input"])
        if len(calls) == 1
        else json.dumps([block for block in blocks if "reasoningContent" not in block])
    )
    retained = {
        "judge": judge,
        "raw": raw,
        "stop_reason": response["stopReason"],
        "max_tokens": MAX_REVIEW_TOKENS,
        "usage": response.get("usage", {}),
        "completed_at": completed_at,
    }
    try:
        if (
            response["stopReason"] != "tool_use"
            or len(calls) != 1
            or calls[0]["name"] != reviewer.REVIEW_TOOL
        ):
            raise ValueError("Judge did not submit one review")
        parsed = reviewer.parse_structured_review(raw, rubric, answer)
        if any(utf16_units(c["reason"]) > MAX_REASON_UNITS for c in parsed["criteria"]):
            raise ValueError("A reason is longer than the app imports")
        retained.update(status="COMPLETED", review={"judge": judge, **parsed})
    except (ValueError, TypeError):
        # TypeError: a grade or citation of the wrong type, such as a list where the reviewer
        # expects a string, which the review's own checks raise on before they can reject it.
        retained.update(status="ERROR", error_type="InvalidReview")
    return retained


def rejection(reviewer: ModuleType, retained: dict, rubric: dict, answer: str) -> str:
    """Why a retained review was rejected, for the backend's log: its stop reason, or the
    reviewer's own fixed message, never the review's or the answer's text.

    Args:
        reviewer: The module ``load_reviewer`` returned.
        retained: What ``retained_review`` kept for the rejected response.
        rubric: The lab rubric, parsed.
        answer: The answer the judge graded.
    """
    if retained.get("stop_reason") != "tool_use":
        return f"stop reason {retained.get('stop_reason')}"
    try:
        reviewer.parse_structured_review(retained.get("raw", ""), rubric, answer)
    except ValueError as error:
        return str(error)
    return str(retained.get("error_type", "invalid review"))
