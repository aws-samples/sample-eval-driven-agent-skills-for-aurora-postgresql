"""What the model saw from each tool call, as the Runtime retains it for the judges.

The Runtime's observation hook and the managed evaluator both apply these transforms, so an
observation rebuilt from exported spans is byte-identical to the one the backend received.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any


def tool_status(result: Mapping[str, Any]) -> str:
    """Return ``success`` only for a tool result that carries live evidence.

    A Strands error result (an adapter refusal, a Gateway or policy denial, a transport
    failure) and the diagnostics Lambda's ``{"error": ...}`` refusal are both ``error``.
    """
    if result.get("status") != "success":
        return "error"
    try:
        payload = json.loads(tool_output(result))
    except json.JSONDecodeError:
        return "success"
    return "error" if isinstance(payload, dict) and set(payload) == {"error"} else "success"


def tool_output(result: Mapping[str, Any]) -> str:
    """Return what the model saw from a tool: its text blocks, or the whole result as JSON."""
    texts = [
        block["text"] for block in result.get("content", []) if isinstance(block.get("text"), str)
    ]
    return "\n".join(texts) if texts else json.dumps(result, default=str, ensure_ascii=False)
