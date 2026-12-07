"""The agent instruction files stay short, current and self-contained.

`AGENTS.md` grew to 178 KB by collecting every feature description: Codex reads 32 KiB of
`AGENTS.md` text by default (its `project_doc_max_bytes`, counted across the files from the
repository root to the working directory), so it never saw most of that file, and Claude Code
loaded all of it into every session. These tests hold the files to rules, layout, commands and
pointers, and keep every path they name pointing at something real.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from functools import cache
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

#: Codex's default `project_doc_max_bytes`.
CODEX_BUDGET = 32 * 1024
#: The root file's share, leaving the rest to `agenteats-app/AGENTS.md`.
ROOT_BUDGET = 24 * 1024
ROOT = "AGENTS.md"
APP = "agenteats-app/AGENTS.md"
INSTRUCTION_FILES = (ROOT, APP, "CLAUDE.md")

#: Paths the instructions name in the Workshop Studio repository, not this one.
STUDIO_PATHS = frozenset(
    {
        "assets/eval-skills-source.json",
        "static/eval-skills-main.yml",
        "content/90-appendix/02-how-grading-works/01-evaluation-metrics/index.en.md",
        "validate-content.py",
        "set-source-pins.py",
    }
)

#: An inline code span that names a file or folder: a slash, or a known file extension.
EXTENSIONS = (
    "md",
    "py",
    "ts",
    "tsx",
    "mjs",
    "js",
    "json",
    "yml",
    "yaml",
    "sh",
    "sql",
    "txt",
    "toml",
)
PATH_LIKE = re.compile(
    r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*/?$",
)


def _git(*args: str) -> subprocess.CompletedProcess[bytes]:
    git = shutil.which("git")
    assert git is not None, "git is required to list the repository's files"
    return subprocess.run(  # noqa: S603 - fixed argv; git resolved through shutil.which
        [git, *args], cwd=REPO, capture_output=True, check=False
    )


@cache
def _tracked() -> tuple[str, ...]:
    listing = _git("ls-files", "-z", "--cached").stdout.decode()
    return tuple(name for name in listing.split("\0") if name)


def _ignored(name: str) -> bool:
    return any(
        _git("check-ignore", "-q", candidate).returncode == 0 for candidate in (name, f"{name}/")
    )


def _names(name: str) -> bool:
    """Whether `name`, as written, names a tracked file or folder (or a suffix of one)."""
    folder = "/" + name.strip("/") + "/"
    for tracked in _tracked():
        if tracked == name or tracked.endswith("/" + name) or folder in "/" + tracked:
            return True
    return False


def _prose(text: str) -> str:
    """The text outside fenced code blocks, where commands for other directories live."""
    return re.sub(r"^```.*?^```", "", text, flags=re.MULTILINE | re.DOTALL)


def _named_paths(text: str) -> list[str]:
    spans = re.findall(r"`([^`\n]+)`", _prose(text))
    named = []
    for span in spans:
        if not PATH_LIKE.match(span) or span.startswith("/"):
            continue
        if "/" in span or span.rsplit(".", 1)[-1] in EXTENSIONS:
            named.append(span)
    return named


@pytest.mark.parametrize("name", INSTRUCTION_FILES)
def test_instruction_file_is_tracked(name: str) -> None:
    assert name in _tracked(), f"{name} must be committed: agents read it from a fresh clone"


def test_root_instructions_fit_their_share_of_codex_budget() -> None:
    size = (REPO / ROOT).stat().st_size
    assert size <= ROOT_BUDGET, (
        f"{ROOT} is {size} bytes, over {ROOT_BUDGET}. It holds rules, layout, commands and "
        "pointers; move behavior, decisions, dates and evidence to the document that owns them "
        "(see its 'Where facts live')."
    )


def test_root_and_app_instructions_fit_codex_budget_together() -> None:
    size = sum((REPO / name).stat().st_size for name in (ROOT, APP))
    assert size <= CODEX_BUDGET, f"{ROOT} and {APP} are {size} bytes together, over {CODEX_BUDGET}"


def test_claude_md_only_imports_agents_md() -> None:
    lines = [
        line
        for line in (REPO / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert lines[0] == "@AGENTS.md", "CLAUDE.md must import AGENTS.md first"
    assert (REPO / "CLAUDE.md").stat().st_size <= 1024, "rules belong in AGENTS.md, not CLAUDE.md"


@pytest.mark.parametrize("name", INSTRUCTION_FILES)
def test_every_named_path_exists(name: str) -> None:
    text = (REPO / name).read_text(encoding="utf-8")
    missing = [
        path
        for path in _named_paths(text)
        if path not in STUDIO_PATHS and not _names(path) and not _ignored(path)
    ]
    assert not missing, f"{name} names paths that do not exist: {missing}"


@pytest.mark.parametrize("name", INSTRUCTION_FILES)
def test_no_tracked_instruction_points_at_a_local_file(name: str) -> None:
    text = (REPO / name).read_text(encoding="utf-8")
    local = [
        line.strip()
        for line in text.splitlines()
        if line.strip().startswith("@") and _ignored(line.strip()[1:])
    ]
    local += re.findall(r"\.agent-steering-domains\.md", text)
    assert not local, (
        f"{name} points at files Git ignores, which a fresh clone does not have: {local}. "
        "Keep personal instructions in .claude/CLAUDE.md."
    )


def test_path_check_catches_a_missing_path() -> None:
    assert _named_paths("see `docs/no-such-guide.md` and `npm run dev`") == [
        "docs/no-such-guide.md"
    ]
    assert not _names("docs/no-such-guide.md")
    assert _names("docs/build-reference.md")
    assert _names("components/ops")
