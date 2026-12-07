"""The plain tool labels cover exactly the tools the model can call, and `watch` shows them."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DIAGNOSTICS = ROOT / "agents/agentcore-diagnostics"
for path in (
    DIAGNOSTICS,
    ROOT / "agents/agenteats-dba-agent/src/environment",
    ROOT / "mcp-server",
    ROOT / "workshop/live",
):
    sys.path.insert(0, str(path))
SPEC = importlib.util.spec_from_file_location(
    "labels_diagnostics_handler", DIAGNOSTICS / "handler.py"
)
handler = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = handler
SPEC.loader.exec_module(handler)
import observe  # noqa: E402

LABELS = json.loads((ROOT / "workshop/labs/tool-labels.json").read_text())["tools"]


def test_the_labels_cover_exactly_the_tools_the_model_calls():
    catalog = {definition["name"] for definition in handler.tool_catalog()}

    assert set(LABELS) == catalog - observe.RUNTIME_OWN_TOOLS
    assert len(LABELS) == 9


def test_no_label_says_performance_insights():
    assert not [label for label in LABELS.values() if "Performance Insights" in label]


def test_a_labelled_tool_shows_its_label_and_raw_name_and_an_unlabelled_one_its_raw_name():
    assert (
        observe.tool_text("extract_pi_metric")
        == "Read a Database Insights metric (extract_pi_metric)"
    )
    assert observe.tool_text("describe_target") == "describe_target"


def test_watch_lists_a_call_with_its_label_and_raw_name():
    agent = {
        "session": "s",
        "finished": [],
        "spans": {
            "calls": [
                {"ended_at": "2026-10-06T08:08:22+00:00", "tool": "list_databases", "arguments": ""}
            ],
            "lag": None,
        },
    }

    text = "\n".join(observe.span_lines(agent, lambda value, *_: value))

    assert "List the databases (list_databases)" in text
