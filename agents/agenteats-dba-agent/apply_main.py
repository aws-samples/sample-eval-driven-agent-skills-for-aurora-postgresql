"""Bedrock AgentCore Runtime / container entrypoint for the APG *apply* agent.

Thin wrapper AgentCore Runtime and the apply Dockerfile CMD point at. It forces A2A server mode
(``--serve``) and delegates to the apply agent's ``main``.

Like ``main.py`` (the investigation-agent entrypoint), the ``environment`` package lives under
``src/`` (uv "src layout"); depending on how the runtime is provisioned that package may or may
not be pip-installed onto ``sys.path``. To work in BOTH the container deploy (``pip install /app``)
and ``direct_code_deploy`` cases, prepend the sibling ``src/`` directory to ``sys.path`` before
importing. This is a no-op when the package is already installed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from environment.apg_apply_agent import main  # noqa: E402

if __name__ == "__main__":
    # AgentCore Runtime speaks A2A; always serve. Parameters (including APG_APPLY_MODE) come from
    # APG_* env vars set on the runtime (see README_apply_agent.md).
    os.environ.setdefault("APG_SERVE", "1")
    main(["--serve"])
