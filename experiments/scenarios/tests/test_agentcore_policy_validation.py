"""Every Cedar permit without a condition is created with IGNORE_ALL_FINDINGS.

Since December 2026, AgentCore Policy's semantic validation rejects a permit with no `when` or
`unless` as "Overly Permissive" under FAIL_ON_ANY_FINDINGS, which is also the mode a policy gets
when `ValidationMode` is left out. The stack then rolls back. Every policy here carries a
condition today, so all of them may stay strict; this test fails the day one does not.
Schema checks still run under IGNORE_ALL_FINDINGS, so an unpublished action is still rejected.
Never add a condition that is always true to satisfy the analyzer.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "deploy/templates/eval-skills-agentcore.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)
POLICIES = {
    name: resource["Properties"]
    for name, resource in TEMPLATE["Resources"].items()
    if resource["Type"] == "AWS::BedrockAgentCore::Policy"
}
STRICT = "FAIL_ON_ANY_FINDINGS"


def statement(properties: dict) -> str:
    value = properties["Definition"]["Cedar"]["Statement"]
    return value["Sub"] if isinstance(value, dict) else value


def unconditional_permit(cedar: str) -> bool:
    return cedar.lstrip().startswith("permit") and not re.search(r"\b(when|unless)\s*\{", cedar)


def test_the_stack_declares_policies():
    assert POLICIES, "no AWS::BedrockAgentCore::Policy found; the guard below would pass vacuously"


def test_every_unconditional_permit_skips_semantic_findings():
    strict_and_unconditional = [
        name
        for name, properties in POLICIES.items()
        if unconditional_permit(statement(properties))
        and properties.get("ValidationMode", STRICT) == STRICT
    ]
    assert strict_and_unconditional == []


def test_the_guard_recognises_an_unconditional_permit():
    gateway = 'resource == AgentCore::Gateway::"arn"'
    assert unconditional_permit(f"permit(principal, action, {gateway});")
    assert not unconditional_permit(f"permit(principal, action, {gateway}) when {{ true }};")
    assert not unconditional_permit(f"permit(principal, action, {gateway}) unless {{ false }};")
    assert not unconditional_permit(f"forbid(principal, action, {gateway});")
