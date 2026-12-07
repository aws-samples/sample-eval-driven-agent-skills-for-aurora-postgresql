"""The workshop repository's root, for the few tests that read its own files."""

from pathlib import Path

import pytest


def require_workshop_repository() -> Path:
    """The workshop repository's root, or a skip in a copy that holds only this package.

    A take-home copy of the server has no ``labs/`` folder, so the tests that read the
    repository's labs and code skip there. In the repository a missing file is still a failure.
    """
    root = Path(__file__).resolve().parents[2]
    if not (root / "labs").is_dir():
        pytest.skip("reads the workshop repository's own files, which this copy does not have")
    return root
