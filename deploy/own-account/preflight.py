"""Local preflight checks: tools, a clean tree, and a revision anyone can fetch."""

import json
import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import build
from aws import Finding

REQUIRED_TOOLS = ("git", "zip", "bash")
SCRATCH_REFS = "refs/own-account-check"
PROBE = """
import importlib, importlib.metadata as m, json, sys
missing = []
for name in ("strands", "pgparse", "sqlparse"):
    try:
        importlib.import_module(name)
    except Exception:
        missing.append(name)
try:
    strands = m.version("strands-agents")
except m.PackageNotFoundError:
    strands = None
print(json.dumps({"version": list(sys.version_info[:2]), "strands": strands, "missing": missing}))
"""


def origin_url(repo: Path | None = None) -> str:
    """The checkout's ``origin`` URL.

    Raises:
        build.BuildError: The checkout has no origin; pass ``--repo-url``.
    """
    try:
        return build.run(
            ["git", "-C", str(repo or build.REPO), "remote", "get-url", "origin"]
        ).strip()
    except build.BuildError as error:
        raise build.BuildError("this checkout has no origin remote; pass --repo-url") from error


def strands_pin(lock: Path | None = None) -> str:
    """The strands-agents version the diagnostics build checks, from the diagnostics lock."""
    path = lock or build.REPO / "agents/agentcore-diagnostics/requirements.txt"
    found = re.search(r"^strands-agents==(\S+)", path.read_text(), re.MULTILINE)
    if not found:
        raise build.BuildError(f"{path} has no strands-agents pin")
    return found[1]


def probe_interpreter(python: str) -> dict[str, Any]:
    """Ask an interpreter its version, the strands-agents version and which imports fail."""
    answer: dict[str, Any] = json.loads(build.run([python, "-c", PROBE]))
    return answer


def diagnostics_finding(
    python: str, probe: Callable[[str], dict[str, Any]] = probe_interpreter, pin: str = ""
) -> Finding:
    """Check the diagnostics build interpreter: Python 3.13, the packages, the strands pin."""
    name = "python for diagnostics"
    install = f"{python} -m pip install -r deploy/own-account/requirements.txt"
    try:
        found = probe(python)
        pin = pin or strands_pin()
    except (build.BuildError, ValueError, OSError) as error:
        return Finding(name, "fail", f"cannot run {python}: {error}. Run: {install}")
    problems = []
    if tuple(found["version"]) != (3, 13):
        problems.append(f"it is Python {found['version'][0]}.{found['version'][1]}, not 3.13")
    if found["missing"]:
        problems.append(f"cannot import {', '.join(found['missing'])}")
    if found["strands"] != pin:
        problems.append(f"strands-agents is {found['strands']}, the build needs {pin}")
    if problems:
        return Finding(name, "fail", f"{python}: {'; '.join(problems)}. Run: {install}")
    return Finding(name, "ok", f"{python} (Python 3.13, strands-agents {pin})")


def tool_findings(
    which: Callable[[str], str | None] = shutil.which,
    probe: Callable[[str], dict[str, Any]] = probe_interpreter,
) -> list[Finding]:
    """One finding per required tool, plus the diagnostics interpreter."""
    findings = []
    for tool in REQUIRED_TOOLS:
        found = which(tool)
        findings.append(
            Finding(f"tool {tool}", "ok" if found else "fail", found or "install it and rerun")
        )
    try:
        findings.append(diagnostics_finding(build.diagnostics_python(), probe))
    except build.BuildError as error:
        findings.append(Finding("python for diagnostics", "fail", str(error)))
    return findings


def tree_finding(repo: Path, revision: str, severity: str) -> list[Finding]:
    """Refuse a dirty tree, or a revision other than the checked-out commit."""
    findings = []
    dirty = build.dirty_paths(repo)
    if dirty:
        shown = ", ".join(dirty[:5]) + (" ..." if len(dirty) > 5 else "")
        findings.append(Finding("clean tree", severity, f"commit or remove changes: {shown}"))
    else:
        findings.append(Finding("clean tree", "ok", "no uncommitted changes"))
    head = build.head_revision(repo)
    if head != revision:
        findings.append(
            Finding(
                "revision",
                "fail",
                f"{revision} is not the checked-out commit {head}; run git checkout {revision}",
            )
        )
    return findings


def refs_containing(repo: Path, revision: str, url: str, env: dict[str, str]) -> bool:
    """Fetch the remote's branches into a scratch namespace and test whether one has the commit."""
    base = ["git", "-C", str(repo), "-c", "credential.helper="]
    build.run([*base, "fetch", "--quiet", "--no-tags", url, f"+refs/heads/*:{SCRATCH_REFS}/*"], env)
    try:
        found = build.run(
            [*base, "for-each-ref", "--contains", revision, "--format=%(refname)", SCRATCH_REFS]
        )
    finally:
        for ref in build.run([*base, "for-each-ref", "--format=%(refname)", SCRATCH_REFS]).split():
            build.run([*base, "update-ref", "-d", ref])
    return bool(found.strip())


def anonymous_url(url: str) -> bool:
    """True for a URL git reads without credentials: https://, file:// or a local path.

    SSH (``ssh://`` or ``user@host:path``), ``git://`` and plain ``http://`` are refused: an SSH
    key or a cleartext login would make a private repository look readable.
    """
    lowered = url.lower()
    if lowered.startswith(("https://", "file://", "/", "./", "../")):
        return True
    return "://" not in lowered and "@" not in url and ":" not in url


def fetchable_finding(repo: Path, revision: str, url: str) -> Finding:
    """Say whether the commit is published on a remote readable without credentials.

    Every remote condition is a warning: the stack reads the source bundle from the
    participant's own bucket, never from the repository, so a private or forked repository
    must not block a deploy. Only a revision this checkout does not know is a failure.
    """
    name = "revision reachable on the remote"
    if not anonymous_url(url):
        return Finding(
            name,
            "warn",
            f"{url} uses SSH or plain HTTP, which an anonymous read cannot be checked over; "
            "pass the repository's https:// URL as --repo-url",
        )
    env = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": ""}
    base = ["git", "-C", str(repo), "-c", "credential.helper="]
    try:
        advertised = build.run([*base, "ls-remote", url], env)
    except build.BuildError as error:
        return Finding(name, "warn", f"{url} is not readable without sign-in: {error}")
    try:
        build.run(["git", "-C", str(repo), "cat-file", "-e", f"{revision}^{{commit}}"])
    except build.BuildError:
        return Finding(name, "fail", f"revision {revision} is unknown to this checkout")
    if any(line.split("\t")[0] == revision for line in advertised.splitlines()):
        return Finding(name, "ok", f"{revision[:12]} is a branch or tag tip at {url}")
    try:
        reachable = refs_containing(repo, revision, url, env)
    except build.BuildError as error:
        return Finding(name, "warn", f"could not fetch {url} to look for the commit: {error}")
    if reachable:
        return Finding(name, "ok", f"{revision[:12]} is in the history of a branch at {url}")
    return Finding(
        name, "warn", f"{revision} is not on the remote; push it or use a published commit"
    )


def local_findings(repo: Path, revision: str, url: str, *, dry_run: bool = False) -> list[Finding]:
    """All local checks. In a dry run, state that a real run would refuse is a warning."""
    severity = "warn" if dry_run else "fail"
    os.environ.setdefault("GIT_TERMINAL_PROMPT", "0")
    findings = tool_findings()
    findings += tree_finding(repo, revision, severity)
    # The stack reads the source bundle from the participant's own bucket, never from the
    # repository, so a commit the remote cannot show is a warning for the record, not a refusal.
    findings.append(fetchable_finding(repo, revision, url))
    return findings
