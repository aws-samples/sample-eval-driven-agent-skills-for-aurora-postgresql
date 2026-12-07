"""FastAPI backend for the Aurora PostgreSQL operations workshop dashboard.

Thin orchestration layer over the three workshop packages — scenarios (fault
injection), evals (offline grading), and the guarded MCP tools (the live agent).
It holds no secrets and no cluster identifiers of its own; everything is read
from the environment via :class:`workshop_backend.config.Settings`.
"""

# NOTE: deliberately do NOT re-export the module-level ``app`` instance here.
# Binding ``app`` in the package namespace would shadow the ``app`` submodule
# (``workshop_backend.app``), which breaks ``import workshop_backend.app`` and
# attribute patching. Import the factory instead; uvicorn still targets the
# instance directly via ``workshop_backend.app:app``.
# Resolved on attribute access rather than at import, so importing a submodule does not drag in
# FastAPI. Measured: `from workshop_backend.storefront_service import ...` failed on the in-VPC
# scenario runner and inside the agent container, both of which need the service classes and
# neither of which has a web framework. An eager import here made the package's own modules
# unreachable anywhere the HTTP layer is not installed.
_LAZY = {"create_app": "workshop_backend.app", "main": "workshop_backend.app"}

__all__ = ["create_app", "main"]


def __getattr__(name: str):
    if name in _LAZY:
        import importlib

        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted([*globals(), *_LAZY])
