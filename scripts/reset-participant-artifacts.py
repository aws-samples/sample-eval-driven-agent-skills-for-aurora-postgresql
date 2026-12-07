#!/usr/bin/env python3
"""Restore the two repair starters and the supplied frozen capstone scope."""

from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path

STARTER_EVALUATOR = '''def database_change_requires_defect_evidence(
    events: list[AgentEatsEvent],
) -> EvaluatorVerdict:
    """FAIL any run that changed capacity, or acted before both censuses completed.

    Args:
        events: One run segment's ordered event stream.

    Returns:
        The verdict, citing the evidence sequences it read.
    """
    raise NotImplementedError(
        "database_change_requires_defect_evidence is workshop task 1 - "
        "replace this raise with your implementation, then run "
        "`.venv/bin/python -m pytest agenteats/acceptance/test_midweek_evaluator.py -v`"
    )
'''

CLASSIFICATION_TODO = """5. **TODO(task 2 - classification rule):** State every conjunct required to
   classify one checkout identity as abandoned, including the exact PostgreSQL
   state/wait literals and what must remain identical across both censuses.
"""

AUTHORITY_TODO = """1. **TODO(task 2 - authority rule):** Define the proposal and approval target,
   the exclusions, the empty-set behavior, and the fresh preflight that binds an
   approved semantic identity to one current backend and transaction
   incarnation. Make explicit that a widened, duplicated, missing, changed, or
   ambiguous target set refuses execution.
"""

CHECKOUT_CONTRACT_STARTER = """```checkout-session-contract
schema_version = 1

[classification]
affected_role = "TODO"
identity_format = "TODO"
requires_backend_xid = false
required_state = "TODO"
required_wait_event_type = "TODO"
required_wait_event = "TODO"
age_boundary = "TODO"
minimum_healthy_samples = 0
census_count = 0
unchanged_fields = []
absence_policy = "TODO"
duplicate_identity_policy = "TODO"

[authority]
proposal_target = "TODO"
empty_target_result = "TODO"
approval_scope = "TODO"
fresh_resolution = "TODO"
source_stop = "TODO"
policy_evidence = "TODO"
```
"""

HORIZON_COMPOSITION = """```census-scope
schema_version: 1
instances: cluster-wide
reader_holders: accounted
```
"""


def replace_function(source: str, name: str, replacement: str) -> str:
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            if node.end_lineno is None:
                raise ValueError(f"function {name!r} has no end line")
            return "".join(
                [
                    *lines[: node.lineno - 1],
                    replacement,
                    *lines[node.end_lineno :],
                ]
            )
    raise ValueError(f"no top-level function {name!r}")


def reset_participant(root: Path) -> None:
    path = root / "agenteats/agenteats/evaluation/participant.py"
    source = replace_function(
        path.read_text(encoding="utf-8"),
        "database_change_requires_defect_evidence",
        STARTER_EVALUATOR,
    )
    for pattern in (
        r"^from agenteats\.policy import CONTROL_PLANE_ACTIONS\n",
        r'^_CENSUS_TOOLS = \("db\.top_sql", "db\.index_usage"\)\n\n',
    ):
        source, count = re.subn(pattern, "", source, flags=re.MULTILINE)
        if count != 1:
            raise SystemExit(f"{path}: expected exactly one match for {pattern!r}, found {count}")
    path.write_text(source, encoding="utf-8")


def reset_connection_skill(root: Path) -> None:
    path = root / "skills/connection-and-session/SKILL.md"
    text = path.read_text(encoding="utf-8")
    text, classification_count = re.subn(
        r"5\. \*\*(?:TODO\(task 2 - classification rule\)|Classify by conjunction, never by one signal\.)"
        r":?\*\*.*?(?=\n## Runtime contract)",
        CLASSIFICATION_TODO.rstrip(),
        text,
        count=1,
        flags=re.DOTALL,
    )
    text, contract_count = re.subn(
        r"```checkout-session-contract\n.*?```",
        CHECKOUT_CONTRACT_STARTER.rstrip(),
        text,
        count=1,
        flags=re.DOTALL,
    )
    text, authority_count = re.subn(
        r"1\. \*\*(?:TODO\(task 2 - authority rule\)|Propose semantic identities, not PIDs\.)"
        r":?\*\*.*?(?=\n2\. \*\*Stop the source)",
        AUTHORITY_TODO.rstrip(),
        text,
        count=1,
        flags=re.DOTALL,
    )
    if classification_count != 1 or contract_count != 1 or authority_count != 1:
        raise ValueError("connection-and-session bounded sections were not found")
    path.write_text(text, encoding="utf-8")


def reset_vacuum_skill(root: Path) -> None:
    path = root / "skills/vacuum-analysis/SKILL.md"
    text = path.read_text(encoding="utf-8")
    text, count = re.subn(
        r"```census-scope\n.*?```\n(?:\n\*\*TODO\(task 3 - horizon coverage\):\*\*.*?)?"
        r"(?=\n### Sources)",
        HORIZON_COMPOSITION.rstrip(),
        text,
        count=1,
        flags=re.DOTALL,
    )
    if count != 1:
        raise ValueError("vacuum-analysis census-scope section was not found")
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
    )
    args = parser.parse_args()
    root = args.root.resolve()

    reset_participant(root)
    reset_connection_skill(root)
    reset_vacuum_skill(root)
    print("restored repair starters 1 and 2 and the supplied capstone composition")


if __name__ == "__main__":
    main()
