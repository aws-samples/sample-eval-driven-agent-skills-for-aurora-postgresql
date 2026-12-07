"""Test bootstrap for the backend suite.

In the documented workshop setup the three sibling packages are installed
editable (``pip install -e``), so they import normally. To let the backend suite
also run straight from a checkout — ``cd backend && python -m pytest -q``, the
same convention the other packages use — add ``workshop_backend`` and the
sibling package source roots to ``sys.path`` when they are not already
importable. This touches no AWS and installs nothing.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parent
_REPO = _BACKEND.parent

# The backend package itself, then each sibling package's source root.
_PATHS = [
    _BACKEND,
    _REPO / "scenarios",
    _REPO / "evals",
    _REPO / "mcp-server",
]


def _ensure(path: Path) -> None:
    if path.is_dir():
        p = str(path)
        if p not in sys.path:
            sys.path.insert(0, p)


# Always make workshop_backend importable; add siblings only if missing so an
# editable install already on the path wins.
_ensure(_BACKEND)
for _pkg, _src in (
    ("aurora_pg_scenarios", _REPO / "scenarios"),
    ("aurora_pg_evals", _REPO / "evals"),
    ("aurora_pg_guardrails", _REPO / "mcp-server"),
    ("agenteats", _REPO / "agenteats"),
):
    if importlib.util.find_spec(_pkg) is None:
        _ensure(_src)


@pytest.fixture(autouse=True)
def recorded_workers_are_trusted(monkeypatch, tmp_path_factory):
    """Point ``worker_processes`` at a host with no ``/proc``, where the record is trusted.

    Most tests write a ``state.json`` with made-up worker pids; on a Linux host those pids run
    nothing. A test of the process check takes ``fake_proc`` instead.
    """
    from workshop_backend import worker_processes

    monkeypatch.setattr(worker_processes, "PROC", tmp_path_factory.getbasetemp() / "no-proc")


class FakeProc:
    """A ``/proc`` tree under a temporary folder, with the files the process check reads."""

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "self").mkdir(parents=True)

    def process(
        self, pid: int, arguments: tuple[str, ...], *, birth: str = "1000", state: str = "S"
    ) -> None:
        folder = self.root / str(pid)
        folder.mkdir(exist_ok=True)
        fields = [state, *["0"] * 18, birth, "0"]
        (folder / "stat").write_text(f"{pid} (java) " + " ".join(fields))
        (folder / "cmdline").write_bytes(b"\0".join(a.encode() for a in arguments))

    def zombie(self, pid: int) -> None:
        self.process(pid, (), state="Z")


@pytest.fixture
def fake_proc(monkeypatch, tmp_path):
    """A Linux-like ``/proc`` for ``worker_processes``, holding the processes a test adds."""
    from workshop_backend import worker_processes

    tree = FakeProc(tmp_path / "proc")
    monkeypatch.setattr(worker_processes, "PROC", tree.root)
    return tree
