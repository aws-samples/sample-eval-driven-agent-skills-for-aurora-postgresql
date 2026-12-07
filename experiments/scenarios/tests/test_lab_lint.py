"""Lint checks structure and control tags only; it never rejects a correct negative example."""

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/labs"))
import lab_lint  # noqa: E402

SECTIONS = [
    "When to use",
    "Required evidence",
    "Pre-flight and authorization",
    "Execution sequence",
    "Validation",
    "Stop, rollback and escalation",
    "Report",
]
REFERENCE = b"# Qualified reference\n\nNo four sections here.\n"
MANIFEST = {
    "sections": SECTIONS,
    "authored_sections": SECTIONS[2:6],
    "controls": {
        "persist_corrected_config": "Persist the corrected configuration.",
        "collect_acknowledgements": "Collect every service acknowledgement.",
        "evict_pool": "Ask the owner to soft-evict application pool connections.",
    },
    "unsupported_mentions": ["Proxy eviction", "EXCLUDE_VARIABLE_SETS"],
    "reference": {"sha256": hashlib.sha256(REFERENCE).hexdigest()},
}


def skill(**bodies: str) -> bytes:
    """A complete skill; keyword arguments replace section bodies by snake-case name."""
    parts = ["---\nname: test\nversion: 1.0.0\n---\n", "# Test skill\n"]
    for heading in SECTIONS:
        key = heading.lower().replace(",", "").replace("-", "_").replace(" ", "_")
        parts.append(f"## {heading}\n\n{bodies.get(key, f'Written {heading.lower()}.')}\n")
    return "\n".join(parts).encode()


def errors(findings):
    return [f for f in findings if f.level == "error"]


def test_scaffold_reports_todo_and_empty_sections():
    data = skill(
        execution_sequence="<!-- Prompt: list supported actions in order. -->\nTODO",
        validation="<!-- Prompt: name the independent business proof. -->",
    )
    found = errors(lab_lint.lint_skill(data, MANIFEST))
    messages = [f.message for f in found]
    assert any("TODO" in m for m in messages)
    assert any(m == "Section is empty: ## Validation" for m in messages)
    assert lab_lint.has_errors(found)


def test_complete_skill_with_supported_tags_passes():
    data = skill(
        execution_sequence=(
            "1. Plan the change.\n"
            "- [persist_corrected_config] Persist the corrected version.\n"
            "- [collect_acknowledgements] Wait for every registered service.\n"
            "- [evict_pool] Ask each owner to soft-evict the application pool."
        )
    )
    assert errors(lab_lint.lint_skill(data, MANIFEST)) == []


def test_unknown_tag_is_an_error_with_its_line():
    data = skill(execution_sequence="- [evict-proxy] Evict the proxy connections.")
    found = errors(lab_lint.lint_skill(data, MANIFEST))
    assert len(found) == 1
    assert "Unknown control ID [evict-proxy]" in found[0].message
    assert "evict_pool" in found[0].message
    lines = data.decode().splitlines()
    assert lines[found[0].line - 1].startswith("- [evict-proxy]")


def test_negative_prose_mention_is_only_a_warning():
    data = skill(stop_rollback_and_escalation="Never use Proxy eviction; it does not exist.")
    findings = lab_lint.lint_skill(data, MANIFEST)
    assert errors(findings) == []
    assert [f.level for f in findings if "Proxy eviction" in f.message] == ["warning"]


def test_fenced_code_links_and_checkboxes_are_not_tags():
    data = skill(
        execution_sequence=(
            "- [x] done\n"
            "- [runbook](labs/01-midweek-munch/runbook.md) explains the mechanism.\n"
            "```text\n- [not_a_control] inside a fence\n```"
        )
    )
    assert errors(lab_lint.lint_skill(data, MANIFEST)) == []


def test_missing_and_repeated_sections():
    text = skill().decode().replace("## Validation\n", "## Checks\n")
    text += "\n## Report\n\nAgain.\n"
    messages = [f.message for f in errors(lab_lint.lint_skill(text.encode(), MANIFEST))]
    assert "Missing section: ## Validation" in messages
    assert "Repeated section: ## Report" in messages


def test_comment_prompts_do_not_count_as_content():
    data = skill(pre_flight_and_authorization="<!-- Prompt:\nwho owns the change? -->\n\n")
    messages = [f.message for f in errors(lab_lint.lint_skill(data, MANIFEST))]
    assert messages == ["Section is empty: ## Pre-flight and authorization"]


def test_subheadings_belong_to_their_section():
    data = skill(validation="### Checkout proof\n\nReconcile every accepted order.")
    assert errors(lab_lint.lint_skill(data, MANIFEST)) == []


def test_qualified_reference_skips_structure_but_keeps_tag_checks():
    findings = lab_lint.lint_skill(REFERENCE, MANIFEST)
    assert errors(findings) == []
    assert [f.level for f in findings] == ["note"]
    tagged = REFERENCE + b"- [evict_everything] Remove all connections.\n"
    assert errors(lab_lint.lint_skill(tagged, MANIFEST))


def test_non_utf8_is_one_error():
    found = lab_lint.lint_skill(b"\xff\xfe", MANIFEST)
    assert [f.level for f in found] == ["error"]


def midweek():
    sys.path.insert(0, str(ROOT / "workshop/labs"))
    import lab_manifest

    return lab_manifest.load_manifest(ROOT, "midweek")


def test_reference_candidate_lints_clean_with_only_negative_mention_warnings():
    manifest = midweek()
    data = (ROOT / manifest["reference_candidate"]["path"]).read_bytes()
    findings = lab_lint.lint_skill(data, manifest)
    assert errors(findings) == []
    assert {f.level for f in findings} <= {"warning"}
    text = data.decode()
    for control in manifest["controls"]:
        assert f"- [{control}]" in text


def test_scaffold_lints_unfinished_in_every_authored_section():
    manifest = midweek()
    data = (ROOT / manifest["scaffold"]["path"]).read_bytes()
    found = errors(lab_lint.lint_skill(data, manifest))
    assert [f.message for f in found] == [
        "Remove the TODO marker once the section is written."
    ] * len(manifest["authored_sections"])
    lines = data.decode().splitlines()
    headings = [
        next(line for line in reversed(lines[: f.line]) if line.startswith("## ")) for f in found
    ]
    assert headings == [f"## {name}" for name in manifest["authored_sections"]]
    emptied = data.decode().replace("\nTODO\n", "\n\n").encode()
    messages = {f.message for f in errors(lab_lint.lint_skill(emptied, manifest))}
    # The Execution sequence arrives with its first step written, so only Validation is empty.
    assert messages == {"Section is empty: ## Validation"}


def test_qualified_midweek_reference_is_exempt_from_structure():
    manifest = midweek()
    findings = lab_lint.lint_skill((ROOT / manifest["reference"]["path"]).read_bytes(), manifest)
    assert errors(findings) == []
    assert "note" in {f.level for f in findings}


def test_tags_inside_blockquotes_are_checked():
    data = skill(execution_sequence="> - [pg_terminate_backend] End the idle sessions.")
    found = errors(lab_lint.lint_skill(data, MANIFEST))
    assert [f.message.split(".")[0] for f in found] == ["Unknown control ID [pg_terminate_backend]"]
    quoted = skill(execution_sequence="> - [evict_pool] Ask each owner to soft-evict the pool.")
    assert errors(lab_lint.lint_skill(quoted, MANIFEST)) == []
