#!/usr/bin/env bash
#
# Build the AgentEatsDiagnostics Lambda asset and its Gateway tool catalog.
#
# The zip targets python3.13 on arm64. Its packages come from the Lambda-specific hash-locked
# agents/agentcore-diagnostics/requirements.txt, downloaded as manylinux2014_aarch64 wheels
# with --require-hashes (no pip install, so no interpreter
# paths or console scripts). Next to them go the handler files, the vendored
# apg_investigation_agent.py (checked against its PROVENANCE.json hash first) and
# aurora_pg_guardrails/allowlist.py, and THIRD-PARTY-LICENSES.md (the notices of what the
# pgparse wheel statically links). Entries are sorted, stamped 2026-01-01 and mode 0644,
# so the same inputs produce the same SHA-256 on the same build host. Across hosts the
# contents are identical but the deflate stream depends on the interpreter's zlib (some
# Python builds use zlib-ng), so record the SHA-256 of the zip that is published.
#
# The catalog (default: diagnostics-tools.json beside the zip) is the GatewayTarget's
# inline tool schema, derived from the tools' own Strands specs by handler.tool_catalog().
# It is generated with $PYTHON (default: the repository virtualenv), whose strands-agents
# must equal the lock's pin.
set -euo pipefail
export TZ=UTC LC_ALL=C

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUTPUT="${1:?usage: build-diagnostics-asset.sh <output.zip> [catalog.json]}"
case $OUTPUT in
    /*) ;;
    *) OUTPUT="$PWD/$OUTPUT" ;;
esac
CATALOG="${2:-$(dirname "$OUTPUT")/diagnostics-tools.json}"
case $CATALOG in
    /*) ;;
    *) CATALOG="$PWD/$CATALOG" ;;
esac
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
LOCK="$ROOT/agents/agentcore-diagnostics/requirements.txt"
command -v "$PYTHON" >/dev/null || { echo "error: set PYTHON to a Python 3.13 with pip" >&2; exit 1; }

"$PYTHON" - "$ROOT" <<'PY'
import hashlib, json, sys
from pathlib import Path

root = Path(sys.argv[1])
vendored = "src/environment/apg_investigation_agent.py"
provenance = json.loads((root / "agents/agenteats-dba-agent/PROVENANCE.json").read_text())
actual = hashlib.sha256((root / "agents/agenteats-dba-agent" / vendored).read_bytes()).hexdigest()
if actual != provenance["files"][vendored]["sha256"]:
    sys.exit(f"error: the vendored agent {vendored} differs from its reviewed provenance")
PY

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
"$PYTHON" -m pip download --quiet --disable-pip-version-check --no-input \
    --require-hashes --only-binary=:all: \
    --platform manylinux2014_aarch64 --implementation cp --python-version 3.13 \
    --dest "$STAGE/wheels" -r "$LOCK"

"$PYTHON" - "$ROOT" "$STAGE/wheels" "$STAGE/asset.zip" "$STAGE/tools.json" "$LOCK" <<'PY'
import importlib.metadata, json, re, sys, zipfile
from pathlib import Path

root, wheels, output, catalog, lock = (Path(argument) for argument in sys.argv[1:])
STAMP = (2026, 1, 1, 0, 0, 0)
DIAGNOSTICS = root / "agents/agentcore-diagnostics"
# Tools use these AWS APIs; retain the credential-chain and Strands model metadata too.
# Other services' JSON models are not executable and cannot be used by this Lambda.
# All retained files keep the exact bytes from the hash-verified wheels.
SERVICE_MODELS = {
    "bedrock-runtime", "cloudwatch", "logs", "pi", "rds", "rds-data",
    "secretsmanager", "sso", "sso-oidc", "sts",
}
SOURCES = {
    "handler.py": DIAGNOSTICS / "handler.py",
    "proxy_tools.py": DIAGNOSTICS / "proxy_tools.py",
    "target_tools.py": DIAGNOSTICS / "target_tools.py",
    "apg_investigation_agent.py": root / "agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py",
    "aurora_pg_guardrails/allowlist.py": root / "mcp-server/aurora_pg_guardrails/allowlist.py",
    "THIRD-PARTY-LICENSES.md": root / "THIRD-PARTY-LICENSES.md",
}


def unpacked(wheel):
    """Yield (path, bytes) for a wheel as Lambda needs it: libraries at the root."""
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if name.endswith("/"):
                continue
            parts = name.split("/")
            if (parts[:2] == ["botocore", "data"] and len(parts) > 3
                    and parts[2] not in SERVICE_MODELS):
                continue
            if parts[0].endswith(".data"):
                if parts[1] == "scripts":
                    continue
                if parts[1] not in ("purelib", "platlib"):
                    sys.exit(f"error: {wheel.name} installs {name} outside the library path")
                name = "/".join(parts[2:])
            yield name, archive.read("/".join(parts))


files = {}
for wheel in sorted(wheels.glob("*.whl")):
    for name, content in unpacked(wheel):
        if files.get(name, content) != content:
            sys.exit(f"error: two wheels install different bytes at {name}")
        files[name] = content
for name, source in SOURCES.items():
    if name in files:
        sys.exit(f"error: a locked package already provides {name}")
    files[name] = source.read_bytes()
unpacked_size = sum(len(content) for content in files.values())
if len(files) > 2500:
    sys.exit(f"error: {len(files)} files exceed the diagnostics package budget of 2500")
if unpacked_size > 250 * 1024 * 1024:
    sys.exit(f"error: {unpacked_size} unpacked bytes exceed Lambda's 250 MB limit")
pinned = re.search(r"^strands-agents==(\S+)", lock.read_text(), re.MULTILINE)[1]
installed = importlib.metadata.version("strands-agents")
if installed != pinned:
    sys.exit(f"error: the catalog needs strands-agents {pinned} (the lock); {sys.executable} has {installed}")

with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for name in sorted(files):
        info = zipfile.ZipInfo(name, date_time=STAMP)
        info.create_system = 3
        info.external_attr = 0o100644 << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, files[name], compresslevel=9)

for path in (DIAGNOSTICS, SOURCES["apg_investigation_agent.py"].parent, root / "mcp-server"):
    sys.path.insert(0, str(path))
import handler  # noqa: E402

catalog.write_text(json.dumps(handler.tool_catalog(), indent=2, sort_keys=True) + "\n")
print(f"{len(files)} files, {unpacked_size} bytes unpacked", file=sys.stderr)
PY
mkdir -p "$(dirname "$OUTPUT")" "$(dirname "$CATALOG")"
mv -f "$STAGE/asset.zip" "$OUTPUT"
mv -f "$STAGE/tools.json" "$CATALOG"
"$PYTHON" - "$OUTPUT" "$CATALOG" <<'PY'
import hashlib, sys
from pathlib import Path

for name in sys.argv[1:]:
    print(f"{hashlib.sha256(Path(name).read_bytes()).hexdigest()}  {name}")
PY
