"""The Runtime's completion record: identity, counts and digests of one investigation.

A managed evaluator rebuilds the judges' input from exported spans. Spans can arrive late,
twice or not at all, and hashing whatever arrived cannot reveal a missing tool call. The
Runtime therefore writes this record, which holds no content, when an investigation ends;
the evaluator is designed to grade only what the record vouches for. It is written only when
``AGENTEATS_COMPLETION_RECORD`` is ``1``, which only the experiment Runtime sets.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

SETTING = "AGENTEATS_COMPLETION_RECORD"
SPAN_NAME = "agenteats.completion"
ATTRIBUTE = "agenteats.completion_record"
VERSION = 1


def canonical_json(value: object) -> str:
    """Compact JSON with sorted keys: the form the record is written in."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256(text: str) -> str:
    """Return the hex SHA-256 of the text's UTF-8 bytes."""
    return hashlib.sha256(text.encode()).hexdigest()


def completion_record(
    result: dict,
    *,
    session_id: str | None,
    segments: Sequence[str],
    tool_use_ids: Sequence[str | None],
) -> dict:
    """Return the record of one finished investigation.

    Args:
        result: The investigation's response body, as ``investigate`` builds it.
        session_id: The Runtime session header the invocation carried, or None.
        segments: Every assistant text segment, in order, before they were joined and cut.
        tool_use_ids: The tool-use ID of each retained observation, in the same order;
            None where the event carried none.

    Raises:
        ValueError: The tool-use IDs do not pair one-to-one with the observations.
    """
    observations = result["invocation"]["observations"]
    if len(tool_use_ids) != len(observations):
        raise ValueError("Each retained observation needs exactly one tool-use ID")
    return {
        "version": VERSION,
        "session_id": session_id,
        "status": result["status"],
        "error_type": result["error_type"],
        "agent_source_revision": result["agent_source_revision"],
        "source_revision": result["source_revision"],
        "model_id": result["model_id"],
        "prompt_sha256": result["prompt_sha256"],
        "answer": {
            "segment_sha256": [sha256(segment) for segment in segments],
            "sha256": result["answer_sha256"],
        },
        "observations": {
            "items": [
                {
                    "index": index,
                    "tool_use_id": tool_use_id,
                    "tool": record["tool"],
                    "status": record["status"],
                    "observed_at": record["observed_at"],
                    "output_sha256": sha256(record["output"]),
                }
                for index, (tool_use_id, record) in enumerate(
                    zip(tool_use_ids, observations, strict=True)
                )
            ],
            "sha256": sha256(json.dumps(observations)),
        },
    }
