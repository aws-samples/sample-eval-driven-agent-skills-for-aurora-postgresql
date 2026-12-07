#!/usr/bin/env python3
"""Write the parse-tree schema block of ``allowlist.py`` from a ``pgparse`` source distribution.

``libpg_query`` carries its node definitions in ``srcdata/struct_defs.json`` and
``srcdata/nodetypes.json``. The guard needs two facts from them: the field names each node class
has (so a misspelt field fails instead of reading as absent) and the class of each struct-valued
field the JSON leaves untagged. Both go into the block between the two marker lines of
``mcp-server/aurora_pg_guardrails/allowlist.py``, with the source distribution's SHA-256 and the
``pgparse`` version beside them.

    python scripts/generate-guard-node-schema.py --write pgparse-1.0.3.tar.gz
    python scripts/generate-guard-node-schema.py --check pgparse-1.0.3.tar.gz

Download the file with ``pip download pgparse==1.0.3 --no-binary :all: --no-deps`` and check its
SHA-256 against PyPI before use. ``--check`` exits 1 when the block differs from what the file
would generate.
"""

import argparse
import hashlib
import json
import re
import sys
import tarfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "mcp-server/aurora_pg_guardrails/allowlist.py"
BEGIN = "# BEGIN GENERATED NODE SCHEMA"
END = "# END GENERATED NODE SCHEMA"
SDIST_NAME = re.compile(r"^pgparse-(\d+(?:\.\d+)*)\.tar\.gz$")
WIDTH = 89


def read_sdist(path: Path) -> tuple[str, str, dict, set[str]]:
    """The version, SHA-256, struct definitions and node-type names in the source distribution."""
    match = SDIST_NAME.match(path.name)
    if not match:
        sys.exit(f"error: {path.name} is not a pgparse-<version>.tar.gz source distribution")
    version = match[1]
    prefix = f"pgparse-{version}/libpg_query/srcdata/"
    with tarfile.open(path) as archive:
        structs = json.load(archive.extractfile(prefix + "struct_defs.json"))
        node_types = set(json.load(archive.extractfile(prefix + "nodetypes.json")))
    return version, hashlib.sha256(path.read_bytes()).hexdigest(), structs, node_types


def schema(
    structs: dict, node_types: set[str]
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The field names of each node struct, and the struct-valued fields grouped by their class."""
    fields: dict[str, list[str]] = {}
    types: dict[tuple[str, str], str] = {}
    for module in structs.values():
        for name, struct in module.items():
            if name not in node_types:
                continue
            fields[name] = sorted(
                field["name"]
                for field in struct["fields"]
                if field.get("name") and field["c_type"] != "NodeTag"
            )
            for field in struct["fields"]:
                if field.get("name"):
                    types[(name, field["name"])] = field["c_type"].removesuffix("*")
    by_class: dict[str, list[str]] = {}
    for (parent, field), c_type in sorted(types.items()):
        if c_type in node_types and c_type not in ("List", "Node"):
            by_class.setdefault(c_type, []).append(f"{parent}.{field}")
    return fields, dict(sorted(by_class.items()))


def entry(key: str, words: list[str]) -> list[str]:
    """One dict entry, its words as a string that fits the line or as wrapped string lines."""
    one_line = f'    "{key}": "{" ".join(words)}",'
    if len(one_line) <= 100:
        return [one_line]
    lines = textwrap.wrap(" ".join(words), WIDTH, break_on_hyphens=False)
    last = len(lines) - 1
    body = [f'        "{line}{"" if index == last else " "}"' for index, line in enumerate(lines)]
    return [f'    "{key}": (', *body, "    ),"]


def render(version: str, sha256: str, fields: dict, by_class: dict) -> str:
    """The generated block, markers included."""
    out = [
        BEGIN + " (scripts/generate-guard-node-schema.py)",
        "#",
        f"# Source: libpg_query/srcdata/struct_defs.json and nodetypes.json in the pgparse {version}",
        f"# source distribution, SHA-256 {sha256}.",
        "# Regenerate after a pgparse upgrade, with the new source distribution:",
        "#     python scripts/generate-guard-node-schema.py --write pgparse-<version>.tar.gz",
        "#",
        "# The field names of each node class. A name outside a class's set is not a field of it.",
        f'_SCHEMA_PGPARSE_VERSION = "{version}"',
        "_NODE_FIELDS: dict[str, str] = {",
    ]
    for name, names in fields.items():
        out.extend(entry(name, names))
    out += [
        "}",
        "",
        "# The class of each struct-valued field, which the JSON leaves untagged: the field's",
        '# "Parent.field" names, by the class they hold.',
        "_UNTAGGED_FIELD_CLASSES: dict[str, str] = {",
    ]
    for name, names in by_class.items():
        out.extend(entry(name, names))
    out += ["}", END]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--target", type=Path, default=TARGET, help="the file holding the block")
    parser.add_argument("sdist", type=Path)
    args = parser.parse_args()
    version, sha256, structs, node_types = read_sdist(args.sdist)
    block = render(version, sha256, *schema(structs, node_types))
    text = args.target.read_text()
    start, end = text.index(BEGIN), text.index(END) + len(END)
    if args.check:
        if text[start:end] != block:
            sys.exit(
                f"error: the schema block in {args.target.name} differs from {args.sdist.name}"
            )
        return
    args.target.write_text(text[:start] + block + text[end:])


if __name__ == "__main__":
    main()
