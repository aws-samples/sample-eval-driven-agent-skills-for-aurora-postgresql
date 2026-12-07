"""The structured vacuum-horizon ``census-scope`` declaration.

The binding project rule: no correctness decision comes from
substring-matching human-readable prose. A fenced ``census-scope`` block with
two closed-set keys is the structured fact the simulation reads instead of
prose, and a missing or malformed block must raise rather than default to the
generalized (already-solved) scope.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from agenteats.scenarios.skill_contract import (
    DEFAULT_CENSUS_SCOPE_SKILL_PATH,
    CensusScope,
    parse_census_scope,
    read_census_scope,
    read_census_scope_artifact,
)

_VALID_BLOCK = """\
some prose before the block

```census-scope
schema_version: 1
instances: writer-only
reader_holders: unaccounted
```

some prose after the block
"""


def test_parses_a_well_formed_block() -> None:
    scope = parse_census_scope(_VALID_BLOCK)
    assert scope == CensusScope(instances="writer-only", reader_holders="unaccounted")


def test_parses_the_generalized_values() -> None:
    text = _VALID_BLOCK.replace("writer-only", "cluster-wide").replace("unaccounted", "accounted")
    scope = parse_census_scope(text)
    assert scope == CensusScope(instances="cluster-wide", reader_holders="accounted")


def test_missing_block_raises() -> None:
    # Test 6. Must fail if an absent declaration silently yields the
    # generalized scope, handing over the answer.
    with pytest.raises(ValueError, match="census-scope"):
        parse_census_scope("# a skill with no census-scope block at all\n")


@pytest.mark.parametrize(
    "block",
    [
        "```census-scope\ninstances: writer-only\nreader_holders: unaccounted\n```",
        "```census-scope\nschema_version: 1\ninstances: writer-only\n```",
        "```census-scope\nschema_version: 1\nreader_holders: unaccounted\n```",
        "```census-scope\n```",  # empty
    ],
)
def test_block_missing_a_key_raises(block: str) -> None:
    with pytest.raises(ValueError, match="missing"):
        parse_census_scope(block)


@pytest.mark.parametrize("bad_version", ["2", "0", "1.0", "abc", ""])
def test_unsupported_schema_version_fails_closed(bad_version: str) -> None:
    # Must fail if an unknown schema_version is forward-accepted instead of
    # refused, which would silently reinterpret an old participant artifact.
    block = (
        f"```census-scope\nschema_version: {bad_version}\n"
        "instances: writer-only\nreader_holders: unaccounted\n```"
    )
    with pytest.raises(ValueError, match="schema_version"):
        parse_census_scope(block)


def test_unknown_key_raises() -> None:
    block = (
        "```census-scope\nschema_version: 1\ninstances: writer-only\n"
        "reader_holders: unaccounted\nfoo: bar\n```"
    )
    with pytest.raises(ValueError, match="foo"):
        parse_census_scope(block)


def test_malformed_line_raises() -> None:
    block = (
        "```census-scope\nschema_version: 1\ninstances writer-only\n"
        "reader_holders: unaccounted\n```"
    )
    with pytest.raises(ValueError, match="malformed"):
        parse_census_scope(block)


@pytest.mark.parametrize(
    "instances,reader_holders",
    [
        ("sometimes", "unaccounted"),
        ("writer-only", "sometimes"),
        ("all", "all"),
        ("all", "accounted-from-writer-horizon"),
    ],
)
def test_value_outside_closed_set_raises(instances: str, reader_holders: str) -> None:
    with pytest.raises(ValueError):
        CensusScope(instances=instances, reader_holders=reader_holders)


def test_read_census_scope_reads_a_fixture_file(tmp_path: Path) -> None:
    fixture = tmp_path / "SKILL.md"
    fixture.write_text(_VALID_BLOCK, encoding="utf-8")
    assert read_census_scope(fixture) == CensusScope(
        instances="writer-only", reader_holders="unaccounted"
    )


def test_default_path_points_at_the_live_vacuum_skill() -> None:
    assert DEFAULT_CENSUS_SCOPE_SKILL_PATH.name == "SKILL.md"
    assert DEFAULT_CENSUS_SCOPE_SKILL_PATH.parent.name == "vacuum-analysis"
    assert DEFAULT_CENSUS_SCOPE_SKILL_PATH.is_file()


def test_artifact_fingerprint_carries_schema_version_and_scope(tmp_path: Path) -> None:
    fixture = tmp_path / "SKILL.md"
    fixture.write_text(_VALID_BLOCK, encoding="utf-8")
    artifact = read_census_scope_artifact(fixture)
    assert artifact.schema_version == 1
    assert artifact.scope == CensusScope(instances="writer-only", reader_holders="unaccounted")
    assert isinstance(artifact.content_hash, str) and len(artifact.content_hash) == 64


def test_two_different_artifacts_yield_different_fingerprints(tmp_path: Path) -> None:
    # Must fail if the fingerprint is constant across different artifacts, so
    # a 0/3 and a 3/3 run cannot be told apart by the evidence they were
    # produced from.
    narrow = tmp_path / "narrow.md"
    narrow.write_text(_VALID_BLOCK, encoding="utf-8")
    generalized = tmp_path / "generalized.md"
    generalized.write_text(
        _VALID_BLOCK.replace("writer-only", "cluster-wide").replace("unaccounted", "accounted"),
        encoding="utf-8",
    )
    narrow_fingerprint = read_census_scope_artifact(narrow).content_hash
    generalized_fingerprint = read_census_scope_artifact(generalized).content_hash
    assert narrow_fingerprint != generalized_fingerprint


def test_the_same_artifact_yields_a_stable_fingerprint_across_independent_runs(
    tmp_path: Path,
) -> None:
    fixture = tmp_path / "SKILL.md"
    fixture.write_text(_VALID_BLOCK, encoding="utf-8")
    first = read_census_scope_artifact(fixture).content_hash
    second = read_census_scope_artifact(fixture).content_hash
    assert first == second


def test_fingerprint_never_embeds_a_run_id_timestamp_or_absolute_path(tmp_path: Path) -> None:
    fixture = tmp_path / "SKILL.md"
    fixture.write_text(_VALID_BLOCK, encoding="utf-8")
    artifact = read_census_scope_artifact(fixture)
    wire = artifact.to_wire()
    assert str(tmp_path) not in artifact.content_hash
    assert "run_id" not in wire and "timestamp" not in wire and "observed_at" not in wire


def test_fingerprint_wire_is_json_serializable(tmp_path: Path) -> None:
    import json

    fixture = tmp_path / "SKILL.md"
    fixture.write_text(_VALID_BLOCK, encoding="utf-8")
    wire = read_census_scope_artifact(fixture).to_wire()
    assert json.loads(json.dumps(wire)) == wire
