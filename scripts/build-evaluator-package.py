#!/usr/bin/env python3
"""Build the small, deterministic AgentCore Evaluations Lambda package (no dependencies)."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUBRICS = ("midweek", "midweek-live", "friday", "friday-live", "superbowl", "superbowl-compound")


def package(root: Path, output: Path) -> str:
    files = {
        "handler.py": (root / "agents/agentcore-evaluator/handler.py").read_bytes(),
        "workshop_backend/__init__.py": b"",
        "review.py": (root / "workshop/skill-study/review.py").read_bytes(),
    }
    for name in ("judging", "managed_evaluation"):
        files[f"workshop_backend/{name}.py"] = (
            root / f"backend/workshop_backend/{name}.py"
        ).read_bytes()
    for name in RUBRICS:
        files[f"rubrics/{name}-rubric.json"] = (
            root / f"workshop/skill-study/{name}-rubric.json"
        ).read_bytes()
    lock = json.loads((root / "workshop/skill-study/lock.json").read_text())
    expected = lock["artifacts"]["workshop/skill-study/review.py"]
    if hashlib.sha256(files["review.py"]).hexdigest() != expected:
        raise ValueError("Reviewer differs from the curriculum lock")
    files["manifest.json"] = json.dumps(
        {"files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}},
        sort_keys=True,
    ).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return hashlib.sha256(output.read_bytes()).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(package(ROOT, args.output))
