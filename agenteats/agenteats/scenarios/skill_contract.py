"""Structured parsing of the vacuum skill's fenced ``census-scope`` declaration.

The Super Bowl capstone asks a participant to repair the cluster coverage of
``skills/vacuum-analysis/SKILL.md``. The simulation consumes that repair
causally rather than deciding the reader-holder gate from canned ground truth.
The binding project rule is that no correctness decision comes from
substring-matching prose. A fenced ``census-scope`` block is the structured
fact the simulation reads, versioned like any other contract:

.. code-block:: text

    ```census-scope
    schema_version: 1
    instances: writer-only | cluster-wide
    reader_holders: unaccounted | accounted
    ```

A missing or malformed block raises rather than defaulting to the generalized
scope — defaulting would hand the participant a solved run before they have
earned it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

#: The key naming the fenced block's schema version.
_SCHEMA_VERSION_KEY = "schema_version"

#: The closed set of ``schema_version`` values this parser accepts. Any other
#: value -- a future version, "0", "1.0", garbage -- fails closed rather than
#: being forward-accepted and silently reinterpreted.
_SUPPORTED_SCHEMA_VERSIONS: frozenset[str] = frozenset({"1"})

#: The closed set of instance-coverage values.
_INSTANCE_VALUES: frozenset[str] = frozenset({"writer-only", "cluster-wide"})

#: The closed set of values the ``reader_holders`` key may declare. Despite
#: the short name, ``"accounted"`` always means accounted-from-writer-horizon:
#: the holder is inferred from the writer's own visible snapshot horizon, never
#: from a reader query the guarded tool surface cannot make. The emitted
#: ``db.reader_holder_accounting`` event carries that distinction explicitly,
#: in its own ``basis`` and ``reader_reachable`` fields, so shortening the
#: declared value here does not drop it.
_READER_HOLDERS_VALUES: frozenset[str] = frozenset({"unaccounted", "accounted"})

#: The only keys a ``census-scope`` block may declare.
_CENSUS_SCOPE_KEYS: frozenset[str] = frozenset({_SCHEMA_VERSION_KEY, "instances", "reader_holders"})

_FENCE_MARKER = "```census-scope"
_FENCE_CLOSE = "```"

#: ``skill_contract.py`` lives at ``agenteats/agenteats/scenarios/``; the repo
#: root is three directories up (scenarios -> agenteats -> agenteats -> root).
_REPO_ROOT = Path(__file__).resolve().parents[3]

#: The live skill artifact the capstone asks a participant to repair. The
#: simulation resolves the census scope from here by default.
DEFAULT_CENSUS_SCOPE_SKILL_PATH = _REPO_ROOT / "skills" / "vacuum-analysis" / "SKILL.md"


@dataclass(frozen=True)
class CensusScope:
    """The vacuum skill's declared horizon coverage.

    Attributes:
        instances: ``"writer-only"`` or ``"cluster-wide"``.
        reader_holders: ``"unaccounted"`` or ``"accounted"`` — whether the run
            accounts for a reader-side xmin holder, or emits no such
            accounting at all. ``"accounted"`` always means
            accounted-from-writer-horizon: inferred from the writer's own
            visible snapshot horizon, never from a reader query the guarded
            tool surface cannot make.
    """

    instances: str
    reader_holders: str

    def __post_init__(self) -> None:
        """Validate both fields against their closed sets.

        Raises:
            ValueError: Either field names a value outside its closed set.
        """
        if self.instances not in _INSTANCE_VALUES:
            raise ValueError(
                "census-scope 'instances' must be one of "
                f"{sorted(_INSTANCE_VALUES)}, got {self.instances!r}"
            )
        if self.reader_holders not in _READER_HOLDERS_VALUES:
            raise ValueError(
                "census-scope 'reader_holders' must be one of "
                f"{sorted(_READER_HOLDERS_VALUES)}, got {self.reader_holders!r}"
            )


@dataclass(frozen=True)
class CensusScopeArtifact:
    """A parsed :class:`CensusScope` plus the identity of the artifact it came
    from -- the evidence needed to prove which participant artifact produced
    a given verdict (0/3 versus 3/3).

    Attributes:
        scope: The declared :class:`CensusScope`.
        schema_version: The declared, validated ``schema_version`` (only
            ``1`` is currently supported).
        content_hash: A SHA-256 hex digest of the exact artifact text this
            was parsed from. Deterministic and free of any run id, timestamp,
            or absolute path, so replaying the same artifact always yields
            the same digest, and two different artifacts never collide in
            practice.
    """

    scope: CensusScope
    schema_version: int
    content_hash: str

    def to_wire(self) -> dict[str, object]:
        """The JSON-serializable projection the API serves."""
        return {
            "content_hash": self.content_hash,
            "schema_version": self.schema_version,
            "instances": self.scope.instances,
            "reader_holders": self.scope.reader_holders,
        }


def parse_census_scope(text: str) -> CensusScope:
    """Parse the fenced ``census-scope`` block out of a skill's Markdown text.

    Args:
        text: The full Markdown source of a skill artifact.

    Returns:
        The declared :class:`CensusScope`.

    Raises:
        ValueError: The block is absent or unclosed, a line is not
            ``key: value``, a key is unknown or duplicated, a required key is
            missing, ``schema_version`` is missing or unsupported, or a value
            falls outside its closed set. Never defaults.
    """
    return parse_census_scope_artifact(text).scope


def parse_census_scope_artifact(text: str) -> CensusScopeArtifact:
    """Parse a ``census-scope`` block and fingerprint the text it came from.

    Args:
        text: The full Markdown source of a skill artifact.

    Returns:
        The declared scope, its validated schema version, and a SHA-256
        content hash of ``text`` -- see :class:`CensusScopeArtifact`.

    Raises:
        ValueError: Same conditions as :func:`parse_census_scope`.
    """
    fields = _parse_fields(_extract_block(text))
    missing = _CENSUS_SCOPE_KEYS - fields.keys()
    if missing:
        raise ValueError(f"census-scope block is missing key(s): {sorted(missing)}")
    schema_version = _validate_schema_version(fields[_SCHEMA_VERSION_KEY])
    scope = CensusScope(
        instances=fields["instances"],
        reader_holders=fields["reader_holders"],
    )
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return CensusScopeArtifact(
        scope=scope, schema_version=schema_version, content_hash=content_hash
    )


def _validate_schema_version(raw: str) -> int:
    """Validate ``schema_version`` against the closed set this parser supports.

    Raises:
        ValueError: ``raw`` is not a supported version. Never forward-accepts
            an unknown version.
    """
    if raw not in _SUPPORTED_SCHEMA_VERSIONS:
        raise ValueError(
            "census-scope 'schema_version' must be one of "
            f"{sorted(_SUPPORTED_SCHEMA_VERSIONS)}, got {raw!r}"
        )
    return int(raw)


def _extract_block(text: str) -> str:
    """Return the raw text between a ```census-scope fence and its close."""
    start = text.find(_FENCE_MARKER)
    if start < 0:
        raise ValueError("no fenced ```census-scope block found")
    body_start = start + len(_FENCE_MARKER)
    end = text.find(_FENCE_CLOSE, body_start)
    if end < 0:
        raise ValueError("```census-scope block is never closed")
    return text[body_start:end]


def _parse_fields(block: str) -> dict[str, str]:
    """Parse ``key: value`` lines from a census-scope block body."""
    fields: dict[str, str] = {}
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if ":" not in line:
            raise ValueError(f"malformed census-scope line (expected 'key: value'): {line!r}")
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if key not in _CENSUS_SCOPE_KEYS:
            raise ValueError(f"unknown census-scope key {key!r}")
        if key in fields:
            raise ValueError(f"duplicate census-scope key {key!r}")
        fields[key] = value
    return fields


def read_census_scope(
    path: Path | str = DEFAULT_CENSUS_SCOPE_SKILL_PATH,
) -> CensusScope:
    """Read and parse the ``census-scope`` block from a skill file on disk.

    Args:
        path: The skill Markdown file to read. Defaults to the live
            ``vacuum-analysis`` skill the participant repairs.

    Returns:
        The declared :class:`CensusScope`.

    Raises:
        ValueError: The file's block is absent or malformed
            (see :func:`parse_census_scope`).
        OSError: ``path`` cannot be read.
    """
    return parse_census_scope(Path(path).read_text(encoding="utf-8"))


def read_census_scope_artifact(
    path: Path | str = DEFAULT_CENSUS_SCOPE_SKILL_PATH,
) -> CensusScopeArtifact:
    """Read a skill file and fingerprint the ``census-scope`` artifact it declares.

    The fingerprint is derived from the exact bytes read here -- the artifact
    actually consumed -- never from a value passed in alongside it.

    Args:
        path: The skill Markdown file to read. Defaults to the live
            ``vacuum-analysis`` skill the participant repairs.

    Returns:
        The declared scope, its schema version, and a content hash of the
        file -- see :class:`CensusScopeArtifact`.

    Raises:
        ValueError: The file's block is absent or malformed
            (see :func:`parse_census_scope_artifact`).
        OSError: ``path`` cannot be read.
    """
    return parse_census_scope_artifact(Path(path).read_text(encoding="utf-8"))
