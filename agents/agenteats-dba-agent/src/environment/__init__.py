"""environment -- self-contained Aurora PostgreSQL (APG) agents.

Two self-contained agents live in this package:

  * :mod:`environment.apg_investigation_agent` -- the READ-ONLY investigation agent (diagnoses
    performance problems). Its ``main`` is the ``environment`` / ``apg-investigation-agent``
    console script.
  * :mod:`environment.apg_apply_agent` -- the governed CHANGE-APPLYING agent (a single
    ``execute_gated_query`` tool; applies a change only behind the approval gate). Its ``main`` is
    the ``apg-apply-agent`` console script, re-exported here as ``apply_main``.

This package init re-exports the public entry points of both so each agent can be invoked as
``python -m environment`` (investigation), via a console script, or imported directly.
"""

from __future__ import annotations

from environment.apg_investigation_agent import (
    AgentConfig,
    build_agent,
    build_config,
    main,
    run_cli,
    serve,
)
from environment.apg_apply_agent import main as apply_main

__all__ = [
    "AgentConfig",
    "build_agent",
    "build_config",
    "main",
    "run_cli",
    "serve",
    "apply_main",
]
