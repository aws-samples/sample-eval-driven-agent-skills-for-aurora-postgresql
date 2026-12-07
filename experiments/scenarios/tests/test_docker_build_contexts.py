"""What each Docker build context sends, decided by its .dockerignore, checked without a daemon.

Two builds read this repository:

* ``deploy/agent-a2a/Dockerfile`` builds the reviewed specialist image from the repository
  root. It copies ``agents/`` whole, so the root ``.dockerignore`` alone decides which agent files
  enter that image. Only ``agents/aurora-postgresql-operations/`` belongs there; the vendored DBA
  agent (its apply agent, deploy scripts and any local env files) must not.
* ``agents/agenteats-dba-agent/Dockerfile`` builds the vendored agent from its own directory.
  Its ``.dockerignore`` must keep local deployment state out and every copied input in.

``_excluded`` follows Docker's pattern rules (moby patternmatcher): patterns are cleaned paths,
``**`` spans directories, ``*`` and ``?`` stay within one, the last matching pattern wins, and a
pattern that matches a parent directory matches everything under it.
"""

from __future__ import annotations

import posixpath
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
AGENT_DIR = "agents/agenteats-dba-agent"

# Local files the vendored agent's scripts create; none may reach either build context.
_LOCAL_DEPLOY_STATE = (
    "environment.env",
    "environment.apply.env",
    "environment.deployed.env",
    "environment.apply.deployed.env",
    "uv.lock",
    ".venv/bin/python",
    "src/environment/__pycache__/apg_investigation_agent.cpython-313.pyc",
)

Pattern = tuple[re.Pattern[str], bool]


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    regex, index = "^", 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*" and pattern[index + 1 : index + 2] == "*":
            index += 1
            if pattern[index + 1 : index + 2] == "/":
                index += 1
            regex += ".*" if index + 1 == len(pattern) else "(.*/)?"
        elif char == "*":
            regex += "[^/]*"
        elif char == "?":
            regex += "[^/]"
        elif char == "[":
            end = pattern.index("]", index)
            regex += pattern[index : end + 1]
            index = end
        else:
            regex += re.escape(char)
        index += 1
    return re.compile(regex + "$")


def _patterns(text: str) -> list[Pattern]:
    patterns = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        exclusion = line.startswith("!")
        cleaned = posixpath.normpath(line.removeprefix("!").strip()).removeprefix("/")
        patterns.append((_pattern_regex(cleaned), exclusion))
    return patterns


def _dockerignore(directory: Path) -> list[Pattern]:
    return _patterns((directory / ".dockerignore").read_text(encoding="utf-8"))


def _excluded(rel_path: str, patterns: list[Pattern]) -> bool:
    parts = rel_path.split("/")
    parents = ["/".join(parts[:depth]) for depth in range(1, len(parts))]
    excluded = False
    for regex, exclusion in patterns:
        if exclusion != excluded:
            continue
        if regex.match(rel_path) or any(regex.match(parent) for parent in parents):
            excluded = not exclusion
    return excluded


def _git_visible_files() -> list[str]:
    git = shutil.which("git")
    assert git is not None, "git is required to enumerate the build context"
    # S603: fixed argv, git resolved via shutil.which; nothing untrusted reaches the command.
    listing = subprocess.run(  # noqa: S603
        [git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode()
    return sorted({name for name in listing.split("\0") if name and (ROOT / name).is_file()})


def _copy_sources(lines: list[str]) -> list[str]:
    """The source operand of every COPY in ``lines`` that reads the build context."""
    sources = []
    for line in lines:
        words = line.split()
        if words[:1] == ["COPY"] and not any(word.startswith("--from") for word in words):
            sources.append(words[1].rstrip("/"))
    return sources


def _dockerfile_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def test_the_matcher_follows_docker_rules_on_known_cases() -> None:
    patterns = _patterns("**\n!keep/\n**/.env*\n/*.pyc\n")

    assert _excluded("other/file.py", patterns)
    assert not _excluded("keep/sub/file.py", patterns)
    assert _excluded("keep/sub/.env.local", patterns)
    assert _excluded("top.pyc", patterns)
    assert not _excluded("keep/nested/top.pyc", patterns)


def test_specialist_image_context_excludes_the_vendored_dba_agent() -> None:
    patterns = _dockerignore(ROOT)
    agent_files = [name for name in _git_visible_files() if name.startswith(f"{AGENT_DIR}/")]
    assert agent_files, f"{AGENT_DIR} has no files, so this test would prove nothing"
    candidates = agent_files + [f"{AGENT_DIR}/{name}" for name in _LOCAL_DEPLOY_STATE]

    sent = [name for name in candidates if not _excluded(name, patterns)]

    assert not sent, f"the specialist build context would include: {sent}"


def test_specialist_image_context_keeps_exactly_the_reviewed_agent_prompt() -> None:
    """`COPY agents /app/agents` receives only aurora-postgresql-operations, as reviewed."""
    patterns = _dockerignore(ROOT)
    visible = _git_visible_files()

    agents_sent = {n for n in visible if n.startswith("agents/") and not _excluded(n, patterns)}

    assert agents_sent == {
        n for n in visible if n.startswith("agents/aurora-postgresql-operations/")
    }
    assert "agents/aurora-postgresql-operations/AGENT.md" in agents_sent


def test_specialist_image_context_keeps_every_copied_source() -> None:
    patterns = _dockerignore(ROOT)
    visible = _git_visible_files()

    for source in _copy_sources(_dockerfile_lines(ROOT / "deploy/agent-a2a/Dockerfile")):
        under = [n for n in visible if n == source or n.startswith(f"{source}/")]
        assert any(not _excluded(n, patterns) for n in under), f"COPY {source} would be empty"


def test_vendored_agent_context_excludes_local_deploy_state() -> None:
    patterns = _dockerignore(ROOT / AGENT_DIR)

    sent = [name for name in _LOCAL_DEPLOY_STATE if not _excluded(name, patterns)]

    assert not sent, f"the vendored agent's build context would include: {sent}"


def test_vendored_agent_context_keeps_every_copied_input() -> None:
    """requirements.txt is generated before each build, so it is sent although git ignores it."""
    patterns = _dockerignore(ROOT / AGENT_DIR)
    copied = _copy_sources(_dockerfile_lines(ROOT / AGENT_DIR / "Dockerfile"))

    blocked = [source for source in copied if _excluded(source, patterns)]

    assert "requirements.txt" in copied
    assert not blocked, f"the vendored agent's .dockerignore blocks COPY sources: {blocked}"


def test_vendored_agent_image_copies_its_build_inputs_before_installing() -> None:
    """``pip install --no-deps /app`` builds with uv_build, which reads the declared readme and
    the module root from /app, so both must be copied before that step."""
    pyproject = tomllib.loads((ROOT / AGENT_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    needed = {
        "pyproject.toml",
        pyproject["project"]["readme"],
        pyproject["tool"]["uv"]["build-backend"]["module-root"],
    }
    lines = _dockerfile_lines(ROOT / AGENT_DIR / "Dockerfile")
    install = next(i for i, line in enumerate(lines) if "pip install --no-deps /app" in line)

    copied_before = set(_copy_sources(lines[:install]))

    assert needed <= copied_before, f"not copied before the install: {needed - copied_before}"


RUNTIME_DIR = "agents/agentcore-runtime"


def _every_copy_source(lines: list[str]) -> set[str]:
    """Every source operand of every COPY that reads the build context, flags removed."""
    sources: set[str] = set()
    for line in lines:
        words = line.split()
        if words[:1] == ["COPY"] and not any(word.startswith("--from") for word in words):
            sources.update(word for word in words[1:-1] if not word.startswith("--"))
    return sources


def test_runtime_image_context_sends_exactly_the_copied_sources() -> None:
    """The live agent's closed context: its .dockerignore re-includes what COPY reads, only."""
    patterns = _patterns(
        (ROOT / RUNTIME_DIR / "Dockerfile.dockerignore").read_text(encoding="utf-8")
    )
    copied = _every_copy_source(_dockerfile_lines(ROOT / RUNTIME_DIR / "Dockerfile"))

    sent = {name for name in _git_visible_files() if not _excluded(name, patterns)}

    assert sent == copied
    assert "agents/agentcore-diagnostics/handler.py" not in sent


def test_runtime_image_starts_under_opentelemetry_with_the_aws_distro() -> None:
    lines = _dockerfile_lines(ROOT / RUNTIME_DIR / "Dockerfile")
    command = next(line for line in lines if line.startswith("CMD "))
    environment = " ".join(line for line in lines if line.startswith("ENV "))

    assert command.startswith('CMD ["opentelemetry-instrument", "uvicorn", "app:app"')
    assert "OTEL_PYTHON_DISTRO=aws_distro" in environment
    assert "OTEL_PYTHON_CONFIGURATOR=aws_configurator" in environment


def test_runtime_lock_pins_every_package_with_hashes_including_adot() -> None:
    text = (ROOT / RUNTIME_DIR / "requirements.txt").read_text(encoding="utf-8")
    blocks = re.split(r"\n(?=[a-z0-9])", text.split("\n", 2)[2])
    pins = {block.split("==")[0]: block for block in blocks if "==" in block.split("\n")[0]}

    assert "aws-opentelemetry-distro==0.23.0" in pins["aws-opentelemetry-distro"]
    assert pins["strands-agents"].startswith("strands-agents==1.51.0")
    assert pins["opentelemetry-api"].startswith("opentelemetry-api==1.45.2")
    assert pins["opentelemetry-propagator-jaeger"].startswith(
        "opentelemetry-propagator-jaeger==1.45.2"
    )
    assert all("--hash=sha256:" in block for block in pins.values())
    requested = (ROOT / RUNTIME_DIR / "requirements.in").read_text(encoding="utf-8")
    assert "aws-opentelemetry-distro==0.23.0" in requested
