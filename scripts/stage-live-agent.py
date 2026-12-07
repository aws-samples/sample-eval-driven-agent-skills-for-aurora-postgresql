#!/usr/bin/env python3
"""Package only the reviewed runtime files, checking the vendored agent's source pin."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "agents/agentcore-runtime/app.py",
    "agents/agentcore-runtime/Dockerfile",
    "agents/agentcore-runtime/Dockerfile.dockerignore",
    "agents/agentcore-runtime/requirements.txt",
    "agents/agentcore-runtime/buildspec.yml",
    "agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py",
    "backend/workshop_backend/__init__.py",
    "backend/workshop_backend/agentcore_auth.py",
    "backend/workshop_backend/completion_record.py",
    "backend/workshop_backend/observation_format.py",
    "backend/workshop_backend/request_size.py",
    "mcp-server/aurora_pg_guardrails/allowlist.py",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Use a new output archive; do not overwrite a retained build")
    provenance = json.loads((ROOT / "agents/agenteats-dba-agent/PROVENANCE.json").read_text())
    files = {path: (ROOT / path).read_bytes() for path in FILES}
    main_path = "src/environment/apg_investigation_agent.py"
    if (
        hashlib.sha256(files[f"agents/agenteats-dba-agent/{main_path}"]).hexdigest()
        != provenance["files"][main_path]["sha256"]
    ):
        raise ValueError("Vendored agent differs from its reviewed provenance")
    hashes = {path: hashlib.sha256(content).hexdigest() for path, content in files.items()}
    manifest = {"upstream": provenance["upstream"], "files": hashes}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.output, "x", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
        archive.writestr("source-manifest.json", json.dumps(manifest, indent=2))
    print(
        json.dumps(
            {
                "archive": str(args.output),
                "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                "files": len(files),
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
