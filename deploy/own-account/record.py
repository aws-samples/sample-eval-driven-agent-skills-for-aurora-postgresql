"""The per-Region record of the stack this tool created.

Teardown reads it, so the retained resources can be removed after the stack itself is gone.
"""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

#: Where the tool keeps its state, relative to the checkout (ignored by git).
LOCAL_STATE_DIR = Path(".local/own-account")


@dataclass
class StackRecord:
    """What deploy knew about its stack: identity, assets location and retained resource names."""

    stack_id: str
    workshop_id: str
    stack_name: str
    region: str
    bucket: str
    prefix: str
    revision: str
    retained: dict[str, Any] = field(default_factory=dict)
    #: What earlier stacks of this name left behind, for the teardown that removes everything.
    earlier: list[dict[str, Any]] = field(default_factory=list)


def record_path(root: Path, region: str) -> Path:
    """``<root>/.local/own-account/<region>/stack.json``."""
    return root / LOCAL_STATE_DIR / region / "stack.json"


def save_record(record: StackRecord, path: Path) -> None:
    """Write the record as JSON, creating the directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(record), indent=2, sort_keys=True) + "\n")


def load_record(path: Path) -> StackRecord | None:
    """Read the record, or None when there is none.

    Raises:
        ValueError: The file exists but is not a valid record; delete it and pass the names.
    """
    if not path.is_file():
        return None
    try:
        return StackRecord(**json.loads(path.read_text()))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{path} is not a valid stack record ({error}); delete it") from error
