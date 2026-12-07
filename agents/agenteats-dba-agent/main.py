"""Bedrock AgentCore Runtime / container entrypoint for the APG investigation agent.

Thin wrapper AgentCore Runtime and the Dockerfile CMD point at. It forces A2A server mode
(``--serve``) and delegates to the package's ``main``.

The ``environment`` package lives under ``src/`` (uv "src layout"). Depending on how the
runtime is provisioned, that package may or may not be pip-installed onto ``sys.path``:

  * Container deploy (our Dockerfile): ``pip install --no-deps /app`` installs it -> importable.
  * ``direct_code_deploy`` (AgentCore copies the source tree and runs main.py directly): the
    package is NOT installed, only the raw files are copied, so ``src/`` is not on ``sys.path``
    and ``import environment`` fails with ModuleNotFoundError.

To work in BOTH cases, prepend the sibling ``src/`` directory to ``sys.path`` before importing.
This is a no-op when the package is already installed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from environment.apg_investigation_agent import main  # noqa: E402

if __name__ == "__main__":
    # AgentCore Runtime speaks A2A; always serve. Parameters come from APG_* env vars set on
    # the runtime (see README_agentcore.md).
    os.environ.setdefault("APG_SERVE", "1")
    main(["--serve"])
