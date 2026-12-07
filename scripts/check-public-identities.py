#!/usr/bin/env python3
"""Check Git-visible public files for personal contact/path and contributor metadata.

This is a publication guard, not a claim to recognize every human name in prose.
Review new attributions manually. Findings name the file and rule, never the value.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
HOME = re.compile(r"/(?:Users|(?:local/)?home)/([^/\s\"'<>]+)")
ATTRIBUTION = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})['\u2019]s\s+([^.!?;\n]{0,100})")
CONTRIBUTION = re.compile(
    r"\b(?:study|scored results|investigation agent|vendored agent|harness|rubric)\b", re.I
)
GENERIC_USERS = {
    "participant",
    "workshop",
    "postgres",
    "ec2-user",
    "ubuntu",
    "runner",
    "user",
    "fake-user",
    "private-user",
    "test-user",
    "operator",
    "codex",
    "anonymous",
    "YOUR_USER",
    "username",
}
PRODUCTS = {
    "Friday",
    "Sunday",
    "Midweek",
    "PostgreSQL",
    "Aurora",
    "AgentEats",
    "Cognito",
    "Workshop",
    "Studio",
    "Runtime",
    "Gateway",
    "Proxy",
    "Python",
    "Amazon",
    "Strands",
}
ORGANIZATIONS = {"Workshop contributor", "Workshop contributors", "Amazon Web Services", "AWS"}
PUBLIC_CONTACTS = {"opensource-codeofconduct@amazon.com"}


def example_domain(domain: str) -> bool:
    return domain.lower() in {
        "example.com",
        "example.org",
        "example.net",
    } or domain.lower().endswith((".test", ".example", ".invalid"))


def findings(name: str, text: str) -> list[str]:
    problems: set[str] = set()
    for match in EMAIL.finditer(text):
        prefix = text[max(0, match.start() - 100) : match.start()]
        url_userinfo = re.search(r"[a-z][a-z0-9+.-]*://[^\s\"']*:$", prefix, re.I)
        systemd_unit = re.fullmatch(r"dat432-[a-z0-9-]+@[a-z0-9-]+\.service", match[0])
        if (
            not example_domain(match[1])
            and match[0] not in PUBLIC_CONTACTS
            and not url_userinfo
            and not systemd_unit
        ):
            problems.add("personal or non-placeholder email")
    for match in HOME.finditer(text):
        if match[1] not in GENERIC_USERS and not match[1].startswith("$"):
            problems.add("personal home-directory path")
    for match in ATTRIBUTION.finditer(text):
        if match[1] not in PRODUCTS and CONTRIBUTION.search(match[2]):
            problems.add("named contributor attribution")
    if name.endswith("PROVENANCE.json"):
        record = json.loads(text)
        if isinstance(record.get("upstream"), dict) and record["upstream"].get("author"):
            problems.add("individual upstream-author metadata")
    if name.endswith("pyproject.toml"):
        record = tomllib.loads(text)
        for person in record.get("project", {}).get("authors", []):
            if person.get("name") not in ORGANIZATIONS or person.get("email"):
                problems.add("individual package-author metadata")
    return sorted(problems)


def audit(root: Path) -> tuple[int, list[str]]:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("Git is required to identify public source files")
    result = subprocess.run(  # noqa: S603 - fixed read-only Git verb, no shell
        [git, "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        check=True,
        capture_output=True,
    )
    files = sorted(set(result.stdout.decode().split("\0")) - {""})
    violations = []
    for name in files:
        path = root / name
        if not path.exists() or path.is_symlink():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        violations.extend(f"{name}: {rule}" for rule in findings(name, text))
    return len(files), violations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args()
    count, violations = audit(args.repo)
    if violations:
        print("\n".join(violations))
        return 1
    print(f"Public identity checks passed for {count} Git-visible files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
