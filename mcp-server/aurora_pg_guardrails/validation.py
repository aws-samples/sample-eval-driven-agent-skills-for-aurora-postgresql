"""Identifier and argument validation for tool inputs.

These validators run *before* a tool composes any SQL, so a bad table or
column name is rejected with a clear message instead of being interpolated
into a statement. They are pure (no I/O, no AWS) and complement the
allowlist: validation constrains the *inputs* a tool accepts, the allowlist
constrains the *shape* of the SQL that results.
"""

import re

# A bare SQL identifier: letter/underscore, then letters/digits/underscore/$.
# Note this is deliberately conservative — it does not attempt to support
# quoted identifiers with arbitrary characters, because the tools never need
# them and allowing them widens the injection surface.
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

# An optionally schema-qualified identifier: "table" or "schema.table".
_QUALIFIED_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*(\.[A-Za-z_][A-Za-z0-9_$]*)?$")

# Accepted VACUUM variants. "ANALYZE_ONLY" is a sentinel meaning "run a plain
# ANALYZE with no VACUUM"; the empty string means a bare VACUUM. VACUUM FULL is
# deliberately excluded because it rewrites the table under ACCESS EXCLUSIVE
# lock and is outside the agent-executable tier.
_VACUUM_TYPES = {"ANALYZE", "FREEZE", "ANALYZE_ONLY", ""}

# Built-in PostgreSQL index access methods suitable for this tool. Accepting an
# arbitrary identifier here would let a caller select an extension-provided
# access method with behavior outside this package's safety assumptions.
_INDEX_TYPES = {"btree", "hash", "gist", "spgist", "gin", "brin"}
_MAX_IDENTIFIER_BYTES = 63

# Statements that PostgreSQL refuses to run inside a transaction block. A tool
# that issues one of these must run it at the top level (autocommit) rather
# than wrapping it in BEGIN/COMMIT, or the server returns SQLSTATE 25001.
_NON_TRANSACTIONAL_RE = re.compile(
    r"^\s*(VACUUM|CREATE\s+(?:UNIQUE\s+)?INDEX\s+CONCURRENTLY|DROP\s+INDEX\s+CONCURRENTLY|"
    r"REINDEX\s+(?:.*\s+)?CONCURRENTLY|CREATE\s+DATABASE|DROP\s+DATABASE|"
    r"CREATE\s+TABLESPACE|DROP\s+TABLESPACE|ALTER\s+SYSTEM|CLUSTER)\b",
    re.IGNORECASE,
)


class InvalidIdentifierError(ValueError):
    """Raised when a caller-supplied SQL identifier fails validation."""


def validate_identifier(name: str, *, qualified: bool = False, label: str = "identifier") -> str:
    """Return ``name`` unchanged if it is a safe identifier, else raise.

    Set ``qualified=True`` to also accept a single ``schema.table`` dot.
    """
    if not isinstance(name, str) or not name:
        raise InvalidIdentifierError(f"{label} must be a non-empty string")
    pattern = _QUALIFIED_IDENT_RE if qualified else _IDENT_RE
    # fullmatch, not match: "$" also matches before a final newline, so match admits "orders\n".
    if not pattern.fullmatch(name):
        raise InvalidIdentifierError(f"Invalid {label} {name!r}: must match {pattern.pattern}")
    parts = name.split(".") if qualified else [name]
    if any(len(part.encode("ascii")) > _MAX_IDENTIFIER_BYTES for part in parts):
        raise InvalidIdentifierError(
            f"Invalid {label} {name!r}: each identifier must be at most "
            f"{_MAX_IDENTIFIER_BYTES} bytes"
        )
    return name


def validate_column_list(cols: list[str] | str) -> str:
    """Validate each column in a list or comma-separated string.

    Returns the columns normalised as a ``", "``-joined string.
    """
    items = cols if isinstance(cols, list) else [c.strip() for c in cols.split(",")]
    if not items or any(not c for c in items):
        raise InvalidIdentifierError("column list must contain at least one column")
    for c in items:
        validate_identifier(c, label="column")
    return ", ".join(items)


def validate_vacuum_type(vacuum_type: str) -> str:
    """Return the upper-cased VACUUM variant if recognised, else raise."""
    v = (vacuum_type or "").upper()
    if v not in _VACUUM_TYPES:
        raise InvalidIdentifierError(
            f"Invalid vacuum_type {vacuum_type!r}; expected one of {sorted(_VACUUM_TYPES)}"
        )
    return v


def validate_index_type(index_type: str) -> str:
    """Return a supported built-in index access method, lower-cased."""
    if not isinstance(index_type, str):
        raise InvalidIdentifierError("index_type must be a string")
    value = index_type.strip().lower()
    if value not in _INDEX_TYPES:
        raise InvalidIdentifierError(
            f"Invalid index_type {index_type!r}; expected one of {sorted(_INDEX_TYPES)}"
        )
    return value


def is_non_transactional(sql: str) -> bool:
    """True if ``sql`` cannot run inside a transaction block.

    VACUUM, CREATE/DROP INDEX CONCURRENTLY, REINDEX CONCURRENTLY, and friends
    fail with SQLSTATE 25001 when wrapped in BEGIN/COMMIT, so the executor must
    issue them in autocommit mode.
    """
    return _NON_TRANSACTIONAL_RE.match(sql or "") is not None
