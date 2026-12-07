"""Explicit, symmetric tool surfaces for development comparisons."""

from checks import require
from strands.tools.registry import ToolRegistry

PROFILES = ("full", "focused")
FOCUSED_TOOLS = frozenset(
    {
        "list_databases",
        "execute_read_only_db_query",
        "extract_db_load_with_dimensions",
        "read_midweek_workload_evidence",
    }
)


def select_tools(agent, profile):
    """Select existing implementations before invocation, without changing the model."""
    require(profile in PROFILES, "Unknown diagnostic tool profile.")
    original = agent.tool_registry
    before = original.get_all_tools_config()
    if profile == "focused":
        require(FOCUSED_TOOLS <= before.keys(), "The required focused tools are unavailable.")
        implementations = {**original.dynamic_tools, **original.registry}
        selected = ToolRegistry()
        selected.process_tools([implementations[name] for name in sorted(FOCUSED_TOOLS)])
        agent.tool_registry = selected
    after = agent.tool_registry.get_all_tools_config()
    require(
        set(after) == (FOCUSED_TOOLS if profile == "focused" else set(before)),
        "The effective tool manifest differs from the declared profile.",
    )
    return {
        "profile": profile,
        "available": sorted(after),
        "removed": sorted(set(before) - set(after)),
    }
