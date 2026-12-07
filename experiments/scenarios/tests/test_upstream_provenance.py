"""Vendored upstream trees match their PROVENANCE.json and carry no upstream deployment values.

PROVENANCE.json is the contract for a vendored tree. It lists every file git sees under the tree
(tracked, or untracked and not ignored), except itself, with the file's current SHA-256. An entry
copied from upstream records the upstream path and hash, and a changed one says why it changed.
An entry with no upstream counterpart says why it exists.

The sensitive-value checks never name the values they look for. An upstream deployment identifier
that is random and high-entropy enough that a digest does not reveal it (an RDS resource id, the
agent-space UUID) is stored only as a SHA-256 digest of its lowercase form, found by hashing
candidate substrings of every scanned file; see the comment above ``_FORBIDDEN_DIGESTS`` for the
values this file used to also digest and why they were dropped instead. Two secret names and an
RDS instance hostname fragment are examples of values NOT stored even as digests, because each was
a compound of ordinary words already used elsewhere in this repository: a guess list built from
that vocabulary would recover them. The generic "Secrets Manager secret ARN" and "RDS endpoint
hostname" value-shape patterns below catch those two classes by shape instead of by value. The
upstream account ids and the author's email address and aliases are the same kind of short,
guessable value and are not stored in any form either; the generic 12-digit account id, email
address and bare-alias value-shape patterns cover those classes -- but only within the two
vendored trees. ``_VALUE_SHAPES`` runs there only, not repository-wide
(test_no_account_specific_values_in_tree), because this repository already carries other 12-digit
values and amazon.com addresses outside those trees that are not the upstream deployment's; a
repository-wide shape check would need an allowlist, unlike the repository-wide digest check
(test_no_upstream_deployment_identifier_anywhere_in_the_repository), which needs none. The
bare-alias pattern matches nothing today: a bare 5-letter alias with no "@" is not distinguishable
from an ordinary word, so catching it is out of scope for this check.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]

PROVENANCE_TREES: tuple[str, ...] = (
    "agents/agenteats-dba-agent",
    "experiments/upstream/friday-settlement-study",
)

# SHA-256 of the lowercase form of each upstream deployment identifier the vendoring brief
# forbids. Every remaining value is a random, high-entropy identifier AWS itself generated (an
# RDS resource id or the agent-space UUID); unlike a name built from ordinary words, no guess list
# recovers it from the digest. Two secret names and an RDS instance hostname fragment used to be
# digested here too, but each was a compound of hyphen-separated words that all occur elsewhere in
# this repository's own vocabulary, so a guess list built from that vocabulary would recover them
# in seconds -- the same reasoning that already kept the account ids and email out of this dict.
# They were dropped; the "Secrets Manager secret ARN" and "RDS endpoint hostname" entries in
# _VALUE_SHAPES catch those two classes by shape instead.
_FORBIDDEN_DIGESTS: dict[str, str] = {
    "64a7cd2fc9d8d883c4aae0a4ea37fddc44d0f19f8653c0e68a25659c6dcc5613": "cluster resource id",
    "fcd9e0e55d1f00fa344e5fc466c29ba625c120c4b0f29fa8035f1db8fbbee00a": "cluster resource id",
    "905ca74e8a7b9d06318bb8b4cbc6bc5300a8aa11d44f7c2d3432f4db654040f6": "instance resource id",
    "8aa6135c176102aa4a8b3c227a98fe4786079c49828caa6cedb885f12e336a9a": "instance resource id",
    "a520c4156c712b5ae004084e3796edd2aa70033a83b17ef72256b8b68943adeb": "instance resource id",
    "c63d93ba5b9c81c559a409a55ec566ac9cf618b3f38c25422da10f4a0af7d725": "agent-space id",
    "0f4ee51aa5c6cae6863dc5e89fd3911c6892912e7d375ad352fbd6db88c7a413": "RDS endpoint id",
}
# The shortest and longest digested value; a candidate outside these bounds cannot match.
_DIGEST_MIN_LEN = 8
_DIGEST_MAX_LEN = 36

# A candidate is any run of identifier characters, or any part of one that starts and ends at a
# separator, so a value embedded in an ARN, hostname or longer name is still found.
_TOKEN_RE = re.compile(r"[a-z0-9@._-]+")
_SEPARATOR_RE = re.compile(r"[@._-]")
# Resource ids and UUIDs glued to other identifier characters without a separator.
_EMBEDDED_ID_RE = re.compile(
    r"(?:db|cluster)-[a-z0-9]{26}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)

_PLACEHOLDER_ACCOUNT = "111122223333"
_PLACEHOLDER_ALIASES = frozenset({"approver-alias@", "alias@"})
# The example secret ARN used in environment.env.example / environment.apply.env.example: an
# obviously-fake name ("your-database-secret") with a made-up 6-character suffix.
_PLACEHOLDER_SECRET_ARN = (
    "arn:aws:secretsmanager:us-east-1:111122223333:secret:your-database-secret-AbCdEf"
)

# (label, pattern, allowed matches). A 12-digit run next to a hex digit is part of a hex digest,
# not an account id, so the account pattern is bounded by non-hex characters.
_VALUE_SHAPES: tuple[tuple[str, re.Pattern[str], frozenset[str]], ...] = (
    (
        "12-digit account id",
        re.compile(r"(?<![0-9A-Fa-f])\d{12}(?![0-9A-Fa-f])"),
        frozenset({_PLACEHOLDER_ACCOUNT}),
    ),
    ("RDS resource id", re.compile(r"\b(?:db|cluster|prx)-[A-Z0-9]{20,}\b"), frozenset()),
    (
        "UUID",
        re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I),
        frozenset(),
    ),
    (
        "email address",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        frozenset(),
    ),
    (
        "bare alias",
        re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z][A-Za-z0-9._-]*@(?![A-Za-z0-9])"),
        _PLACEHOLDER_ALIASES,
    ),
    (".apg18 host reference", re.compile(r"\.apg18\b"), frozenset()),
    (
        "RDS endpoint hostname",
        re.compile(
            r"\b[a-z0-9-]+\.(?:cluster-(?:ro-|custom-)?)?[a-z0-9]{12}"
            r"\.[a-z0-9-]+\.rds\.amazonaws\.com\b",
            re.I,
        ),
        frozenset(),
    ),
    (
        "Secrets Manager secret ARN",
        # Secrets Manager always appends a 6-character random suffix to the name, so this shape
        # matches any real secret ARN, not only the upstream one this replaces a digest for.
        re.compile(
            r"\barn:aws:secretsmanager:[a-z0-9-]+:\d{12}:secret:"
            r"[A-Za-z0-9/_+=.@-]+-[A-Za-z0-9]{6}\b"
        ),
        frozenset({_PLACEHOLDER_SECRET_ARN}),
    ),
)

# Files the vendored deploy scripts and local runs create inside the tree. They hold
# account-specific configuration or regenerated inputs, so git must ignore every one of them.
_DEPLOY_ARTIFACTS: tuple[str, ...] = (
    "environment.env",
    "environment.apply.env",
    "environment.deployed.env",
    "environment.apply.deployed.env",
    "requirements.txt",
    "uv.lock",
    ".venv/bin/python",
    ".DS_Store",
    "src/environment/__pycache__/apg_investigation_agent.cpython-313.pyc",
)


def _git(*args: str) -> subprocess.CompletedProcess[bytes]:
    git = shutil.which("git")
    assert git is not None, "git is required to enumerate the vendored files"
    # S603: fixed argv, git resolved via shutil.which; nothing untrusted reaches the command.
    return subprocess.run([git, *args], cwd=ROOT, capture_output=True, check=False)  # noqa: S603


def _git_visible_files(*pathspecs: str) -> list[Path]:
    """Files git shows for the pathspecs: tracked, or untracked and not ignored."""
    listing = _git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *pathspecs)
    assert listing.returncode == 0, listing.stderr.decode()
    names = {name for name in listing.stdout.decode().split("\0") if name}
    return sorted(ROOT / name for name in names if (ROOT / name).is_file())


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    duplicates = {key for key in keys if keys.count(key) > 1}
    assert not duplicates, f"PROVENANCE.json lists these keys more than once: {duplicates}"
    return dict(pairs)


def _provenance_or_skip(tree: str) -> dict[str, Any]:
    root = ROOT / tree
    if not root.is_dir():
        pytest.skip(f"{tree} has not landed yet")
    path = root / "PROVENANCE.json"
    assert path.is_file(), f"{tree} exists but has no PROVENANCE.json"
    provenance: dict[str, Any] = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys
    )
    return provenance


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _candidates(text: str) -> set[str]:
    """Every substring of ``text`` that could be one of the digested values, lowercased."""
    lowered = text.lower()
    found = {match.group(0) for match in _EMBEDDED_ID_RE.finditer(lowered)}
    for match in _TOKEN_RE.finditer(lowered):
        token = match.group(0)
        if len(token) < _DIGEST_MIN_LEN:
            continue
        separators = list(_SEPARATOR_RE.finditer(token))
        starts = [0, *(sep.end() for sep in separators)]
        ends = [*(sep.start() for sep in separators), len(token)]
        for start in starts:
            for end in ends:
                if end - start > _DIGEST_MAX_LEN:
                    break
                if end - start >= _DIGEST_MIN_LEN:
                    found.add(token[start:end])
    return found


def _digest_hits(text: str) -> list[str]:
    hits = []
    for candidate in _candidates(text):
        label = _FORBIDDEN_DIGESTS.get(hashlib.sha256(candidate.encode()).hexdigest())
        if label is not None:
            hits.append(f"an upstream {label}")
    return sorted(hits)


def _shape_hits(text: str) -> list[str]:
    hits: list[str] = []
    for label, pattern, allowed in _VALUE_SHAPES:
        hits.extend(
            f"{label} {match.group(0)!r}"
            for match in pattern.finditer(text)
            if match.group(0) not in allowed
        )
    return hits


def _read_text_or_none(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def _entry_problems(root: Path, rel_path: str, entry: dict[str, Any]) -> list[str]:
    path = root / rel_path
    if not path.is_file():
        return [f"{rel_path}: listed in PROVENANCE.json but missing"]
    problems = []
    actual = _sha256(path)
    if actual != entry["sha256"]:
        problems.append(
            f"{rel_path}: sha256 is {actual}, PROVENANCE.json records {entry['sha256']}"
        )
    if entry.get("origin") not in (None, "first-party"):
        problems.append(f"{rel_path}: unknown origin {entry['origin']!r}")
    if entry.get("upstream_path") is None or entry["modified"]:
        if not entry.get("reason"):
            problems.append(f"{rel_path}: not upstream bytes, so it needs a reason")
    elif entry["sha256"] != entry["upstream_sha256"]:
        problems.append(f"{rel_path}: marked unmodified but sha256 != upstream_sha256")
    return problems


@pytest.mark.parametrize("tree", PROVENANCE_TREES)
def test_provenance_lists_every_git_visible_file_exactly_once(tree: str) -> None:
    """Deploy state that git ignores (env files, .venv, caches) is neither listed nor needed."""
    provenance = _provenance_or_skip(tree)
    root = ROOT / tree
    visible = {path.relative_to(root).as_posix() for path in _git_visible_files(tree)}
    visible.discard("PROVENANCE.json")
    listed = set(provenance["files"])

    assert not visible - listed, (
        f"{tree}: files git sees but PROVENANCE.json omits: {visible - listed}"
    )
    assert not listed - visible, (
        f"{tree}: files PROVENANCE.json lists but git does not see: {listed - visible}"
    )


@pytest.mark.parametrize("tree", PROVENANCE_TREES)
def test_provenance_hashes_and_reasons(tree: str) -> None:
    """Every listed file hashes to its recorded sha256, and every non-upstream file says why.

    For an unmodified entry this proves the record is self-consistent (the file is the bytes the
    record calls upstream); it does not re-fetch upstream. Upstream fidelity was checked when the
    tree was vendored, as each PROVENANCE.json's own fields describe.
    """
    provenance = _provenance_or_skip(tree)
    assert provenance["upstream"]["commit"], f"{tree}: upstream.commit must not be empty"
    assert provenance["license"], f"{tree}: license must not be empty"

    problems = [
        problem
        for rel_path, entry in sorted(provenance["files"].items())
        for problem in _entry_problems(ROOT / tree, rel_path, entry)
    ]
    assert not problems, f"{tree}:\n" + "\n".join(problems)


@pytest.mark.parametrize("tree", PROVENANCE_TREES)
def test_no_account_specific_values_in_tree(tree: str) -> None:
    """Scan every file git sees in the tree for upstream identifiers and sensitive value shapes."""
    if not (ROOT / tree).is_dir():
        pytest.skip(f"{tree} has not landed yet")
    violations = []
    for path in _git_visible_files(tree):
        rel_path = path.relative_to(ROOT).as_posix()
        text = _read_text_or_none(path)
        if text is None:
            violations.append(f"{rel_path}: not UTF-8 text (unexpected in a vendored source tree)")
            continue
        violations.extend(f"{rel_path}: {hit}" for hit in _digest_hits(text) + _shape_hits(text))
    assert not violations, "sensitive values found:\n" + "\n".join(violations)


def test_no_upstream_deployment_identifier_anywhere_in_the_repository() -> None:
    """The digest check also covers every other file git sees, including this one."""
    violations: list[str] = []
    for path in _git_visible_files():
        text = _read_text_or_none(path)
        if text is not None:
            rel_path = path.relative_to(ROOT).as_posix()
            violations.extend(f"{rel_path}: {hit}" for hit in _digest_hits(text))
    assert not violations, "upstream deployment identifiers found:\n" + "\n".join(violations)


def test_the_digest_check_finds_a_value_embedded_in_an_arn() -> None:
    """The candidate walk reaches a value inside a longer identifier, not only a whole token.

    Uses a digest computed here from a made-up value, so no forbidden value is named.
    """
    made_up = "vendored-secret-name"
    text = (
        f"Resource: arn:aws:secretsmanager:us-east-1:{_PLACEHOLDER_ACCOUNT}:secret:{made_up}-AbCdEf"
    )
    digest = hashlib.sha256(made_up.encode()).hexdigest()

    assert digest in {hashlib.sha256(c.encode()).hexdigest() for c in _candidates(text)}


def test_deploy_artifacts_under_the_vendored_tree_are_git_ignored() -> None:
    tree = "agents/agenteats-dba-agent"
    paths = [f"{tree}/{artifact}" for artifact in _DEPLOY_ARTIFACTS]
    result = _git("check-ignore", "--no-index", *paths)
    ignored = set(result.stdout.decode().splitlines())

    assert result.returncode in (0, 1), result.stderr.decode()
    assert not set(paths) - ignored, f"not git-ignored: {sorted(set(paths) - ignored)}"
