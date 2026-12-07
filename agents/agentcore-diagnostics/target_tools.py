"""The first-party ``describe_target`` tool for the AgentEats diagnostics target.

The Runtime adapter calls it once per invocation to describe the event's database in the
vendored system prompt, exactly as ``build_agent`` does after resolving its default
target. It is not offered to the model.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import apg_investigation_agent as upstream
from strands import tool


def build_target_tools(resolver: Any, config: upstream.AgentConfig) -> list[Any]:
    """Build ``describe_target`` over the same resolver the upstream tools use.

    Args:
        resolver: The ``TargetResolver`` shared with the upstream tools.
        config: The resolved ``AgentConfig``; its default database and region name the
            event's target.

    Returns:
        The one Strands tool, whose spec becomes the Gateway catalog entry.
    """

    @tool
    def describe_target() -> dict[str, Any]:
        """Describe the workshop event's resolved Aurora PostgreSQL target.

        Returns:
            The fields of the vendored agent's ResolvedTarget: region, account, instance and
            cluster names and resource IDs, engine and version, cluster ARN, the reader
            secret ARN and the logical databases in scope.
        """
        return dataclasses.asdict(resolver.resolve(config.db_instance_id, config.region))

    return [describe_target]
